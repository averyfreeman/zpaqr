"""Retention: prune old archive versions with ``zpaqfranz repack``.

``zpaqfranz`` keeps every version in one file; retention selects which to keep
with a spec such as ``7d4w12my`` (the last version of each of the newest 7 days,
4 weeks, 12 months, and every year).  Pruning rewrites the archive locally and
re-uploads it.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .backup import job_key, remote_dir
from .config import Config
from .errors import ConfigError
from .restore import ensure_archive
from .transport import Transport
from .zpaqfranz import Zpaqfranz

_SPEC_RE = re.compile(r"^[\dhdwmy\s]+$")


@dataclass(slots=True)
class PruneResult:
    job: str
    spec: str
    dry_run: bool
    kept_versions: int | None
    archive: Path
    remote_file: str | None
    verified: bool
    output: str


def validate_spec(spec: str) -> str:
    """Validate a retention spec (digits + h/d/w/m/y, e.g. ``7d4w12my``)."""
    cleaned = spec.replace(" ", "")
    if not cleaned or not _SPEC_RE.match(cleaned):
        raise ConfigError(
            f"invalid retention spec {spec!r}; expected digits and h/d/w/m/y, e.g. 7d4w12my"
        )
    return cleaned


def _parse_kept(output: str) -> int | None:
    match = re.search(r"(-test:\s*)?(\d+)\s+versions?\s+of\s+\d+\s+would be kept", output)
    if match:
        return int(match.group(2))
    match = re.search(r"Versions taken\s+(\d+)\s+of\s+(\d+)", output)
    if match:
        return int(match.group(1))
    return None


def prune(
    config: Config,
    job_name: str,
    *,
    engine: Zpaqfranz,
    transport: Transport,
    dry_run: bool = False,
) -> PruneResult:
    job = config.job(job_name)
    server = config.server(job.server)
    if not job.retention:
        raise ConfigError(f"job {job.name!r} has no retention policy")
    spec = validate_spec(job.retention)
    key = job_key(job)

    archive = ensure_archive(config, job_name, transport=transport, refresh=not dry_run)
    if dry_run:
        result = engine.repack(str(archive), spec, key=key, test=True)
        return PruneResult(
            job=job.name,
            spec=spec,
            dry_run=True,
            kept_versions=_parse_kept(result.output),
            archive=archive,
            remote_file=None,
            verified=False,
            output=result.output,
        )

    temp = archive.with_suffix(archive.suffix + ".pruned")
    engine.repack(str(archive), spec, to=str(temp), key=key, force=True)
    os.replace(temp, archive)

    target_dir = remote_dir(server.remote_root, job.name)
    transport.mkdir(target_dir)
    transport.push(archive, target_dir)
    remote_file = transport.join(target_dir, archive.name)
    verified = transport.verify(archive, remote_file)
    return PruneResult(
        job=job.name,
        spec=spec,
        dry_run=False,
        kept_versions=len(engine.versions(str(archive), key=key)),
        archive=archive,
        remote_file=remote_file,
        verified=verified,
        output="",
    )
