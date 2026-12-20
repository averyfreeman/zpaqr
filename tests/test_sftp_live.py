"""Live smoke test against rsync.net (opt-in).

Run with::

    ZPAQR_LIVE=1 ZPAQR_LIVE_HOST=… ZPAQR_LIVE_USER=… ZPAQR_LIVE_REMOTE_ROOT=… \
        .venv/bin/python -m pytest tests/test_sftp_live.py -v

Connection details come from the environment so no account identifiers live in
the repository.  Artifacts are intentionally **left on the server** after the
first run so they can be inspected (see PLAN.md).  Remove them with::

    .venv/bin/python -m zpaqr cleanup zpaqr-test --yes
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from zpaqr.backup import run_backup
from zpaqr.config import Config
from zpaqr.platform import default_binary, default_lib_dir
from zpaqr.restore import list_versions
from zpaqr.transport import make_transport
from zpaqr.zpaqfranz import Zpaqfranz

REPO = Path(__file__).resolve().parents[1]
SECRET = REPO / "secrets" / "rsync.net" / "id_ed25519"
LIVE = os.environ.get("ZPAQR_LIVE") == "1"
JOB = "zpaqr-test"

# Real connection details come from the environment (no account ids in-repo).
HOST = os.environ.get("ZPAQR_LIVE_HOST", "rsync.example.net")
USER = os.environ.get("ZPAQR_LIVE_USER", "user1234")
REMOTE_ROOT = os.environ.get("ZPAQR_LIVE_REMOTE_ROOT", "/home/user/backups")

pytestmark = pytest.mark.skipif(
    not (LIVE and SECRET.is_file()),
    reason=(
        "set ZPAQR_LIVE=1, ZPAQR_LIVE_HOST/USER/REMOTE_ROOT, and provide "
        "secrets/rsync.net/id_ed25519"
    ),
)


def _config(tmp_path) -> Config:
    source = tmp_path / "payload"
    source.mkdir()
    (source / "hello.txt").write_text("hello from zpaqr\n", encoding="utf-8")
    (source / "notes.md").write_text("# zpaqr live test\n", encoding="utf-8")
    return Config.from_dict(
        {
            "app": {
                "data_dir": str(tmp_path / "staging"),
                "state_db": str(tmp_path / "run.db"),
            },
            "servers": [
                {
                    "name": "rsync.net",
                    "host": HOST,
                    "user": USER,
                    "identity_file": str(SECRET),
                    "remote_root": REMOTE_ROOT,
                    "transport": "sftp",
                }
            ],
            "jobs": [
                {
                    "name": JOB,
                    "server": "rsync.net",
                    "sources": [str(source)],
                    "method": "m1",
                    "encrypt": True,
                    "key_ref": "env:ZPAQR_LIVE_KEY",
                }
            ],
        }
    )


def test_live_backup_and_list(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ZPAQR_LIVE_KEY", "zpaqr-live-test-key")
    config = _config(tmp_path)
    engine = Zpaqfranz(str(default_binary()), lib_dir=default_lib_dir())
    transport = make_transport(config.server("rsync.net"), engine)

    result = run_backup(config, JOB, engine=engine, transport=transport)
    assert result.verified is True
    assert result.versions >= 1
    assert result.remote_file.startswith(REMOTE_ROOT)

    versions = list_versions(config, JOB, engine=engine, transport=transport, refresh=True)
    assert len(versions) == result.versions
