"""Backup orchestration against a local transport (skipped without zpaqfranz)."""

from __future__ import annotations

import shutil

import pytest

from zpaqr.backup import archive_path, plan_backup, run_backup
from zpaqr.config import Config
from zpaqr.restore import list_files, list_versions, restore
from zpaqr.state import State
from zpaqr.transport import LocalTransport
from zpaqr.zpaqfranz import Zpaqfranz

pytestmark = pytest.mark.skipif(
    shutil.which("zpaqfranz") is None, reason="zpaqfranz not installed"
)


def _config(tmp_path, *, ephemeral: bool = False):
    source = tmp_path / "docs"
    source.mkdir()
    (source / "one.txt").write_text("hello\n", encoding="utf-8")
    config = Config.from_dict(
        {
            "app": {
                "data_dir": str(tmp_path / "staging"),
                "state_db": str(tmp_path / "run" / "zpaqr.db"),
            },
            "servers": [
                {
                    "name": "local",
                    "host": "localhost",
                    "user": "tester",
                    "transport": "local",
                    "remote_root": "/backups",
                }
            ],
            "jobs": [
                {
                    "name": "docs",
                    "server": "local",
                    "sources": [str(source)],
                    "method": "m1",
                    "ephemeral": ephemeral,
                }
            ],
        }
    )
    return config, source


def test_plan_backup(tmp_path) -> None:
    config, source = _config(tmp_path)
    plan = plan_backup(config, "docs")
    assert plan["job"] == "docs"
    assert plan["transport"] == "local"
    assert plan["remote_dir"] == "/backups/docs"
    assert plan["sources"] == [str(source)]


def test_dry_run_writes_nothing(tmp_path) -> None:
    config, _source = _config(tmp_path)
    transport = LocalTransport(tmp_path / "remote")
    result = run_backup(config, "docs", engine=Zpaqfranz(), transport=transport, dry_run=True)
    assert result.dry_run is True
    assert not (tmp_path / "staging" / "docs.zpaq").exists()
    assert not (tmp_path / "remote").exists()


def test_exclude_patterns_are_applied(tmp_path) -> None:
    source = tmp_path / "docs"
    source.mkdir()
    (source / "keep.txt").write_text("keep\n", encoding="utf-8")
    (source / "skip.tmp").write_text("skip\n", encoding="utf-8")
    config = Config.from_dict(
        {
            "app": {"data_dir": str(tmp_path / "staging"), "state_db": str(tmp_path / "run.db")},
            "servers": [
                {"name": "local", "host": "localhost", "user": "t", "transport": "local",
                 "remote_root": "/backups"}
            ],
            "jobs": [
                {"name": "docs", "server": "local", "sources": [str(source)], "method": "m1",
                 "exclude": ["*.tmp"]}
            ],
        }
    )
    engine = Zpaqfranz()
    transport = LocalTransport(tmp_path / "remote")
    run_backup(config, "docs", engine=engine, transport=transport)
    archive = archive_path(config, config.job("docs"))
    names = {entry.name for entry in engine.list_files(str(archive))}
    assert any(name.endswith("keep.txt") for name in names)
    assert not any(name.endswith(".tmp") for name in names)


def test_backup_reconciles_a_missing_local_archive(tmp_path) -> None:
    config, source = _config(tmp_path)
    transport = LocalTransport(tmp_path / "remote")
    engine = Zpaqfranz()

    first = run_backup(config, "docs", engine=engine, transport=transport)
    assert first.versions == 1

    # A fresh machine: no local archive, but the remote already has a version.
    archive = archive_path(config, config.job("docs"))
    archive.unlink()
    (source / "two.txt").write_text("second\n", encoding="utf-8")

    second = run_backup(config, "docs", engine=engine, transport=transport)
    assert second.versions == 2  # pulled the remote, then appended a layer
    assert second.verified is True


def test_ephemeral_removes_remote_archive(tmp_path) -> None:
    config, _source = _config(tmp_path, ephemeral=True)
    remote = tmp_path / "remote"
    result = run_backup(config, "docs", engine=Zpaqfranz(), transport=LocalTransport(remote))
    assert result.removed is True
    assert result.verified is True
    assert not (remote / "backups" / "docs" / "docs.zpaq").exists()


def test_incremental_backup_and_restore(tmp_path) -> None:
    config, source = _config(tmp_path)
    remote = tmp_path / "remote"
    transport = LocalTransport(remote)
    engine = Zpaqfranz()

    first = run_backup(config, "docs", engine=engine, transport=transport)
    assert first.versions == 1
    assert first.verified is True
    assert first.remote_bytes == first.local_bytes
    remote_file = remote / "backups" / "docs" / "docs.zpaq"
    assert remote_file.is_file()

    # Second run with a change and a new file -> a second layer.
    (source / "one.txt").write_text("hello again\n", encoding="utf-8")
    (source / "two.txt").write_text("second\n", encoding="utf-8")
    second = run_backup(config, "docs", engine=engine, transport=transport)
    assert second.versions == 2
    assert second.remote_bytes == second.local_bytes

    # Run history recorded.
    with State(config.app.state_db) as state:
        assert len(state.history("docs")) == 2

    versions = list_versions(config, "docs", engine=engine, transport=transport)
    assert [v.number for v in versions] == [1, 2]

    files = list_files(config, "docs", engine=engine, transport=transport)
    assert any(entry.name.endswith("one.txt") for entry in files)

    dest = tmp_path / "restore"
    restore(config, "docs", dest, engine=engine, transport=transport, until=1)
    restored = next(dest.rglob("one.txt"))
    assert restored.read_text(encoding="utf-8") == "hello\n"
