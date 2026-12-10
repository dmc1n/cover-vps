"""app.db runs in write-ahead-log mode (review 10 Dec 2026, M4): a reader is never refused while
another connection writes, which gave "database is locked" in the mail loops at a start."""

import sqlite3
from pathlib import Path

from coverapi.auth import Auth


def test_the_app_database_is_in_wal_mode_for_every_connection(tmp_path: Path) -> None:
    Auth(tmp_path / "app.db")
    with sqlite3.connect(tmp_path / "app.db") as db:  # a script's own connection
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_a_reader_is_not_refused_while_a_write_is_open(tmp_path: Path) -> None:
    Auth(tmp_path / "app.db")
    writer = sqlite3.connect(tmp_path / "app.db", isolation_level=None)
    reader = sqlite3.connect(tmp_path / "app.db", timeout=0)  # no waiting at all
    try:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("CREATE TABLE t (x)")
        writer.execute("INSERT INTO t VALUES (1)")
        # a write transaction is open: in rollback-journal mode with a pending commit the reader
        # could be refused; with the write-ahead log it reads the last committed state
        seen = reader.execute("SELECT count(*) FROM sqlite_master WHERE name='t'").fetchone()
        assert seen[0] == 0
        writer.execute("COMMIT")
        assert reader.execute("SELECT count(*) FROM t").fetchone()[0] == 1
    finally:
        writer.close()
        reader.close()
