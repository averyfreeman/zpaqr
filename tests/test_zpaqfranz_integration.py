"""End-to-end tests against a real zpaqfranz binary (skipped when absent)."""

from __future__ import annotations

import shutil

import pytest

from zpaqr.errors import ArchiveError, ZpaqfranzNotFoundError
from zpaqr.zpaqfranz import Zpaqfranz

pytestmark = pytest.mark.skipif(
    shutil.which("zpaqfranz") is None, reason="zpaqfranz not installed"
)


def _seed(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_text("hello world\n", encoding="utf-8")
    return src


def test_incremental_roundtrip(tmp_path) -> None:
    src = _seed(tmp_path)
    archive = tmp_path / "arch.zpaq"
    zf = Zpaqfranz()

    zf.add(str(archive), [str(src)], key="testpass", method="m1")
    assert len(zf.versions(str(archive), key="testpass")) == 1

    (src / "a.txt").write_text("hello world modified\n", encoding="utf-8")
    (src / "b.txt").write_text("second\n", encoding="utf-8")
    zf.add(str(archive), [str(src)], key="testpass", method="m1")

    versions = zf.versions(str(archive), key="testpass")
    assert len(versions) == 2
    assert versions[0].timestamp <= versions[1].timestamp

    names = {e.name for e in zf.list_files(str(archive), key="testpass")}
    assert any(n.endswith("a.txt") for n in names)
    assert any(n.endswith("b.txt") for n in names)

    zf.test(str(archive), key="testpass")

    dest = tmp_path / "out"
    zf.extract(str(archive), str(dest), key="testpass", until=1)
    # Absolute source paths are stored verbatim, so locate the restored file.
    restored = next(dest.rglob("a.txt"))
    assert restored.read_text(encoding="utf-8") == "hello world\n"


def test_wrong_key_is_detected(tmp_path) -> None:
    """zpaqfranz returns 0 for a wrong key, so the wrapper must catch it."""
    src = _seed(tmp_path)
    archive = tmp_path / "arch.zpaq"
    zf = Zpaqfranz()
    zf.add(str(archive), [str(src)], key="right", method="m1")
    with pytest.raises(ArchiveError):
        zf.versions(str(archive), key="wrong")


def test_missing_binary_raises() -> None:
    with pytest.raises(ZpaqfranzNotFoundError):
        Zpaqfranz("/nonexistent/zpaqfranz-binary")
