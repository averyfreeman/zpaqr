"""Remote transports.

A :class:`Transport` moves ``.zpaq`` archives (and their verification) between
the local staging area and a server.  Three implementations:

* :class:`LocalTransport`  — a directory on the local filesystem (tests, offline).
* :class:`SftpTransport`   — native zpaqfranz SFTP verbs (primary).  Only the
  bytes appended since the last run travel (``sftp rsync``).  zpaqfranz has no
  SFTP *download* verb, so ``pull`` uses ``scp``.
* :class:`RsyncTransport`  — ``rsync`` over SSH (fallback), with ``--append``.

All external programs are invoked with argument lists, never a shell
(PLAN.md §3.1).
"""

from __future__ import annotations

import hashlib
import posixpath
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from .config import ServerConfig, resolve_secret
from .errors import ArchiveError, TransportError
from .proc import run
from .zpaqfranz import Zpaqfranz

_LS_RE = re.compile(
    r"^\s*(?P<size>[\d.]+)\s+(?P<date>\d{4}-\d{2}-\d{2})\s+(?P<time>\d{2}:\d{2}:\d{2})\s+"
    r"<<(?P<path>.+?)>>\s*$"
)
_SIZE_RE = re.compile(r"Remote filesize\s+(?P<size>[\d.]+)\s+of\s+<<")


@dataclass(frozen=True, slots=True)
class RemoteEntry:
    path: str
    size: int
    modified: str | None = None

    @property
    def name(self) -> str:
        return self.path.rstrip("/").rsplit("/", 1)[-1]


@runtime_checkable
class Transport(Protocol):
    """Moves archives to and from a server."""

    def join(self, remote_dir: str, name: str) -> str: ...
    def mkdir(self, remote_dir: str) -> None: ...
    def push(self, local: Path, remote_dir: str) -> None: ...
    def pull(self, remote_file: str, local: Path) -> None: ...
    def list(self, remote_dir: str) -> list[RemoteEntry]: ...
    def size(self, remote_file: str) -> int | None: ...
    def verify(self, local: Path, remote_file: str) -> bool: ...
    def delete(self, remote_file: str) -> None: ...


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _to_int(token: str) -> int:
    return int(token.replace(".", ""))


# ---------------------------------------------------------------------------
# Local filesystem transport
# ---------------------------------------------------------------------------


class LocalTransport:
    """Treats ``root`` as the remote; useful for tests and offline operation."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser()

    def _resolve(self, remote: str) -> Path:
        return self.root / remote.lstrip("/")

    def join(self, remote_dir: str, name: str) -> str:
        return posixpath.join(remote_dir, name)

    def mkdir(self, remote_dir: str) -> None:
        self._resolve(remote_dir).mkdir(parents=True, exist_ok=True)

    def push(self, local: Path, remote_dir: str) -> None:
        dest = self._resolve(remote_dir) / Path(local).name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(local, dest)

    def pull(self, remote_file: str, local: Path) -> None:
        source = self._resolve(remote_file)
        if not source.is_file():
            raise TransportError(f"remote file not found: {remote_file}")
        Path(local).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, local)

    def list(self, remote_dir: str) -> list[RemoteEntry]:
        directory = self._resolve(remote_dir)
        if not directory.is_dir():
            return []
        entries = []
        for item in sorted(directory.iterdir()):
            entries.append(
                RemoteEntry(
                    path=posixpath.join(remote_dir.rstrip("/"), item.name),
                    size=item.stat().st_size,
                    modified=None,
                )
            )
        return entries

    def size(self, remote_file: str) -> int | None:
        path = self._resolve(remote_file)
        return path.stat().st_size if path.is_file() else None

    def verify(self, local: Path, remote_file: str) -> bool:
        remote = self._resolve(remote_file)
        return remote.is_file() and _sha256(Path(local)) == _sha256(remote)

    def delete(self, remote_file: str) -> None:
        path = self._resolve(remote_file)
        if path.is_file():
            path.unlink()


# ---------------------------------------------------------------------------
# Native zpaqfranz SFTP transport
# ---------------------------------------------------------------------------


class SftpTransport:
    """Primary transport: native zpaqfranz SFTP verbs."""

    def __init__(self, engine: Zpaqfranz, server: ServerConfig) -> None:
        self.engine = engine
        self.server = server
        password = resolve_secret(server.password_ref) if server.password_ref else None
        self._conn: dict[str, object] = {
            "host": server.host,
            "user": server.user,
            "port": server.port,
            "identity_file": server.identity_file,
            "password": password,
            "bandwidth": server.bandwidth,
        }

    def join(self, remote_dir: str, name: str) -> str:
        return posixpath.join(remote_dir, name)

    def mkdir(self, remote_dir: str) -> None:
        self.engine.sftp_mkdir(remote_dir, **self._conn)

    def push(self, local: Path, remote_dir: str) -> None:
        self.engine.sftp_rsync(str(local), remote_dir, **self._conn)

    def pull(self, remote_file: str, local: Path) -> None:
        # zpaqfranz has no SFTP download verb; use scp over the same key.
        Path(local).parent.mkdir(parents=True, exist_ok=True)
        target = f"{self.server.user}@{self.server.host}:{remote_file}"
        command = ["scp", "-P", str(self.server.port), "-o", "IdentitiesOnly=yes"]
        if self.server.identity_file:
            command += ["-i", str(Path(self.server.identity_file).expanduser())]
        command += [target, str(local)]
        result = run(command, check=False)
        if not result.ok:
            raise TransportError(f"scp download failed: {result.pretty()}")

    def list(self, remote_dir: str) -> list[RemoteEntry]:
        entries: list[RemoteEntry] = []
        for line in self.engine.sftp_ls(remote_dir, **self._conn):
            match = _LS_RE.match(line)
            if not match:
                continue
            entries.append(
                RemoteEntry(
                    path=match["path"],
                    size=_to_int(match["size"]),
                    modified=f"{match['date']} {match['time']}",
                )
            )
        return entries

    def size(self, remote_file: str) -> int | None:
        try:
            result = self.engine.sftp_size(remote_file, **self._conn)
        except ArchiveError:
            return None  # missing remote file is not an error here
        match = _SIZE_RE.search(result.output)
        return _to_int(match["size"]) if match else None

    def verify(self, local: Path, remote_file: str) -> bool:
        result = self.engine.sftp_verify(str(local), remote_file, **self._conn)
        return "verify ok" in result.output.lower()

    def delete(self, remote_file: str) -> None:
        self.engine.sftp_delete(remote_file, **self._conn)


# ---------------------------------------------------------------------------
# rsync-over-SSH transport (fallback)
# ---------------------------------------------------------------------------


class RsyncTransport:
    """Fallback transport: rsync over SSH with ``--append``."""

    def __init__(self, server: ServerConfig) -> None:
        self.server = server

    def _ssh(self) -> str:
        parts = ["ssh", "-p", str(self.server.port), "-o", "IdentitiesOnly=yes"]
        if self.server.identity_file:
            parts += ["-i", str(Path(self.server.identity_file).expanduser())]
        return " ".join(parts)

    def _remote(self, path: str) -> str:
        return f"{self.server.user}@{self.server.host}:{path}"

    def join(self, remote_dir: str, name: str) -> str:
        return posixpath.join(remote_dir, name)

    def mkdir(self, remote_dir: str) -> None:
        command = ["ssh", "-p", str(self.server.port), "-o", "IdentitiesOnly=yes"]
        if self.server.identity_file:
            command += ["-i", str(Path(self.server.identity_file).expanduser())]
        command += [f"{self.server.user}@{self.server.host}", "mkdir", "-p", remote_dir]
        run(command)

    def push(self, local: Path, remote_dir: str) -> None:
        run(
            [
                "rsync", "-a", "--append", "--partial", "--mkpath",
                "-e", self._ssh(), str(local), self._remote(remote_dir + "/"),
            ]
        )

    def pull(self, remote_file: str, local: Path) -> None:
        Path(local).parent.mkdir(parents=True, exist_ok=True)
        run(["rsync", "-a", "-e", self._ssh(), self._remote(remote_file), str(local)])

    def list(self, remote_dir: str) -> list[RemoteEntry]:
        result = run(
            ["rsync", "--list-only", "-e", self._ssh(), self._remote(remote_dir + "/")],
            check=False,
        )
        entries = []
        for line in result.output.splitlines():
            fields = line.split()
            if len(fields) >= 5 and fields[0].isdigit():
                entries.append(
                    RemoteEntry(
                        path=posixpath.join(remote_dir.rstrip("/"), fields[-1]),
                        size=int(fields[1]),
                        modified=f"{fields[2]} {fields[3]}",
                    )
                )
        return entries

    def size(self, remote_file: str) -> int | None:
        for entry in self.list(posixpath.dirname(remote_file)):
            if entry.name == posixpath.basename(remote_file):
                return entry.size
        return None

    def verify(self, local: Path, remote_file: str) -> bool:
        return self.size(remote_file) == Path(local).stat().st_size

    def delete(self, remote_file: str) -> None:
        command = ["ssh", "-p", str(self.server.port), "-o", "IdentitiesOnly=yes"]
        if self.server.identity_file:
            command += ["-i", str(Path(self.server.identity_file).expanduser())]
        command += [f"{self.server.user}@{self.server.host}", "rm", "-f", remote_file]
        run(command)


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def make_transport(
    server: ServerConfig,
    engine: Zpaqfranz | None = None,
    *,
    local_root: str | Path | None = None,
) -> Transport:
    """Build the transport named by ``server.transport``."""
    kind = (server.transport or "sftp").lower()
    if kind == "local":
        # Fall back to the server's remote_root as the local base directory so a
        # `transport = "local"` server works straight from the config.
        root = local_root if local_root is not None else server.remote_root
        if not root:
            raise TransportError("local transport requires a local_root")
        return LocalTransport(root)
    if kind == "rsync":
        return RsyncTransport(server)
    if kind == "sftp":
        if engine is None:
            raise TransportError("sftp transport requires a zpaqfranz engine")
        return SftpTransport(engine, server)
    raise TransportError(f"unknown transport {server.transport!r}")


def parse_ls_lines(lines: Sequence[str]) -> list[RemoteEntry]:
    """Parse ``zpaqfranz sftp ls`` output (exposed for tests)."""
    entries = []
    for line in lines:
        match = _LS_RE.match(line)
        if match:
            entries.append(
                RemoteEntry(
                    path=match["path"],
                    size=_to_int(match["size"]),
                    modified=f"{match['date']} {match['time']}",
                )
            )
    return entries
