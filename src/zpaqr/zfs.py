"""Read-only browsing of ZFS snapshots via the hidden ``.zfs`` directory.

rsync.net exposes snapshots at ``~/.zfs/snapshot/<name>``.  This module lists
them and browses their contents over the restricted shell.  It is strictly
read-only and refuses any path that escapes the snapshot root.
"""

from __future__ import annotations

import posixpath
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


def snapshots(server: ServerConfig) -> list[str]:
    root = snapshot_root(server)
    result = run_remote(server, ["ls", root])
    if not result.ok:
        return []
    return sorted(line.strip() for line in result.output.splitlines() if line.strip())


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
