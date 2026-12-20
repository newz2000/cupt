"""Small private databases for concurrent CLI processes."""

import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Iterator


@contextmanager
def transaction(path: Path) -> Iterator[sqlite3.Connection]:
    """Serialize local read-modify-write operations without holding locks over HTTP."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # SQLite inherits the main file's permissions for rollback journals.
    os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db
