"""In-process background runner for backup jobs.

The web UI triggers a job and polls its status; compression and upload run on a
worker thread so the HTTP handler returns immediately.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, datetime

from ..backup import run_backup
from ..config import Config
from ..errors import ZpaqrError
from ..runtime import build_engine, build_transport


@dataclass(slots=True)
class RunStatus:
    job: str
    state: str = "idle"  # idle | running | done | error
    message: str = ""
    started: str = ""
    finished: str = ""
    versions: int = 0
    local_bytes: int = 0
    remote_bytes: int | None = None


class JobRunner:
    """Runs backups on worker threads, one per job at a time."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._statuses: dict[str, RunStatus] = {}
        self._lock = threading.Lock()

    def start(self, job_name: str) -> bool:
        self.config.job(job_name)  # validate name
        with self._lock:
            current = self._statuses.get(job_name)
            if current is not None and current.state == "running":
                return False
            self._statuses[job_name] = RunStatus(
                job=job_name, state="running", started=datetime.now(UTC).isoformat()
            )
        threading.Thread(target=self._run, args=(job_name,), daemon=True).start()
        return True

    def _run(self, job_name: str) -> None:
        status = RunStatus(job=job_name, state="running", started=datetime.now(UTC).isoformat())
        try:
            engine = build_engine(self.config)
            server = self.config.server(self.config.job(job_name).server)
            transport = build_transport(self.config, server, engine)
            result = run_backup(self.config, job_name, engine=engine, transport=transport)
            status.state = "done"
            status.versions = result.versions
            status.local_bytes = result.local_bytes
            status.remote_bytes = result.remote_bytes
            status.message = f"verified={result.verified}"
        except (ZpaqrError, OSError) as exc:
            status.state = "error"
            status.message = str(exc)
        status.finished = datetime.now(UTC).isoformat()
        with self._lock:
            self._statuses[job_name] = status

    def statuses(self) -> dict[str, RunStatus]:
        with self._lock:
            return dict(self._statuses)

    def is_running(self) -> bool:
        return any(status.state == "running" for status in self.statuses().values())
