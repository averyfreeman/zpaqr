# Configuration

`zpaqr` reads TOML. The default path is `config/config.toml`; every command that
needs it takes `--config PATH`. Start from `config/config.example.toml`.

Secrets are never stored inline: `key_ref` and `password_ref` point at a
resolution scheme.

## `[app]`

| Key | Default | Meaning |
|---|---|---|
| `listen` | `127.0.0.1:8787` | host:port for `zpaqr serve`. |
| `data_dir` | `./staging` | local working dir for `.zpaq` archives. |
| `state_db` | `./run/zpaqr.db` | SQLite run history. |
| `zpaqfranz_path` | `zpaqfranz` | binary path; auto-detects the built bundle. |
| `lib_dir` | (unset) | vendored SFTP libcurl dir; auto-detects `dist/<target>/lib`. |

## `[[servers]]`

| Key | Required | Meaning |
|---|---|---|
| `name` | yes | identifier referenced by jobs. |
| `host` | yes | hostname (e.g. `rsync.example.net`). |
| `user` | yes | SSH user. |
| `port` | no (22) | SSH port. |
| `identity_file` | no | private key for SSH/SFTP. |
| `known_hosts` | no | `UserKnownHostsFile` for `ssh`/`scp`. |
| `remote_root` | no (`.`) | remote base dir; archives go to `<remote_root>/<job>/`. |
| `transport` | no (`sftp`) | `sftp`, `rsync`, or `local`. |
| `zfs` | no (`false`) | show the ZFS browser link in the UI. |
| `password_ref` | no | secret ref for password auth (SFTP). |
| `bandwidth` | no | SFTP bandwidth limit (e.g. `5m`). |

## `[[jobs]]`

| Key | Required | Meaning |
|---|---|---|
| `name` | yes | job identifier. |
| `server` | yes | a `[[servers]]` name. |
| `sources` | yes | files/dirs to back up (`~` allowed). |
| `exclude` | no | glob patterns passed to zpaqfranz as `-not` (e.g. `["*.tmp", "node_modules"]`). |
| `method` | no | zpaqfranz method (`m1`…`m5`, `fast`, `ultra`, …). |
| `encrypt` | no (`false`) | if true, `key_ref` is required. |
| `key_ref` | when encrypted | secret ref for the archive key. |
| `retention` | no | spec for `zpaqr prune` (e.g. `7d4w12my`). |
| `schedule` | no | for `zpaqr run-due` (see below). |
| `ephemeral` | no (`false`) | remove the remote archive right after a run (test jobs). |

## `[ssh]`

Defaults for `zpaqr ssh-sync`. Globs use shell-style matching.

| Key | Default | Meaning |
|---|---|---|
| `local_dir` | `~/.ssh` | local source directory. |
| `remote_dir` | `.ssh` | remote target directory. |
| `include` | `["authorized_keys", "config", "known_hosts", "*.pub"]` | only these files are considered. |
| `exclude` | `[]` | drop these (applied after `include`). |

Private keys are **out of scope by default**; add `"id_*"` to `include` to sync
them.

## Secret references

| Scheme | Example | Resolution |
|---|---|---|
| `env:NAME` | `env:ZPAQR_PASSPHRASE` | environment variable. |
| `file:PATH` | `file:~/.secrets/zpaqr` | file contents (trailing newline stripped). |
| `keychain:NAME` | `keychain:zpaqr` | macOS keychain (`security -w`). |
| `prompt:LABEL` | `prompt:passphrase` | interactive prompt (never stored). |

## `[ssh]` example

```toml
[ssh]
local_dir = "~/.ssh"
remote_dir = ".ssh"
include = ["authorized_keys", "config", "known_hosts", "*.pub"]
exclude = ["*recovery*"]
```

## Schedules

Used by `zpaqr run-due` (run periodically by launchd/systemd):

```
daily 03:30          once a day at 03:30
weekly sun 04:00     once a week on the given weekday
hourly               once an hour
every 6h / every 90m a fixed interval
```

`run-due` compares each schedule to the job's last recorded run and starts the
jobs that are due, so a single timer drives every job.

## Example

```toml
[app]
data_dir = "./staging"
state_db = "./run/zpaqr.db"

[[servers]]
name = "rsync.net"
host = "rsync.example.net"
user = "user1234"
identity_file = "./secrets/rsync.net/id_ed25519"
remote_root = "/home/user/backups"
transport = "sftp"
zfs = true

[[jobs]]
name = "home-docs"
server = "rsync.net"
sources = ["~/Documents", "~/Projects"]
method = "m5"
encrypt = true
key_ref = "env:ZPAQR_PASSPHRASE"
retention = "7d4w12my"
schedule = "daily 03:30"
```
