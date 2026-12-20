"""Remote shell access and ``.ssh`` synchronization.

The rsync.net shell is restricted: pipelines are not interpreted and ``$VAR`` is
not expanded, so only simple argv commands are issued.  File transfer uses
``scp`` with the same key; remote atomic replacement uses ``mv`` (both present
on rsync.net).  Everything is invoked with argument lists, never a shell
(PLAN.md §3.1).
"""

from __future__ import annotations

import fnmatch
import os
import re
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .config import ServerConfig
from .errors import TransportError
from .proc import CommandResult, run

_DF_RE = re.compile(r"^(?P<fs>\S+)\s+(?P<size>\S+)\s+(?P<used>\S+)\s+(?P<avail>\S+)\s+(?P<pct>\S+)")
_DU_RE = re.compile(r"^(?P<blocks>\d+)\s+(?P<path>.+)$")
_LS_RE = re.compile(
    r"^(?P<mode>[dl-][rwxstST-]{9})\s+\d+\s+\S+\s+\S+\s+(?P<size>\d+)\s+\S+\s+\d+\s+\S+\s+(?P<name>.+)$"
)

BACKUP_SUFFIX = "zpaqr-bak"
TEMP_SUFFIX = "zpaqr-tmp"


# ---------------------------------------------------------------------------
# Remote command execution
# ---------------------------------------------------------------------------


def ssh_argv(server: ServerConfig) -> list[str]:
    argv = [
        "ssh", "-p", str(server.port),
        "-o", "IdentitiesOnly=yes",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=15",
    ]
    if server.known_hosts:
        argv += ["-o", f"UserKnownHostsFile={Path(server.known_hosts).expanduser()}"]
    if server.identity_file:
        argv += ["-i", str(Path(server.identity_file).expanduser())]
    argv.append(f"{server.user}@{server.host}")
    return argv


def run_remote(
    server: ServerConfig, args: list[str], *, timeout: float | None = None
) -> CommandResult:
    return run([*ssh_argv(server), *args], check=False, timeout=timeout)


def scp_argv(server: ServerConfig) -> list[str]:
    argv = [
        "scp", "-P", str(server.port),
        "-o", "IdentitiesOnly=yes",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=15",
    ]
    if server.identity_file:
        argv += ["-i", str(Path(server.identity_file).expanduser())]
    return argv


def _scp(server: ServerConfig, source: str, dest: str) -> None:
    result = run([*scp_argv(server), source, dest], check=False)
    if not result.ok:
        raise TransportError(f"scp failed: {result.pretty()}")


# ---------------------------------------------------------------------------
# Remote statistics
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DiskInfo:
    filesystem: str
    size: str
    used: str
    avail: str
    capacity: str


@dataclass(frozen=True, slots=True)
class RemoteFile:
    name: str
    size: int
    mode: str


@dataclass(frozen=True, slots=True)
class QuotaRow:
    filesystem: str
    blocks: str
    quota: str
    limit: str
    grace: str = ""


def parse_df(text: str) -> DiskInfo | None:
    for line in text.splitlines():
        match = _DF_RE.match(line.strip())
        if match and match["size"] != "Size":
            return DiskInfo(
                filesystem=match["fs"],
                size=match["size"],
                used=match["used"],
                avail=match["avail"],
                capacity=match["pct"],
            )
    return None


def remote_df(server: ServerConfig, path: str = ".") -> DiskInfo | None:
    return parse_df(run_remote(server, ["df", "-h", path]).output)


def parse_du(text: str) -> int | None:
    """Parse ``du -sk`` output (KiB) into bytes."""
    for line in text.splitlines():
        match = _DU_RE.match(line.strip())
        if match:
            return int(match["blocks"]) * 1024
    return None


def remote_du(server: ServerConfig, path: str = ".") -> int | None:
    """Return the apparent size of ``path`` in bytes (``du -sk`` -> KiB)."""
    return parse_du(run_remote(server, ["du", "-sk", path]).output)


def parse_quota(text: str) -> list[QuotaRow]:
    """Parse ``quota`` output (FreeBSD-style: device, blocks, quota, limit, grace)."""
    rows: list[QuotaRow] = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 4 or not fields[0].startswith("/"):
            continue
        # `grace` is often blank, which shifts the inode columns left, so it is
        # not read here; the four block columns are unambiguous.
        rows.append(
            QuotaRow(filesystem=fields[0], blocks=fields[1], quota=fields[2], limit=fields[3])
        )
    return rows


def remote_quota(server: ServerConfig) -> list[QuotaRow]:
    """Return quota rows, or an empty list when the server reports none."""
    return parse_quota(run_remote(server, ["quota"]).output)


def parse_ls_la(text: str) -> list[RemoteFile]:
    files = []
    for line in text.splitlines():
        match = _LS_RE.match(line.strip())
        if not match:
            continue
        name = match["name"]
        if name in {".", ".."}:
            continue
        files.append(RemoteFile(name=name, size=int(match["size"]), mode=match["mode"]))
    return files


def list_remote_dir(server: ServerConfig, remote_dir: str) -> list[RemoteFile]:
    result = run_remote(server, ["ls", "-la", remote_dir])
    if not result.ok:
        raise TransportError(f"cannot list {remote_dir}: {result.pretty()}")
    return parse_ls_la(result.output)


# ---------------------------------------------------------------------------
# .ssh synchronization
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class SshPlan:
    server: str
    local_dir: Path
    remote_dir: str
    push: list[str] = field(default_factory=list)  # local-only or newer
    pull: list[str] = field(default_factory=list)  # remote-only
    same: list[str] = field(default_factory=list)
    conflict: list[str] = field(default_factory=list)  # differ in size on both sides

    @property
    def in_sync(self) -> bool:
        return not (self.push or self.pull or self.conflict)


def filter_files(
    names: Iterable[str],
    include: Sequence[str] = (),
    exclude: Sequence[str] = (),
) -> list[str]:
    """Keep names matching ``include`` (if any) and not matching ``exclude``."""
    kept = []
    for name in names:
        if include and not any(fnmatch.fnmatch(name, pat) for pat in include):
            continue
        if exclude and any(fnmatch.fnmatch(name, pat) for pat in exclude):
            continue
        kept.append(name)
    return kept


def _local_files(
    local_dir: Path,
    include: Sequence[str] | None = None,
    exclude: Sequence[str] | None = None,
) -> dict[str, int]:
    if not local_dir.is_dir():
        raise TransportError(f"local .ssh dir not found: {local_dir}")
    files = {item.name: item.stat().st_size for item in local_dir.iterdir() if item.is_file()}
    if include is not None or exclude is not None:
        allowed = set(filter_files(files, include or (), exclude or ()))
        files = {name: size for name, size in files.items() if name in allowed}
    return files


def plan_ssh_sync(
    server: ServerConfig,
    local_dir: str | Path,
    remote_dir: str,
    *,
    include: Sequence[str] | None = None,
    exclude: Sequence[str] | None = None,
) -> SshPlan:
    local = Path(local_dir).expanduser()
    local_files = _local_files(local, include, exclude)
    remote_all = {item.name: item.size for item in list_remote_dir(server, remote_dir)}
    if include is not None or exclude is not None:
        allowed = set(filter_files(remote_all, include or (), exclude or ()))
        remote_files = {name: size for name, size in remote_all.items() if name in allowed}
    else:
        remote_files = remote_all

    plan = SshPlan(server=server.name, local_dir=local, remote_dir=remote_dir)
    for name, size in sorted(local_files.items()):
        if name not in remote_files:
            plan.push.append(name)
        elif remote_files[name] == size:
            plan.same.append(name)
        else:
            plan.conflict.append(name)
    for name in sorted(remote_files):
        if name not in local_files:
            plan.pull.append(name)
    return plan


def _backup_remote(server: ServerConfig, remote_dir: str, name: str) -> str | None:
    stamp = time.strftime("%Y%m%d%H%M%S")
    backup = f"{name}.{BACKUP_SUFFIX}.{stamp}"
    result = run_remote(server, ["cp", f"{remote_dir}/{name}", f"{remote_dir}/{backup}"])
    return backup if result.ok else None


def push_ssh_files(
    server: ServerConfig,
    local_dir: str | Path,
    remote_dir: str,
    names: list[str],
    *,
    backup: bool = True,
) -> list[str]:
    """Upload ``names`` atomically (temp file, then ``mv``), backing up first."""
    local = Path(local_dir).expanduser()
    pushed: list[str] = []
    for name in names:
        source = local / name
        if not source.is_file():
            raise TransportError(f"local file not found: {source}")
        if backup:
            _backup_remote(server, remote_dir, name)
        temp = f"{remote_dir}/{name}.{TEMP_SUFFIX}"
        _scp(server, str(source), f"{server.user}@{server.host}:{temp}")
        result = run_remote(server, ["mv", temp, f"{remote_dir}/{name}"])
        if not result.ok:
            raise TransportError(f"remote mv failed for {name}: {result.pretty()}")
        pushed.append(name)
    return pushed


def pull_ssh_files(
    server: ServerConfig,
    local_dir: str | Path,
    remote_dir: str,
    names: list[str],
) -> list[str]:
    """Download ``names`` atomically (temp file, then ``os.replace``)."""
    local = Path(local_dir).expanduser()
    local.mkdir(parents=True, exist_ok=True)
    pulled: list[str] = []
    for name in names:
        temp = local / f"{name}.{TEMP_SUFFIX}"
        _scp(server, f"{server.user}@{server.host}:{remote_dir}/{name}", str(temp))
        os.replace(temp, local / name)
        pulled.append(name)
    return pulled
