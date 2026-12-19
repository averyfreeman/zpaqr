"""Local run history, stored in SQLite.

Records every backup run so the web UI and CLI can show what happened and when.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .backup import BackupResult

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job          TEXT    NOT NULL,
    server       TEXT    NOT NULL,
    started      TEXT    NOT NULL,
    finished     TEXT    NOT NULL,
    versions     INTEGER NOT NULL,
    local_bytes  INTEGER NOT NULL,
    remote_bytes INTEGER,
    remote_file  TEXT    NOT NULL,
    verified     INTEGER NOT NULL,
    dry_run      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS runs_job_started ON runs (job, started);
"""


class State:
    """Append-only run history."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path))
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def record(self, result: BackupResult) -> int:
        cursor = self._conn.execute(
            """
            INSERT INTO runs (job, server, started, finished, versions, local_bytes,
                              remote_bytes, remote_file, verified, dry_run)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result.job,
                result.server,
                result.started.isoformat(),
                result.finished.isoformat(),
                result.versions,
                result.local_bytes,
                result.remote_bytes,
                result.remote_file,
                int(result.verified),
                int(result.dry_run),
            ),
        )
        self._conn.commit()
        return int(cursor.lastrowid or 0)

    def history(self, job: str | None = None, limit: int = 50) -> list[sqlite3.Row]:
        if job is None:
            rows = self._conn.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)
            )
        else:
            rows = self._conn.execute(
                "SELECT * FROM runs WHERE job = ? ORDER BY id DESC LIMIT ?", (job, limit)
            )
        return list(rows)

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> State:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
