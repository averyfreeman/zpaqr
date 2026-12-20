"""Backup orchestration: archive locally, push to the server, verify.

The flow mirrors the design in PLAN.md: everything happens locally except the
``.zpaq`` archive, which is pushed to the server (only the appended bytes
travel).  Each run appends one version, giving the "layer timestamps".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .config import Config, JobConfig, resolve_secret
from .errors import ConfigError, ZpaqrError
from .transport import Transport
from .zpaqfranz import Zpaqfranz


@dataclass(slots=True)
class BackupResult:
    job: str
    server: str
    archive: Path
    remote_file: str
    versions: int
    local_bytes: int
    remote_bytes: int | None
    verified: bool
    dry_run: bool
    started: datetime
    finished: datetime
    sources: list[str] = field(default_factory=list)
    removed: bool = False


def archive_path(config: Config, job: JobConfig) -> Path:
    return Path(config.app.data_dir).expanduser() / f"{job.name}.zpaq"


def remote_dir(server_root: str, job_name: str) -> str:
    return f"{server_root.rstrip('/')}/{job_name}"


def job_key(job: JobConfig) -> str | None:
    return resolve_secret(job.key_ref) if job.encrypt else None


def _sources(job: JobConfig) -> list[Path]:
    return [Path(source).expanduser() for source in job.sources]


def _record(config: Config, result: BackupResult) -> None:
    # Imported lazily to avoid a circular import (state imports BackupResult).
    from .state import State

    with State(config.app.state_db) as state:
        state.record(result)


def plan_backup(config: Config, job_name: str) -> dict[str, object]:
    """Describe what a backup would do, without touching anything."""
    job = config.job(job_name)
    server = config.server(job.server)
    archive = archive_path(config, job)
    return {
        "job": job.name,
        "server": server.name,
        "transport": server.transport,
        "sources": [str(source) for source in _sources(job)],
        "archive": str(archive),
        "remote_dir": remote_dir(server.remote_root, job.name),
        "method": job.method,
        "encrypted": job.encrypt,
    }


def run_backup(
    config: Config,
    job_name: str,
    *,
    engine: Zpaqfranz,
    transport: Transport,
    dry_run: bool = False,
) -> BackupResult:
    job = config.job(job_name)
    server = config.server(job.server)
    key = job_key(job)
    sources = _sources(job)
    missing = [str(source) for source in sources if not source.exists()]
    if missing:
        raise ConfigError(f"job {job.name!r} sources not found: {', '.join(missing)}")

    archive = archive_path(config, job)
    archive.parent.mkdir(parents=True, exist_ok=True)
    target_dir = remote_dir(server.remote_root, job.name)
    target_file = transport.join(target_dir, archive.name)
    started = datetime.now(UTC)

    if dry_run:
        result = BackupResult(
            job=job.name,
            server=server.name,
            archive=archive,
            remote_file=target_file,
            versions=0,
            local_bytes=archive.stat().st_size if archive.is_file() else 0,
            remote_bytes=None,
            verified=False,
            dry_run=True,
            started=started,
            finished=datetime.now(UTC),
            sources=[str(source) for source in sources],
        )
        _record(config, result)
        return result

    # Keep the local archive a continuation of the remote.  If it is missing or
    # behind (a fresh machine, or after a crash), pull it first so the pushed
    # delta cannot diverge from the remote archive.
    remote_size = transport.size(target_file)
    local_size = archive.stat().st_size if archive.is_file() else None
    if remote_size is not None and (local_size is None or local_size < remote_size):
        transport.pull(target_file, archive)

    engine.add(
        archive,
        [str(source) for source in sources],
        key=key,
        method=job.method,
        exclude=list(job.exclude),
    )
    transport.mkdir(target_dir)
    transport.push(archive, target_dir)
    verified = transport.verify(archive, target_file)
    if not verified:
        raise ZpaqrError(f"verification failed for {target_file}")

    remote_bytes = transport.size(target_file)
    removed = False
    if job.ephemeral:
        transport.delete(target_file)
        removed = True

    finished = datetime.now(UTC)
    result = BackupResult(
        job=job.name,
        server=server.name,
        archive=archive,
        remote_file=target_file,
        versions=len(engine.versions(archive, key=key)),
        local_bytes=archive.stat().st_size,
        remote_bytes=remote_bytes,
        verified=verified,
        dry_run=False,
        started=started,
        finished=finished,
        sources=[str(source) for source in sources],
        removed=removed,
    )
    _record(config, result)
    return result
