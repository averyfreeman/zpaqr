"""Service definition generation."""

from __future__ import annotations

from zpaqr.config import Config
from zpaqr.packaging import launchd_plist, systemd_service, systemd_timer


def _config(tmp_path) -> Config:
    return Config.from_dict({"app": {"data_dir": str(tmp_path / "staging")}})


def test_launchd_plist(tmp_path) -> None:
    plist = launchd_plist(
        _config(tmp_path), config_path=tmp_path / "config.toml", python="/usr/bin/python3"
    )
    assert "run-due" in plist
    assert "/usr/bin/python3" in plist
    assert str(tmp_path / "config.toml") in plist
    assert "com.avery.zpaqr" in plist


def test_systemd_service(tmp_path) -> None:
    unit = systemd_service(
        _config(tmp_path), config_path=tmp_path / "config.toml", python="/usr/bin/python3"
    )
    assert "ExecStart=/usr/bin/python3 -m zpaqr run-due" in unit
    assert "[Service]" in unit


def test_systemd_timer() -> None:
    timer = systemd_timer(interval_minutes=30)
    assert "OnUnitActiveSec=30min" in timer
    assert "WantedBy=timers.target" in timer
