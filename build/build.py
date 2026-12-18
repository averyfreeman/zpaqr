#!/usr/bin/env python3
"""Build zpaqfranz from source and vendor a SFTP-capable libcurl.

This is a *build-time* driver.  It is Python rather than shell on purpose
(PLAN.md §3.1): deterministic argument lists, no quoting, no environment drift.

Targets
-------
``aarch64-darwin``    native macOS arm64, Apple clang
``x86_64-linux-gnu``  cross-compiled with zig's clang + bundled glibc

Each target produces::

    dist/<target>/bin/zpaqfranz     built from pinned source with -DSFTP
    dist/<target>/lib/              vendored libcurl + its dependency closure
    dist/<target>/manifest.json     versions, hashes, resolved packages

zpaqfranz loads libcurl **dynamically** at run time (``dlopen``), so SFTP works
only when the process can find a SFTP-capable libcurl.  The vendored ``lib/``
directory is meant to be placed on ``DYLD_LIBRARY_PATH`` (macOS) or
``LD_LIBRARY_PATH`` (Linux); :class:`zpaqr.zpaqfranz.Zpaqfranz` does this
automatically when pointed at it.  See ``docs/BUILD.md`` and
``docs/ZPAQFRANZ_OPTIONS.md``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
DIST = ROOT / "dist"
CACHE = ROOT / "third_party" / "cache"
MAMBA_ROOT = BUILD / ".mamba"

ZPAQFRANZ_VERSION = "66.5"
ZPAQFRANZ_URL = (
    f"https://raw.githubusercontent.com/fcorbelli/zpaqfranz/{ZPAQFRANZ_VERSION}/zpaqfranz.cpp"
)
ZPAQFRANZ_SHA256 = "f087e2088cdbec95dce550bf76916b9d31aaa098102ee076f23abdbeccb24b17"

# conda-forge's libcurl is built with libssh2, so it provides the sftp protocol.
LIBCURL_SPEC = "libcurl>=8.9"
CHANNEL = "conda-forge"

# Libraries provided by the target OS; never vendored.
SYSTEM_SONAMES = {
    "libc.so.6",
    "libpthread.so.0",
    "libdl.so.2",
    "libm.so.6",
    "librt.so.1",
    "libresolv.so.2",
    "libgcc_s.so.1",
    "libstdc++.so.6",
}
SYSTEM_PREFIXES = ("/usr/lib/", "/System/", "/lib/", "/lib64/", "/usr/local/lib/")


@dataclass(frozen=True)
class Target:
    name: str
    platform: str  # conda subdir
    compiler: tuple[str, ...]
    flags: tuple[str, ...]
    lib_markers: tuple[str, ...]  # substrings identifying a shared library filename
    strip: tuple[str, ...] | None  # optional post-link strip command


TARGETS: dict[str, Target] = {
    "aarch64-darwin": Target(
        name="aarch64-darwin",
        platform="osx-arm64",
        compiler=("clang++", "-arch", "arm64", "-mmacosx-version-min=11.0"),
        flags=("-O2", "-std=c++11", "-Dunix", "-DNOJIT", "-DSFTP", "-pthread"),
        lib_markers=(".dylib",),
        strip=("strip",),
    ),
    "x86_64-linux-gnu": Target(
        name="x86_64-linux-gnu",
        platform="linux-64",
        compiler=("zig", "c++", "-target", "x86_64-linux-gnu"),
        flags=("-O2", "-std=c++11", "-Dunix", "-DNOJIT", "-DSFTP", "-pthread", "-s", "-ldl"),
        lib_markers=(".so",),
        strip=None,
    ),
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def log(message: str) -> None:
    print(f"[build] {message}", flush=True)


def run(cmd: list[str], *, env: dict[str, str] | None = None, capture: bool = False) -> str:
    log("+ " + " ".join(cmd))
    completed = subprocess.run(cmd, check=True, text=True, env=env, capture_output=capture)
    return (completed.stdout or "") if capture else ""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def host_target() -> str:
    """Name of the build target matching the running machine."""
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(
        platform.machine().lower(), platform.machine().lower()
    )
    if sys.platform == "darwin":
        name = f"{machine}-darwin"
    elif sys.platform.startswith("linux"):
        name = f"{machine}-linux-gnu"
    else:
        raise SystemExit(f"unsupported host platform: {sys.platform}/{machine}")
    if name not in TARGETS:
        raise SystemExit(f"no build target defined for host {name}")
    return name


def require(program: str) -> str:
    found = shutil.which(program)
    if not found:
        raise SystemExit(
            f"required build tool {program!r} not found on PATH; install it (see docs/BUILD.md)"
        )
    return found


# ---------------------------------------------------------------------------
# Source
# ---------------------------------------------------------------------------


def fetch_source(source: str | None) -> Path:
    if source:
        path = Path(source).expanduser().resolve()
        if not path.is_file():
            raise SystemExit(f"source not found: {path}")
        return path

    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / "zpaqfranz.cpp"
    if path.is_file() and sha256(path) == ZPAQFRANZ_SHA256:
        log(f"source cached: {path}")
        return path

    log(f"downloading zpaqfranz {ZPAQFRANZ_VERSION} source")
    tmp = path.with_suffix(".cpp.part")
    with urllib.request.urlopen(ZPAQFRANZ_URL) as response, tmp.open("wb") as handle:
        shutil.copyfileobj(response, handle)
    digest = sha256(tmp)
    if digest != ZPAQFRANZ_SHA256:
        tmp.unlink(missing_ok=True)
        raise SystemExit(f"source sha256 mismatch: {digest} != {ZPAQFRANZ_SHA256}")
    tmp.replace(path)
    return path


# ---------------------------------------------------------------------------
# Compile
# ---------------------------------------------------------------------------


def compile_target(target: Target, source: Path) -> Path:
    require(target.compiler[0])
    bin_dir = DIST / target.name / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    exe = bin_dir / "zpaqfranz"
    run([*target.compiler, *target.flags, str(source), "-o", str(exe)])
    if not exe.is_file():
        raise SystemExit(f"compilation produced no binary: {exe}")
    if target.strip:
        run([*target.strip, str(exe)])
    log(f"built {exe} ({exe.stat().st_size // 1024} KiB)")
    return exe


# ---------------------------------------------------------------------------
# Dependency discovery
# ---------------------------------------------------------------------------


def _deps_darwin(path: Path) -> list[str]:
    out = run(["otool", "-L", str(path)], capture=True)
    deps: list[str] = []
    for line in out.splitlines()[1:]:
        token = line.strip().split(" ", 1)[0]
        if token:
            deps.append(token)
    return deps


def _elf_needed(path: Path) -> list[str]:
    """Return DT_NEEDED sonames of an ELF64 file (pure Python, no readelf)."""
    data = path.read_bytes()
    if data[:4] != b"\x7fELF" or data[4] != 2:  # ELF64 only
        return []
    endian = "<" if data[5] == 1 else ">"
    e_shoff = struct.unpack_from(endian + "Q", data, 0x28)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(endian + "HHH", data, 0x3A)

    sections: list[tuple[int, int, int, int]] = []
    for index in range(e_shnum):
        offset = e_shoff + index * e_shentsize
        name_off, _s_type, _flags, _addr, s_offset, s_size = struct.unpack_from(
            endian + "IIQQQQ", data, offset
        )
        sections.append((name_off, s_offset, s_size, index))

    _no, shstr_off, shstr_size, _i = sections[e_shstrndx]
    shstr = data[shstr_off : shstr_off + shstr_size]

    def section_name(offset: int) -> str:
        end = shstr.find(b"\x00", offset)
        return shstr[offset:end].decode("latin-1")

    dynstr: bytes | None = None
    dynamic: tuple[int, int] | None = None
    for name_off, s_offset, s_size, _index in sections:
        name = section_name(name_off)
        if name == ".dynstr":
            dynstr = data[s_offset : s_offset + s_size]
        elif name == ".dynamic":
            dynamic = (s_offset, s_size)
    if dynstr is None or dynamic is None:
        return []

    needed: list[str] = []
    offset, size = dynamic
    for pos in range(offset, offset + size, 16):
        d_tag, d_val = struct.unpack_from(endian + "QQ", data, pos)
        if d_tag == 0:  # DT_NULL
            break
        if d_tag == 1:  # DT_NEEDED
            end = dynstr.find(b"\x00", d_val)
            needed.append(dynstr[d_val:end].decode("latin-1"))
    return needed


def _closure(
    seeds: list[str],
    index: dict[str, Path],
    deps_of,
) -> dict[str, Path]:
    resolved: dict[str, Path] = {}
    queue = list(seeds)
    while queue:
        name = queue.pop()
        if name in resolved or name not in index:
            continue
        path = index[name]
        resolved[name] = path
        for dep in deps_of(path):
            if dep.startswith(SYSTEM_PREFIXES):
                continue
            dep_name = dep.rsplit("/", 1)[-1]
            if dep_name in SYSTEM_SONAMES or dep_name in resolved:
                continue
            queue.append(dep_name)
    return resolved


# ---------------------------------------------------------------------------
# Vendor libcurl (and its dependency closure) with micromamba
# ---------------------------------------------------------------------------


def _mamba_json(target: Target, prefix: Path, env: dict[str, str]) -> dict:
    cmd = [
        "micromamba",
        "create",
        "-y",
        "--json",
        "-p",
        str(prefix),
        "--platform",
        target.platform,
        "-c",
        CHANNEL,
        "--download-only",
        LIBCURL_SPEC,
    ]
    out = run(cmd, env=env, capture=True)
    start = out.find("{")
    if start == -1:
        raise SystemExit(f"could not parse micromamba output:\n{out}")
    return json.loads(out[start:])


def vendor_libcurl(target: Target) -> tuple[Path, list[dict]]:
    require("micromamba")
    lib_dir = DIST / target.name / "lib"
    lib_dir.mkdir(parents=True, exist_ok=True)

    root = MAMBA_ROOT / target.platform
    prefix = root / "prefix"
    env = {**os.environ, "MAMBA_ROOT_PREFIX": str(root)}
    log(f"resolving {LIBCURL_SPEC} for {target.platform} via {CHANNEL}")
    transaction = _mamba_json(target, prefix, env)
    link = transaction.get("actions", {}).get("LINK", [])
    if not link:
        raise SystemExit("micromamba returned no packages to link")

    packages: list[dict] = []
    index: dict[str, Path] = {}
    pkgs_root = root / "pkgs"
    for entry in link:
        packages.append(
            {"name": entry["name"], "version": entry["version"], "build": entry["build"]}
        )
        pkg_dir = _find_pkg_dir(pkgs_root, entry["fn"])
        if pkg_dir is None:
            log(f"warning: extracted package not found for {entry['fn']}")
            continue
        pkg_lib = pkg_dir / "lib"
        if not pkg_lib.is_dir():
            continue
        for item in sorted(pkg_lib.iterdir()):
            if any(marker in item.name for marker in target.lib_markers):
                index.setdefault(item.name, item)

    seeds = [name for name in index if name.startswith("libcurl")]
    if not seeds:
        raise SystemExit("no libcurl shared library found in the resolved packages")

    deps_of = _deps_darwin if target.platform.startswith("osx") else _elf_needed
    closure = _closure(seeds, index, deps_of)

    for name, src in sorted(closure.items()):
        shutil.copy2(src, lib_dir / name)  # follows symlinks -> self-contained file

    log(f"vendored {len(closure)} shared libraries into {lib_dir} ({_dir_size(lib_dir)})")
    verify_closure(lib_dir, target)
    return lib_dir, packages


def verify_closure(lib_dir: Path, target: Target) -> None:
    """Fail if any vendored library needs a non-system library we did not bundle."""
    deps_of = _deps_darwin if target.platform.startswith("osx") else _elf_needed
    present = {item.name for item in lib_dir.iterdir() if item.is_file()}
    missing: set[str] = set()
    for name in sorted(present):
        for dep in deps_of(lib_dir / name):
            if dep.startswith(SYSTEM_PREFIXES):
                continue
            dep_name = dep.rsplit("/", 1)[-1]
            if dep_name in SYSTEM_SONAMES or dep_name in present:
                continue
            missing.add(f"{name} -> {dep_name}")
    if missing:
        raise SystemExit("incomplete vendored closure:\n  " + "\n  ".join(sorted(missing)))
    log(f"verified closure: {len(present)} libraries, all dependencies satisfied")


def _find_pkg_dir(pkgs_root: Path, filename: str) -> Path | None:
    stem = filename
    for suffix in (".conda", ".tar.bz2"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    for candidate in pkgs_root.rglob(stem):
        if candidate.is_dir():
            return candidate
    return None


def _dir_size(path: Path) -> str:
    total = sum(item.stat().st_size for item in path.iterdir() if item.is_file())
    return f"{total / (1024 * 1024):.1f} MiB"


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------


def write_manifest(target: Target, exe: Path, lib_dir: Path, packages: list[dict]) -> Path:
    libs = [
        {"name": item.name, "size": item.stat().st_size}
        for item in sorted(lib_dir.iterdir())
        if item.is_file()
    ]
    manifest = {
        "target": target.name,
        "platform": target.platform,
        "zpaqfranz": {
            "version": ZPAQFRANZ_VERSION,
            "source_url": ZPAQFRANZ_URL,
            "source_sha256": ZPAQFRANZ_SHA256,
            "compiler": list(target.compiler),
            "flags": list(target.flags),
            "binary_sha256": sha256(exe),
            "binary_size": exe.stat().st_size,
        },
        "libcurl_spec": LIBCURL_SPEC,
        "channel": CHANNEL,
        "packages": packages,
        "libraries": libs,
        "library_path": str(lib_dir.relative_to(ROOT)),
    }
    path = DIST / target.name / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    log(f"wrote {path}")
    return path


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------


def build(target: Target, *, source: str | None = None, skip_vendor: bool = False) -> None:
    log(f"=== building {target.name} ===")
    src = fetch_source(source)
    exe = compile_target(target, src)
    if skip_vendor:
        lib_dir = DIST / target.name / "lib"
        lib_dir.mkdir(parents=True, exist_ok=True)
        packages: list[dict] = []
    else:
        lib_dir, packages = vendor_libcurl(target)
    write_manifest(target, exe, lib_dir, packages)
    log(f"=== done: {DIST / target.name} ===")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("targets", nargs="*", help="target names, or 'all'")
    parser.add_argument("--host", action="store_true", help="build only the host target")
    parser.add_argument("--source", default=None, help="use a local zpaqfranz.cpp")
    parser.add_argument("--skip-vendor", action="store_true", help="compile only")
    parser.add_argument("--list", action="store_true", help="list targets and exit")
    args = parser.parse_args(argv)

    if args.list:
        for name in TARGETS:
            print(name)
        return 0

    if args.host:
        names = [host_target()]
    else:
        names = args.targets or ["all"]
        if "all" in names:
            names = list(TARGETS)
    for name in names:
        if name not in TARGETS:
            raise SystemExit(f"unknown target {name!r}; known: {', '.join(TARGETS)}")
        build(TARGETS[name], source=args.source, skip_vendor=args.skip_vendor)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
