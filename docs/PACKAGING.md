# Packaging

`packaging/build_packages.py` turns the built runtime into installers. The
package ships the Python application **and** the self-contained runtime
(`zpaqfranz` + vendored libs). The app has no third-party runtime dependencies,
so it runs from the system `python3` (3.11+).

| Format | Platform | Tool |
|---|---|---|
| `pkg` | macOS | `pkgbuild` |
| `deb` | Debian/Ubuntu | `dpkg-deb` |
| `rpm` | RHEL/CentOS/Oracle Linux | `rpmbuild` |
| `tarzst` | Arch and alike | `zstd` + stdlib `tarfile` |

## Usage

```sh
make host          # build the runtime for this platform first
make packages      # host-appropriate formats into dist/packages/
```

Or directly:

```sh
python3 packaging/build_packages.py --format deb,rpm,tarzst --target x86_64-linux-gnu
python3 packaging/build_packages.py --format pkg --target aarch64-darwin
```

`--format` defaults to the host's formats (`pkg,tarzst` on macOS;
`deb,rpm,tarzst` on Linux); formats whose tools are missing are skipped with a
warning. Other flags: `--version`, `--outdir` (default `dist/packages`),
`--work`.

## What's inside

```
/usr/lib/zpaqr/            # (macOS: /usr/local/lib/zpaqr)
├── zpaqr/                 # the Python application
├── dist/<target>/         # the built runtime (bin/zpaqfranz + lib/)
├── docs/                  # documentation
├── config/config.example.toml
├── README.md, PLAN.md
/usr/bin/zpaqr             # (macOS: /usr/local/bin/zpaqr) launcher
```

The launcher sets `ZPAQR_HOME` and `PYTHONPATH` and runs `python3 -m zpaqr`:

```sh
#!/bin/sh
set -eu
ZPAQR_HOME="${ZPAQR_HOME:-/usr/lib/zpaqr}"
export ZPAQR_HOME
PYTHONPATH="$ZPAQR_HOME${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONPATH
exec python3 -m zpaqr "$@"
```

`zpaqr.platform.repo_root()` honours `$ZPAQR_HOME`, so the installed app finds
`dist/<target>/` next to itself.

## Per-format notes

- **`pkg` is unsigned.** `pkgbuild` produces a working installer without an
  Apple Developer ID; Gatekeeper shows the usual "unidentified developer" prompt.
  Notarization is the only part that needs the certificate (see issue #8).
- **`deb`** declares `Depends: python3 (>= 3.11)` and installs with
  `dpkg-deb --root-owner-group` (root:root ownership).
- **`rpm`** is meant to be built **on the target distro** so its metadata and
  payload match. The release workflow builds it inside a **CentOS Stream 10**
  container, so the result is compatible with EL10 (Oracle Linux 10, RHEL 10).
  `_buildhost` is pinned to `zpaqr-build` so the builder's hostname is not
  embedded.
- **`tarzst`** is a relocatable tree for `pacman`-style installs (extract under
  `/`).

## CI

`.github/workflows/release.yml` runs on `v*` tags (or manually):

- `macos` (macos-latest): `make host` → `.pkg` + `.tar.zst`
- `linux-deb` (ubuntu-latest): `make host` → `.deb` + `.tar.zst`
- `linux-rpm` (ubuntu-latest, `docker run quay.io/centos/centos:stream10`):
  `make host` → `.rpm`
- `release`: attaches every artifact to the GitHub Release.

## Install

```sh
# Debian / Ubuntu
sudo dpkg -i zpaqr_<version>_amd64.deb

# RHEL / CentOS / Oracle Linux 10
sudo dnf install ./zpaqr-<version>-1.el10.x86_64.rpm

# macOS (unsigned)
sudo installer -pkg zpaqr-<version>-aarch64-darwin.pkg -target /

# Arch / alike
sudo tar --zstd -xf zpaqr-<version>-x86_64-linux-gnu.tar.zst -C /
```

Then:

```sh
zpaqr doctor
```
