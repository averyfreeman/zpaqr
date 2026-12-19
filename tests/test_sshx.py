"""Remote-shell parsing and .ssh sync planning (no network)."""

from __future__ import annotations

from zpaqr.config import ServerConfig
from zpaqr.sshx import RemoteFile, parse_df, parse_du, parse_ls_la, plan_ssh_sync


def test_parse_df() -> None:
    text = (
        "Filesystem      Size    Used   Avail Capacity  Mounted on\n"
        "tank/user    1.1T     29G    1.0T     3%    /mnt/tank/home/user\n"
    )
    info = parse_df(text)
    assert info is not None
    assert info.filesystem == "tank/user"
    assert info.size == "1.1T"
    assert info.avail == "1.0T"
    assert info.capacity == "3%"


def test_parse_du() -> None:
    assert parse_du("1234\t/path/to/thing\n") == 1234 * 1024
    assert parse_du("no numbers here") is None


def test_parse_ls_la() -> None:
    text = (
        "total 51\n"
        "drwx------  2 user1234 user1234   3 May  1  2024 .\n"
        "drwx------  7 user1234 user1234   8 Dec 19 00:02 ..\n"
        "-rw-------  1 user1234 user1234 423 Mar 26  2026 authorized_keys\n"
        "-rw-r--r--  1 user1234 user1234  99 Dec  1 12:00 id_ed25519.pub\n"
    )
    files = parse_ls_la(text)
    assert [f.name for f in files] == ["authorized_keys", "id_ed25519.pub"]
    assert files[0].size == 423
    assert files[0].mode == "-rw-------"


def test_plan_ssh_sync(tmp_path, monkeypatch) -> None:
    (tmp_path / "a").write_text("x", encoding="utf-8")  # local only -> push
    (tmp_path / "b").write_text("yy", encoding="utf-8")  # differs -> conflict
    server = ServerConfig(name="s", host="h", user="u")

    def fake_list(_server, _remote_dir):
        return [RemoteFile("b", 99, "-rw-------"), RemoteFile("c", 5, "-rw-------")]

    monkeypatch.setattr("zpaqr.sshx.list_remote_dir", fake_list)
    plan = plan_ssh_sync(server, tmp_path, ".ssh")
    assert plan.push == ["a"]
    assert plan.conflict == ["b"]
    assert plan.pull == ["c"]
    assert not plan.in_sync
