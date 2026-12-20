"""Read-only browsing of ZFS snapshots via the hidden ``.zfs`` directory.

rsync.net exposes snapshots at ``~/.zfs/snapshot/<name>``.  This module lists
them and browses their contents over the restricted shell.  It is strictly
read-only and refuses any path that escapes the snapshot root.
"""

from __future__ import annotations

import posixpath
import re
from datetime import UTC, datetime
from pathlib import Path

from .config import ServerConfig
from .errors import TransportError
from .proc import run
from .sshx import RemoteFile, list_remote_dir, run_remote, scp_argv


def home_dir(server: ServerConfig) -> str:
    result = run_remote(server, ["pwd"])
    lines = [line.strip() for line in result.output.splitlines() if line.strip()]
    home = lines[-1] if lines else ""
    if not home.startswith("/"):
        raise TransportError("could not determine the remote home directory")
    return home


def snapshot_root(server: ServerConfig, home: str | None = None) -> str:
    return posixpath.join(home or home_dir(server), ".zfs", "snapshot")


def available(server: ServerConfig) -> bool:
    result = run_remote(server, ["ls", snapshot_root(server)])
    return result.ok and bool(result.output.strip())


_SNAP_RE = re.compile(
    r"^(?P<kind>[a-z]+)_(?P<date>\d{4}-\d{2}-\d{2})(?:_(?P<time>\d{2}(?::\d{2}){0,2}))?$"
)


def parse_snapshot(name: str) -> tuple[str, datetime | None]:
    """Return ``(kind, timestamp)`` for a snapshot name, or ``(name, None)``."""
    match = _SNAP_RE.match(name)
    if not match:
        return name, None
    try:
        stamp = datetime.strptime(match["date"], "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError:
        return name, None
    return match["kind"], stamp


def _human_age(days: int) -> str:
    if days <= 0:
        return "today"
    if days == 1:
        return "1 day ago"
    if days < 30:
        return f"{days} days ago"
    months = days // 30
    if months < 12:
        return f"{months} month{'s' if months != 1 else ''} ago"
    years = days // 365
    return f"{years} year{'s' if years != 1 else ''} ago"


def label_snapshot(name: str, *, now: datetime | None = None) -> str:
    """Human-friendly label, e.g. ``2026-12-18 (daily, 1 day ago)``."""
    kind, stamp = parse_snapshot(name)
    if stamp is None:
        return name
    age = _human_age(((now or datetime.now(UTC)).date() - stamp.date()).days)
    return f"{stamp:%Y-%m-%d} ({kind}, {age})"


def snapshots(server: ServerConfig) -> list[str]:
    root = snapshot_root(server)
    result = run_remote(server, ["ls", root])
    if not result.ok:
        return []
    names = [line.strip() for line in result.output.splitlines() if line.strip()]
    floor = datetime.min.replace(tzinfo=UTC)
    return sorted(names, key=lambda name: parse_snapshot(name)[1] or floor, reverse=True)


def _safe_join(root: str, *parts: str) -> str:
    candidate = posixpath.normpath(posixpath.join(root, *parts))
    if candidate != root and not candidate.startswith(root.rstrip("/") + "/"):
        raise TransportError(f"path escapes the snapshot root: {candidate}")
    return candidate


def _snapshot_path(server: ServerConfig, snapshot: str, path: str = "") -> str:
    if "/" in snapshot or snapshot in {"", ".", ".."}:
        raise TransportError(f"invalid snapshot name: {snapshot!r}")
    root = _safe_join(snapshot_root(server), snapshot)
    return _safe_join(root, path) if path else root


def browse(server: ServerConfig, snapshot: str, path: str = "") -> list[RemoteFile]:
    """List ``path`` inside ``snapshot`` (read-only)."""
    return list_remote_dir(server, _snapshot_path(server, snapshot, path))


def download(
    server: ServerConfig, snapshot: str, path: str, local: str | Path
) -> Path:
    """Download a single file from a snapshot (read-only)."""
    if not path:
        raise TransportError("a file path inside the snapshot is required")
    remote = _snapshot_path(server, snapshot, path)
    destination = Path(local).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    result = run(
        [*scp_argv(server), f"{server.user}@{server.host}:{remote}", str(destination)],
        check=False,
    )
    if not result.ok:
        raise TransportError(f"snapshot download failed: {result.pretty()}")
    return destination
