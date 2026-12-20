"""Local and remote filesystem statistics."""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config, ServerConfig
from .sshx import DiskInfo, QuotaRow, remote_df, remote_du, remote_quota
from .transport import RemoteEntry, Transport


def dir_size(path: Path) -> int:
    """Total apparent size of all files under ``path``."""
    if not path.is_dir():
        return 0
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


@dataclass(slots=True)
class LocalStats:
    data_dir: str
    staging_bytes: int
    disk_total: int
    disk_used: int
    disk_free: int

    @property
    def disk_used_pct(self) -> float:
        return 100.0 * self.disk_used / self.disk_total if self.disk_total else 0.0


def local_stats(config: Config) -> LocalStats:
    data_dir = Path(config.app.data_dir).expanduser()
    anchor = data_dir if data_dir.exists() else Path(".")
    usage = shutil.disk_usage(anchor)
    return LocalStats(
        data_dir=str(data_dir),
        staging_bytes=dir_size(data_dir),
        disk_total=usage.total,
        disk_used=usage.used,
        disk_free=usage.free,
    )


@dataclass(slots=True)
class RemoteStats:
    server: str
    disk: DiskInfo | None
    target_bytes: int | None
    archives: list[RemoteEntry] = field(default_factory=list)
    quota: list[QuotaRow] = field(default_factory=list)


def remote_stats(server: ServerConfig, transport: Transport, remote_dir: str) -> RemoteStats:
    # Scope `du` to the backups directory; the home can be many GiB and slow.
    return RemoteStats(
        server=server.name,
        disk=remote_df(server),
        target_bytes=remote_du(server, remote_dir),
        archives=transport.list(remote_dir),
        quota=remote_quota(server),
    )
