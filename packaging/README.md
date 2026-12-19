# Packaging / service definitions

`zpaqr run-due` is the scheduled entry point: it starts every job whose
`schedule` has come around, using the recorded last run. A single periodic timer
therefore drives all jobs.

Generate a definition with the real paths resolved:

```sh
.venv/bin/python -m zpaqr schedule --format launchd > ~/Library/LaunchAgents/com.avery.zpaqr.plist
.venv/bin/python -m zpaqr schedule --format systemd
```

The files in this directory are illustrative examples with placeholder paths.

## macOS (launchd)

```sh
cp packaging/launchd/com.avery.zpaqr.plist ~/Library/LaunchAgents/
# edit the paths, then:
launchctl load ~/Library/LaunchAgents/com.avery.zpaqr.plist
launchctl list | grep zpaqr
```

## Linux (systemd)

```sh
cp packaging/systemd/zpaqr.service packaging/systemd/zpaqr.timer /etc/systemd/system/
# edit the paths, then:
sudo systemctl enable --now zpaqr.timer
systemctl list-timers zpaqr.timer
```
