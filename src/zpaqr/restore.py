"""Restore from a local or remote archive."""

from __future__ import annotations

from pathlib import Path

from .backup import archive_path, job_key, remote_dir
from .config import Config
from .transport import Transport
from .zpaqfranz import ArchiveEntry, Version, Zpaqfranz


def ensure_archive(
    config: Config,
    job_name: str,
    *,
    transport: Transport,
    refresh: bool = False,
) -> Path:
    """Return a local archive path, pulling it from the server if needed."""
    job = config.job(job_name)
    server = config.server(job.server)
    archive = archive_path(config, job)
    if archive.is_file() and not refresh:
        return archive
    remote_file = transport.join(remote_dir(server.remote_root, job.name), archive.name)
    archive.parent.mkdir(parents=True, exist_ok=True)
    transport.pull(remote_file, archive)
    return archive


def list_versions(
    config: Config,
    job_name: str,
    *,
    engine: Zpaqfranz,
    transport: Transport,
    refresh: bool = False,
) -> list[Version]:
    job = config.job(job_name)
    archive = ensure_archive(config, job_name, transport=transport, refresh=refresh)
    return engine.versions(str(archive), key=job_key(job))


def list_files(
    config: Config,
    job_name: str,
    *,
    engine: Zpaqfranz,
    transport: Transport,
    until: int | None = None,
    refresh: bool = False,
) -> list[ArchiveEntry]:
    job = config.job(job_name)
    archive = ensure_archive(config, job_name, transport=transport, refresh=refresh)
    return engine.list_files(str(archive), key=job_key(job), until=until)


def restore(
    config: Config,
    job_name: str,
    destination: str | Path,
    *,
    engine: Zpaqfranz,
    transport: Transport,
    until: int | None = None,
    paths: list[str] | None = None,
    refresh: bool = False,
) -> Path:
    job = config.job(job_name)
    archive = ensure_archive(config, job_name, transport=transport, refresh=refresh)
    engine.extract(str(archive), str(destination), key=job_key(job), until=until, paths=paths)
    return Path(destination)
