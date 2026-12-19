"""Transport behaviour: local backend and zpaqfranz ls parsing."""

from __future__ import annotations

from pathlib import Path

import pytest

from zpaqr.errors import TransportError
from zpaqr.transport import LocalTransport, RemoteEntry, parse_ls_lines


def test_local_roundtrip(tmp_path) -> None:
    transport = LocalTransport(tmp_path / "remote")
    local = tmp_path / "archive.zpaq"
    local.write_bytes(b"payload")

    transport.mkdir("/backups/job")
    transport.push(local, "/backups/job")

    remote_file = transport.join("/backups/job", "archive.zpaq")
    assert transport.size(remote_file) == 7
    assert transport.verify(local, remote_file)

    entries = transport.list("/backups/job")
    assert [entry.name for entry in entries] == ["archive.zpaq"]

    pulled = tmp_path / "pulled.zpaq"
    transport.pull(remote_file, pulled)
    assert pulled.read_bytes() == b"payload"

    transport.delete(remote_file)
    assert transport.size(remote_file) is None
    assert transport.list("/backups/job") == []


def test_local_pull_missing_raises(tmp_path) -> None:
    transport = LocalTransport(tmp_path)
    with pytest.raises(TransportError):
        transport.pull("/nope.zpaq", tmp_path / "out.zpaq")


def test_parse_ls_lines() -> None:
    lines = [
        "zpaqfranz v66.5f-NOJIT8,SFTP-L4,(2026-12-15)",
        "                2.535 2026-12-19 00:02:00 <</home/user/backups/job/a.zpaq>>",
        "                  10 2026-12-19 00:03:00 <</home/user/backups/job/b.zpaq>>",
        "Total file size                 2.545",
        "0.556s (00:00:00,352,OS REPORT 24.77MB) (all OK)",
    ]
    entries = parse_ls_lines(lines)
    assert entries == [
        RemoteEntry(
            path="/home/user/backups/job/a.zpaq", size=2535, modified="2026-12-19 00:02:00"
        ),
        RemoteEntry(
            path="/home/user/backups/job/b.zpaq", size=10, modified="2026-12-19 00:03:00"
        ),
    ]
    assert Path(entries[0].name) == Path("a.zpaq")
