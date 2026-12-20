"""ZFS browsing: path-traversal guard (no network)."""

from __future__ import annotations

import pytest

from zpaqr.config import ServerConfig
from zpaqr.errors import TransportError
from zpaqr.zfs import _safe_join, download, snapshot_root


def test_snapshot_root() -> None:
    server = ServerConfig(name="s", host="h", user="u")
    assert snapshot_root(server, home="/home/user") == (
        "/home/user/.zfs/snapshot"
    )


def test_safe_join_allows_children() -> None:
    root = "/home/u/.zfs/snapshot"
    assert _safe_join(root, "daily_2026-12-18") == "/home/u/.zfs/snapshot/daily_2026-12-18"
    assert _safe_join(root, "daily_x", "docs/a.txt") == "/home/u/.zfs/snapshot/daily_x/docs/a.txt"


def test_download_requires_a_path() -> None:
    server = ServerConfig(name="s", host="h", user="u")
    with pytest.raises(TransportError):
        download(server, "daily_x", "", "/tmp/out")


def test_safe_join_rejects_traversal() -> None:
    root = "/home/u/.zfs/snapshot"
    with pytest.raises(TransportError):
        _safe_join(root, "../..")
    with pytest.raises(TransportError):
        _safe_join(root, "daily_x", "../../../etc/passwd")
    with pytest.raises(TransportError):
        _safe_join(root, "/etc/passwd")
