#!/usr/bin/env python3
"""Build zpaqfranz and a minimal SFTP-capable libcurl from source.

This is a *build-time* driver.  It is Python rather than shell on purpose
(PLAN.md §3.1): deterministic argument lists, no quoting, no environment drift.

Targets
-------
``aarch64-darwin``    native macOS arm64, Apple clang
``x86_64-linux-gnu``  native on Linux x86-64; cross-compiled with zig on macOS

For each target this produces::

    dist/<target>/bin/zpaqfranz     built from pinned source with -DSFTP
    dist/<target>/lib/              built libcurl + libssh2 + libcrypto + libz
    dist/<target>/manifest.json     versions, hashes, resolved packages

Both `zpaqfranz` and `libcurl` are built from pinned sources.  libcurl is built
*minimal* — SFTP via libssh2 only, with TLS, libpsl, nghttp2, GSSAPI, zlib,
brotli and zstd disabled — so the bundle is ~7 MiB instead of ~54 MiB (the
conda-forge libcurl drags in ICU via libpsl).  See ``docs/BUILD.md`` and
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
import tarfile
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

LIBCURL_VERSION = "8.24.0"
LIBCURL_URL = f"https://curl.se/download/curl-{LIBCURL_VERSION}.tar.gz"
LIBCURL_SHA256 = "879678355aba249bff88332d297dae28c606dbd435720faa52d166c2abf15ef4"

# libssh2 pulls its own crypto (openssl) and zlib from conda-forge; we use its
# headers/libs to build libcurl, then vendor the runtime libraries.
BUILD_DEPS_SPEC = "libssh2"
CHANNEL = "conda-forge"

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
    compiler: tuple[str, ...]  # zpaqfranz C++ compiler
    flags: tuple[str, ...]
    lib_markers: tuple[str, ...]  # substrings identifying a shared library filename
    strip: tuple[str, ...] | None  # optional post-link strip command
    darwin: bool


TARGETS: dict[str, Target] = {
    "aarch64-darwin": Target(
        name="aarch64-darwin",
        platform="osx-arm64",
        compiler=("clang++", "-arch", "arm64", "-mmacosx-version-min=11.0"),
        flags=("-O2", "-std=c++11", "-Dunix", "-DNOJIT", "-DSFTP", "-pthread"),
        lib_markers=(".dylib",),
        strip=("strip",),
        darwin=True,
    ),
    "x86_64-linux-gnu": Target(
        name="x86_64-linux-gnu",
        platform="linux-64",
        compiler=("zig", "c++", "-target", "x86_64-linux-gnu"),
        flags=("-O2", "-std=c++11", "-Dunix", "-DNOJIT", "-DSFTP", "-pthread", "-s", "-ldl"),
        lib_markers=(".so",),
        strip=None,
        darwin=False,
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


def require(program: str) -> str:
    found = shutil.which(program)
    if not found:
        raise SystemExit(
            f"required build tool {program!r} not found on PATH; install it (see docs/BUILD.md)"
        )
    return found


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


def _zpaqfranz_compiler(target: Target) -> list[str]:
    # On Linux the Linux target builds natively (no zig needed).
    if not target.darwin and sys.platform.startswith("linux"):
        return ["c++"]
    return list(target.compiler)


def _download(url: str, dest: Path, digest: str) -> Path:
    if dest.is_file() and sha256(dest) == digest:
        log(f"cached: {dest}")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    log(f"downloading {url}")
    with urllib.request.urlopen(url) as response, tmp.open("wb") as handle:
        shutil.copyfileobj(response, handle)
    actual = sha256(tmp)
    if actual != digest:
        tmp.unlink(missing_ok=True)
        raise SystemExit(f"sha256 mismatch for {url}: {actual} != {digest}")
    tmp.replace(dest)
    return dest


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


def fetch_source(source: str | None) -> Path:
    if source:
        path = Path(source).expanduser().resolve()
        if not path.is_file():
            raise SystemExit(f"source not found: {path}")
        return path
    return _download(ZPAQFRANZ_URL, CACHE / "zpaqfranz.cpp", ZPAQFRANZ_SHA256)


def fetch_libcurl_source() -> Path:
    tarball = _download(LIBCURL_URL, CACHE / f"curl-{LIBCURL_VERSION}.tar.gz", LIBCURL_SHA256)
    extract_root = CACHE / f"curl-{LIBCURL_VERSION}"
    if not (extract_root / "CMakeLists.txt").is_file():
        log(f"extracting {tarball.name}")
        with tarfile.open(tarball) as archive:
            archive.extractall(CACHE)  # noqa: S202 - pinned, verified tarball
    return extract_root


# ---------------------------------------------------------------------------
# Compile zpaqfranz
# ---------------------------------------------------------------------------


def compile_zpaqfranz(target: Target, source: Path) -> Path:
    compiler = _zpaqfranz_compiler(target)
    require(compiler[0])
    bin_dir = DIST / target.name / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    exe = bin_dir / "zpaqfranz"
    run([*compiler, *target.flags, str(source), "-o", str(exe)])
    if not exe.is_file():
        raise SystemExit(f"compilation produced no binary: {exe}")
    if target.strip:
        run([*target.strip, str(exe)])
    log(f"built {exe} ({exe.stat().st_size // 1024} KiB)")
    return exe


# ---------------------------------------------------------------------------
# Dependency discovery (conda-forge libssh2 + its crypto/zlib)
# ---------------------------------------------------------------------------


def _mamba_json(target: Target, prefix: Path, env: dict[str, str]) -> dict:
    out = run(
        [
            "micromamba", "create", "-y", "--json", "-p", str(prefix),
            "--platform", target.platform, "-c", CHANNEL, "--download-only", BUILD_DEPS_SPEC,
        ],
        env=env,
        capture=True,
    )
    start = out.find("{")
    if start == -1:
        raise SystemExit(f"could not parse micromamba output:\n{out}")
    return json.loads(out[start:])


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


def resolve_build_deps(target: Target) -> tuple[Path, list[dict], dict[str, Path], Path]:
    """Return (pkgs_root, packages, library index, libssh2 package dir)."""
    require("micromamba")
    root = MAMBA_ROOT / target.platform
    env = {**os.environ, "MAMBA_ROOT_PREFIX": str(root)}
    log(f"resolving {BUILD_DEPS_SPEC} for {target.platform} via {CHANNEL}")
    transaction = _mamba_json(target, root / "prefix", env)
    link = transaction.get("actions", {}).get("LINK", [])
    if not link:
        raise SystemExit("micromamba returned no packages to link")

    packages: list[dict] = []
    index: dict[str, Path] = {}
    ssh2_dir: Path | None = None
    pkgs_root = root / "pkgs"
    for entry in link:
        packages.append(
            {"name": entry["name"], "version": entry["version"], "build": entry["build"]}
        )
        pkg_dir = _find_pkg_dir(pkgs_root, entry["fn"])
        if pkg_dir is None:
            log(f"warning: extracted package not found for {entry['fn']}")
            continue
        if entry["name"] == "libssh2":
            ssh2_dir = pkg_dir
        pkg_lib = pkg_dir / "lib"
        if pkg_lib.is_dir():
            for item in sorted(pkg_lib.iterdir()):
                if any(marker in item.name for marker in target.lib_markers):
                    index.setdefault(item.name, item)
    if ssh2_dir is None:
        raise SystemExit("libssh2 was not resolved")
    return pkgs_root, packages, index, ssh2_dir


# ---------------------------------------------------------------------------
# Build a minimal libcurl from source
# ---------------------------------------------------------------------------


def _libssh2_library(ssh2_dir: Path, target: Target) -> Path:
    pattern = "libssh2.*.dylib" if target.darwin else "libssh2.so.*"
    for candidate in sorted((ssh2_dir / "lib").glob(pattern)):
        if candidate.is_file() and not candidate.name.endswith(".a"):
            return candidate
    raise SystemExit(f"libssh2 library not found in {ssh2_dir / 'lib'}")


def _cmake_args(target: Target, source: Path, install: Path, ssh2_dir: Path) -> list[str]:
    rpath = "@loader_path" if target.darwin else "$ORIGIN"
    args = [
        "-S", str(source),
        "-DCMAKE_BUILD_TYPE=Release",
        "-DBUILD_SHARED_LIBS=ON",
        "-DBUILD_CURL_EXE=OFF",
        "-DBUILD_TESTING=OFF",
        "-DBUILD_EXAMPLES=OFF",
        "-DCURL_USE_LIBSSH2=ON",
        "-DCURL_USE_LIBSSH=OFF",
        "-DCURL_USE_LIBPSL=OFF",
        "-DCURL_ENABLE_SSL=OFF",
        "-DCURL_USE_OPENSSL=OFF",
        "-DCURL_USE_GSSAPI=OFF",
        "-DCURL_ZLIB=OFF",
        "-DCURL_BROTLI=OFF",
        "-DCURL_ZSTD=OFF",
        "-DUSE_NGHTTP2=OFF",
        "-DUSE_LIBIDN2=OFF",
        "-DCURL_DISABLE_LDAP=ON",
        "-DCURL_DISABLE_LDAPS=ON",
        f"-DCMAKE_INSTALL_PREFIX={install}",
        # Force `lib` even on lib64 distros (RHEL/Fedora/CentOS/Oracle).
        "-DCMAKE_INSTALL_LIBDIR=lib",
        f"-DCMAKE_INSTALL_RPATH={rpath}",
        "-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON",
        f"-DLIBSSH2_INCLUDE_DIR={ssh2_dir / 'include'}",
        f"-DLIBSSH2_LIBRARY={_libssh2_library(ssh2_dir, target)}",
    ]
    if target.darwin:
        args += ["-DCMAKE_OSX_ARCHITECTURES=arm64", "-DCMAKE_OSX_DEPLOYMENT_TARGET=11.0"]
    elif not sys.platform.startswith("linux"):
        # Cross-compiling Linux from another host (e.g. macOS) with zig.
        args += [
            "-DCMAKE_SYSTEM_NAME=Linux",
            "-DCMAKE_C_COMPILER=zig",
            "-DCMAKE_C_COMPILER_ARG1=cc",
            "-DCMAKE_C_COMPILER_TARGET=x86_64-linux-gnu",
        ]
    return args


def build_libcurl(target: Target, source: Path, ssh2_dir: Path, work: Path) -> Path:
    """Build a minimal libcurl and return the built shared library path."""
    require("cmake")
    build_dir = work / "cmake"
    install = work / "install"
    if build_dir.exists():
        shutil.rmtree(build_dir)
    if install.exists():
        shutil.rmtree(install)
    configure = ["cmake", *_cmake_args(target, source, install, ssh2_dir), "-B", str(build_dir)]
    run(configure)
    run(["cmake", "--build", str(build_dir), "--parallel"])
    run(["cmake", "--install", str(build_dir)])

    pattern = "libcurl.*.dylib" if target.darwin else "libcurl.so.*"
    for libdir in (install / "lib", install / "lib64"):
        for candidate in sorted(libdir.glob(pattern)):
            if candidate.is_file() and not candidate.name.endswith(".a"):
                log(f"built libcurl: {candidate.name}")
                return candidate
    raise SystemExit(f"libcurl not found under {install}")


def install_libcurl(built: Path, lib_dir: Path, target: Target) -> Path:
    """Copy the built libcurl under the names zpaqfranz's dlopen expects."""
    if target.darwin:
        names = ("libcurl.4.dylib", "libcurl.dylib")
    else:
        names = ("libcurl.so.4", "libcurl.so")
    primary = lib_dir / names[0]
    for name in names:
        shutil.copy2(built, lib_dir / name)
    return primary


# ---------------------------------------------------------------------------
# Dependency closure
# ---------------------------------------------------------------------------


def _deps_darwin(path: Path) -> list[str]:
    out = run(["otool", "-L", str(path)], capture=True)
    deps = []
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

    sections: list[tuple[int, int, int]] = []
    for index in range(e_shnum):
        offset = e_shoff + index * e_shentsize
        name_off, _t, _f, _a, s_offset, s_size = struct.unpack_from(endian + "IIQQQQ", data, offset)
        sections.append((name_off, s_offset, s_size))

    shstr_off, shstr_size = sections[e_shstrndx][1], sections[e_shstrndx][2]
    shstr = data[shstr_off : shstr_off + shstr_size]

    def section_name(offset: int) -> str:
        end = shstr.find(b"\x00", offset)
        return shstr[offset:end].decode("latin-1")

    dynstr: bytes | None = None
    dynamic: tuple[int, int] | None = None
    for name_off, s_offset, s_size in sections:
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
        if d_tag == 0:
            break
        if d_tag == 1:
            end = dynstr.find(b"\x00", d_val)
            needed.append(dynstr[d_val:end].decode("latin-1"))
    return needed


def _closure(seeds: list[str], index: dict[str, Path], deps_of) -> dict[str, Path]:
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


def vendor_runtime(target: Target, libcurl: Path, index: dict[str, Path]) -> Path:
    lib_dir = DIST / target.name / "lib"
    lib_dir.mkdir(parents=True, exist_ok=True)
    primary = install_libcurl(libcurl, lib_dir, target)

    combined = dict(index)
    combined[primary.name] = primary
    deps_of = _deps_darwin if target.darwin else _elf_needed
    closure = _closure([primary.name], combined, deps_of)
    for name, src in sorted(closure.items()):
        dest = lib_dir / name
        if dest.resolve() == primary.resolve():
            continue
        shutil.copy2(src, dest)

    verify_closure(lib_dir, target)
    log(f"vendored {len(list(lib_dir.iterdir()))} libraries into {lib_dir} ({_dir_size(lib_dir)})")
    return lib_dir


def verify_closure(lib_dir: Path, target: Target) -> None:
    """Fail if any vendored library needs a non-system library we did not bundle."""
    deps_of = _deps_darwin if target.darwin else _elf_needed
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
            "compiler": _zpaqfranz_compiler(target),
            "flags": list(target.flags),
            "binary_sha256": sha256(exe),
            "binary_size": exe.stat().st_size,
        },
        "libcurl": {
            "version": LIBCURL_VERSION,
            "source_url": LIBCURL_URL,
            "source_sha256": LIBCURL_SHA256,
        },
        "build_deps_spec": BUILD_DEPS_SPEC,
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
    zpaqfranz_src = fetch_source(source)
    exe = compile_zpaqfranz(target, zpaqfranz_src)
    if skip_vendor:
        lib_dir = DIST / target.name / "lib"
        lib_dir.mkdir(parents=True, exist_ok=True)
        packages: list[dict] = []
    else:
        _pkgs_root, packages, index, ssh2_dir = resolve_build_deps(target)
        curl_src = fetch_libcurl_source()
        work = BUILD / ".curl" / target.platform
        libcurl = build_libcurl(target, curl_src, ssh2_dir, work)
        lib_dir = vendor_runtime(target, libcurl, index)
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
