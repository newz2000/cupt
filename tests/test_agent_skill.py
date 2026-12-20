"""Exercise the actual skill examples against a mocked HTTP boundary."""

import re
import shlex
from pathlib import Path

import pytest

from cupt.main import cli
from cupt.profiles import READ_COMMANDS, WRITE_COMMANDS

SKILL = Path(__file__).parents[1] / "skill/cupt-clickup/SKILL.md"
EXAMPLES = re.findall(r"^\| `cupt ([^`]+)` \|", SKILL.read_text(), re.MULTILINE)


def _command(example):
    args = shlex.split(example)
    if args[:2] == ["profiles", "add"]:
        return "profiles add"
    return (
        " ".join(args[:2])
        if args[0] in ("tag", "field", "dep", "time", "attach")
        else args[0]
    )


def test_reference_is_complete():
    assert {_command(e) for e in EXAMPLES} == READ_COMMANDS | WRITE_COMMANDS


@pytest.mark.parametrize("example", EXAMPLES)
def test_reference_command(example, runner, mock_http):
    command = _command(example)
    if command == "time stop":
        mock_http.timer = {"task_id": "t1"}
    args = shlex.split(example)
    if command in ("start", "stop", "active"):
        args.insert(0, "--interactive")
    if command == "profiles add":
        args.insert(0, "--interactive")
    result = runner.invoke(
        cli, args, input="2\npk_example\n" if command == "profiles add" else None
    )
    assert result.exit_code == 0, (result.output, result.exception)
    writes = command in WRITE_COMMANDS and command not in ("done", "work")
    assert result.stderr.count("acted as Live (7)") == int(writes)
    assert "acted as" not in result.stdout


@pytest.mark.parametrize(
    "args",
    [
        ["done", "t1", "--note", "All done"],
        ["--interactive", "work"],
    ],
)
def test_action_identity_only_once(args, runner, mock_http):
    result = runner.invoke(cli, args, input="d\n")
    assert result.exit_code == 0, result.output
    assert result.stderr.count("acted as Live (7)") == 1
