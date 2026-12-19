"""Generate service definitions for scheduled runs (launchd, systemd).

The scheduled entry point is ``zpaqr run-due``: it checks each job's schedule
against its last recorded run and starts the ones that are due.  A periodic
timer therefore needs no per-job service.
"""

from __future__ import annotations

from pathlib import Path

from .config import Config

LABEL = "com.avery.zpaqr"


def _resolved(config_path: str | Path, python: str | None) -> tuple[str, str]:
    root = Path(__file__).resolve().parents[2]
    interpreter = python or str(root / ".venv" / "bin" / "python")
    return interpreter, str(Path(config_path).expanduser().resolve())


def launchd_plist(
    config: Config,
    *,
    config_path: str | Path = "config/config.toml",
    python: str | None = None,
    interval_seconds: int = 900,
) -> str:
    interpreter, resolved_config = _resolved(config_path, python)
    log = Path(resolved_config).parent / "zpaqr.log"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{interpreter}</string>
    <string>-m</string><string>zpaqr</string>
    <string>run-due</string>
    <string>--config</string><string>{resolved_config}</string>
  </array>
  <key>StartInterval</key><integer>{interval_seconds}</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>{log}</string>
  <key>StandardErrorPath</key><string>{log}</string>
</dict>
</plist>
"""


def systemd_service(
    config: Config,
    *,
    config_path: str | Path = "config/config.toml",
    python: str | None = None,
) -> str:
    interpreter, resolved_config = _resolved(config_path, python)
    return f"""[Unit]
Description=zpaqr scheduled backups
After=network-online.target

[Service]
Type=oneshot
WorkingDirectory={Path(interpreter).parents[2]}
ExecStart={interpreter} -m zpaqr run-due --config {resolved_config}
"""


def systemd_timer(*, interval_minutes: int = 15) -> str:
    return f"""[Unit]
Description=Run zpaqr due jobs periodically

[Timer]
OnBootSec=5min
OnUnitActiveSec={interval_minutes}min
Persistent=true

[Install]
WantedBy=timers.target
"""
