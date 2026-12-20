#!/usr/bin/env python3
"""Build distributable packages from the built runtime.

The package ships the Python application plus the self-contained runtime
(``zpaqfranz`` + vendored libs).  Python has no third-party runtime
dependencies, so the app runs from the system ``python3``.

Usage::

    python3 packaging/build_packages.py --format pkg --target aarch64-darwin
    python3 packaging/build_packages.py --format deb,rpm,tarzst \\
        --target x86_64-linux-gnu --outdir dist/packages

Formats: ``pkg`` (macOS, unsigned), ``deb``, ``rpm``, ``tarzst``.

The RPM is meant to be built on the target distro (e.g. a CentOS Stream 10 /
Oracle Linux 10 container) so its metadata and payload match that toolchain.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"

NAME = "zpaqr"
SUMMARY = "zpaq-based backup software for rsync.net"
MAINTAINER = "Avery Freeman <averyfreeman@gmail.com>"
URL = "https://github.com/averyfreeman/zpaqr"
LICENSE = "MIT"
DESCRIPTION = (
    "zpaqr is a local-first backup tool for rsync.net and other non-interactive\n"
    "SSH servers: incremental, encrypted, versioned backups, a web UI, ZFS\n"
    "snapshot browsing, and a safe .ssh sync."
)


@dataclass(frozen=True)
class Target:
    name: str
    family: str  # "linux" | "darwin"
    arch: str  # "x86_64" | "aarch64"
    prefix: str  # "/usr" | "/usr/local"


TARGETS: dict[str, Target] = {
    "aarch64-darwin": Target("aarch64-darwin", "darwin", "aarch64", "/usr/local"),
    "x86_64-linux-gnu": Target("x86_64-linux-gnu", "linux", "x86_64", "/usr"),
    "aarch64-linux-gnu": Target("aarch64-linux-gnu", "linux", "aarch64", "/usr"),
}

DEB_ARCH = {"x86_64": "amd64", "aarch64": "arm64"}
RPM_ARCH = {"x86_64": "x86_64", "aarch64": "aarch64"}

FORMAT_TOOLS = {
    "pkg": ("pkgbuild",),
    "deb": ("dpkg-deb",),
    "rpm": ("rpmbuild",),
    "tarzst": ("zstd",),
}


def log(message: str) -> None:
    print(f"[pkg] {message}", flush=True)


def run(cmd: list[str], *, cwd: Path | None = None) -> None:
    log("+ " + " ".join(cmd))
    subprocess.run(cmd, cwd=cwd, check=True)


def package_version() -> str:
    text = (ROOT / "src" / "zpaqr" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not match:
        raise SystemExit("could not read __version__ from src/zpaqr/__init__.py")
    return match.group(1)


def host_target() -> str:
    import platform as _platform

    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(
        _platform.machine().lower(), _platform.machine().lower()
    )
    if sys.platform == "darwin":
        return f"{machine}-darwin"
    return f"{machine}-linux-gnu"


def host_formats(target_name: str) -> list[str]:
    """Formats to build by default for a target."""
    if target_name.endswith("darwin"):
        return ["pkg", "tarzst"]
    return ["deb", "rpm", "tarzst"]


# ---------------------------------------------------------------------------
# Stage the install tree
# ---------------------------------------------------------------------------


def _copy_tree(source: Path, dest: Path) -> None:
    shutil.copytree(
        source, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )


def stage(target: Target, version: str, dest: Path) -> Path:
    """Create the install tree for ``target`` under ``dest`` and return it."""
    if dest.exists():
        shutil.rmtree(dest)
    lib_rel = f"{target.prefix}/lib/{NAME}".lstrip("/")
    lib_dir = dest / lib_rel
    lib_dir.mkdir(parents=True)

    runtime = DIST / target.name
    if not (runtime / "bin" / "zpaqfranz").is_file():
        raise SystemExit(
            f"runtime not built for {target.name}; run `make host` (or the target) first"
        )

    _copy_tree(ROOT / "src" / "zpaqr", lib_dir / "zpaqr")
    _copy_tree(runtime, lib_dir / "dist" / target.name)
    (lib_dir / "docs").mkdir()
    for doc in (ROOT / "docs").glob("*.md"):
        shutil.copy2(doc, lib_dir / "docs" / doc.name)
    shutil.copy2(ROOT / "README.md", lib_dir / "README.md")
    shutil.copy2(ROOT / "PLAN.md", lib_dir / "PLAN.md")
    (lib_dir / "config").mkdir()
    shutil.copy2(
        ROOT / "config" / "config.example.toml", lib_dir / "config" / "config.example.toml"
    )

    home = f"{target.prefix}/lib/{NAME}"
    bin_dir = dest / f"{target.prefix}/bin".lstrip("/")
    bin_dir.mkdir(parents=True, exist_ok=True)
    launcher = bin_dir / NAME
    launcher.write_text(
        "#!/bin/sh\n"
        "set -eu\n"
        f'ZPAQR_HOME="${{ZPAQR_HOME:-{home}}}"\n'
        "export ZPAQR_HOME\n"
        'PYTHONPATH="$ZPAQR_HOME${PYTHONPATH:+:$PYTHONPATH}"\n'
        "export PYTHONPATH\n"
        'exec python3 -m zpaqr "$@"\n',
        encoding="utf-8",
    )
    launcher.chmod(0o755)
    log(f"staged {target.name} -> {dest}")
    return dest


# ---------------------------------------------------------------------------
# Formats
# ---------------------------------------------------------------------------


def build_tarzst(staged: Path, target: Target, version: str, outdir: Path) -> Path:
    out = outdir / f"{NAME}-{version}-{target.name}.tar.zst"
    tar_path = out.with_suffix(".tar")
    with tarfile.open(tar_path, "w") as archive:
        # A single recursive add; adding each rglob entry would duplicate every
        # directory's subtree.
        archive.add(staged, arcname=".")
    run(["zstd", "-q", "-f", "-T0", str(tar_path), "-o", str(out)])
    tar_path.unlink(missing_ok=True)
    return out


def build_deb(staged: Path, target: Target, version: str, outdir: Path) -> Path:
    control_dir = staged / "DEBIAN"
    control_dir.mkdir()
    (control_dir / "control").write_text(
        "\n".join(
            [
                f"Package: {NAME}",
                f"Version: {version}",
                f"Architecture: {DEB_ARCH[target.arch]}",
                f"Maintainer: {MAINTAINER}",
                "Depends: python3 (>= 3.11)",
                "Section: utils",
                "Priority: optional",
                f"Homepage: {URL}",
                f"Description: {SUMMARY}",
                " " + DESCRIPTION.replace("\n", "\n "),
                "",
            ]
        ),
        encoding="utf-8",
    )
    out = outdir / f"{NAME}_{version}_{DEB_ARCH[target.arch]}.deb"
    run(["dpkg-deb", "--build", "--root-owner-group", str(staged), str(out)])
    shutil.rmtree(control_dir)
    return out


RPM_SPEC = """\
Name:           {name}
Version:        {version}
Release:        1%{{?dist}}
Summary:        {summary}
License:        {license}
URL:            {url}
BuildArch:      {arch}
Requires:       python3 >= 3.11
AutoReqProv:    no

%description
{description}

%install
rm -rf %{{buildroot}}
mkdir -p %{{buildroot}}
cp -a {staged}/. %{{buildroot}}/

%files
{prefix}/lib/{name}
{prefix}/bin/{name}
"""


def build_rpm(staged: Path, target: Target, version: str, outdir: Path, work: Path) -> Path:
    topdir = work / "rpmbuild"
    for sub in ("BUILD", "RPMS", "SOURCES", "SPECS", "BUILDROOT"):
        (topdir / sub).mkdir(parents=True, exist_ok=True)
    spec = topdir / "SPECS" / f"{NAME}.spec"
    spec.write_text(
        RPM_SPEC.format(
            name=NAME,
            version=version,
            summary=SUMMARY,
            license=LICENSE,
            url=URL,
            arch=RPM_ARCH[target.arch],
            description=DESCRIPTION,
            staged=staged,
            prefix=target.prefix,
        ),
        encoding="utf-8",
    )
    run(
        [
            "rpmbuild", "-bb",
            "--define", f"_topdir {topdir}",
            "--define", "_buildhost zpaqr-build",
            str(spec),
        ]
    )
    produced = sorted((topdir / "RPMS" / RPM_ARCH[target.arch]).glob("*.rpm"))
    if not produced:
        raise SystemExit("rpmbuild produced no .rpm")
    out = outdir / produced[-1].name
    shutil.copy2(produced[-1], out)
    return out


def build_pkg(staged: Path, target: Target, version: str, outdir: Path) -> Path:
    out = outdir / f"{NAME}-{version}-{target.name}.pkg"
    run(
        [
            "pkgbuild",
            "--root", str(staged),
            "--identifier", "com.avery.zpaqr",
            "--version", version,
            "--install-location", "/",
            str(out),
        ]
    )
    return out


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--format", default=None, help="pkg, deb, rpm, tarzst (default: host-appropriate)"
    )
    parser.add_argument("--target", default=None, help="build target (default: host)")
    parser.add_argument("--version", default=None, help="package version (default: from source)")
    parser.add_argument("--outdir", default="dist/packages", help="output directory")
    parser.add_argument("--work", default="build/.pkgwork", help="scratch directory")
    args = parser.parse_args(argv)

    version = args.version or package_version()
    target_name = args.target or host_target()
    target = TARGETS.get(target_name)
    if target is None:
        raise SystemExit(f"unknown target {args.target!r}; known: {', '.join(TARGETS)}")

    formats = (
        [f.strip() for f in args.format.split(",") if f.strip()]
        if args.format
        else host_formats(target_name)
    )
    outdir = (ROOT / args.outdir).resolve() if not os.path.isabs(args.outdir) else Path(args.outdir)
    work = (ROOT / args.work).resolve() if not os.path.isabs(args.work) else Path(args.work)
    outdir.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)

    builders = {
        "tarzst": lambda staged: build_tarzst(staged, target, version, outdir),
        "deb": lambda staged: build_deb(staged, target, version, outdir),
        "rpm": lambda staged: build_rpm(staged, target, version, outdir, work),
        "pkg": lambda staged: build_pkg(staged, target, version, outdir),
    }
    for fmt in formats:
        if fmt not in builders:
            raise SystemExit(f"unknown format {fmt!r}; known: {', '.join(builders)}")
        missing = [tool for tool in FORMAT_TOOLS[fmt] if shutil.which(tool) is None]
        if missing:
            log(f"skipping {fmt}: missing {', '.join(missing)}")
            continue
        staged = stage(target, version, work / f"stage-{fmt}")
        out = builders[fmt](staged)
        log(f"built {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
