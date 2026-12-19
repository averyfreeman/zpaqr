"""Local filesystem statistics."""

from __future__ import annotations

from zpaqr.config import Config
from zpaqr.stats import dir_size, local_stats


def test_dir_size(tmp_path) -> None:
    (tmp_path / "a").write_bytes(b"12345")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b").write_bytes(b"123")
    assert dir_size(tmp_path) == 8
    assert dir_size(tmp_path / "missing") == 0


def test_local_stats(tmp_path) -> None:
    config = Config.from_dict({"app": {"data_dir": str(tmp_path)}})
    stats = local_stats(config)
    assert stats.data_dir == str(tmp_path)
    assert stats.disk_total > 0
    assert 0.0 <= stats.disk_used_pct <= 100.0
