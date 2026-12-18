# Building zpaqfranz and its vendored libcurl

`zpaqr` builds its own `zpaqfranz` from source (**Option C**) and bundles a
SFTP-capable `libcurl` with its dependency closure (**Option D**). This removes
the dependency on a system/Homebrew `zpaqfranz` and on whatever `libcurl` the
dynamic loader happens to find. See `docs/ZPAQFRANZ_OPTIONS.md` for the analysis
that led here.

## Targets

| Target | Platform | Compiler |
|---|---|---|
| `aarch64-darwin` | macOS arm64 | Apple `clang++` (native) |
| `x86_64-linux-gnu` | Linux x86-64, glibc | `zig c++ -target x86_64-linux-gnu` |

Each target produces:

```
dist/<target>/bin/zpaqfranz     built from pinned source, -DSFTP, stripped
dist/<target>/lib/              vendored libcurl + dependency closure
dist/<target>/manifest.json     versions, hashes, resolved packages
```

## Prerequisites

- Python 3.11+ (build driver only uses the standard library)
- `aarch64-darwin`: Xcode command line tools (`clang++`, `otool`, `strip`)
- `x86_64-linux-gnu`: [`zig`](https://ziglang.org) on `PATH`
- [`micromamba`](https://mamba.readthedocs.io) on `PATH` (vendors libcurl)

```sh
brew install zig micromamba
```

## Usage

```sh
make aarch64-darwin      # native macOS arm64
make x86_64-linux-gnu    # cross-compiled Linux
make all                 # both
make list                # show targets
make clean               # remove dist/
make distclean           # also remove caches
```

Or drive it directly:

```sh
python3 build/build.py aarch64-darwin
python3 build/build.py --source /path/to/zpaqfranz.cpp x86_64-linux-gnu
```

## How it works

1. **Source** — `zpaqfranz.cpp` is pinned to version `66.5` and verified against
   `sha256 f087e208…b24b17`. It is cached in `third_party/cache/` (gitignored).
2. **Compile** — `-O2 -std=c++11 -Dunix -DNOJIT -DSFTP -pthread`, then stripped.
   `-DNOJIT` is required on non-x86 and avoids the x86 JIT; `-DSFTP` compiles in
   the SFTP code path.
3. **Vendor libcurl** — `micromamba create --download-only` resolves
   `libcurl>=8.9` from `conda-forge` for the target subdir (`osx-arm64` /
   `linux-64`). conda-forge's libcurl is built with `libssh2`, so it has `sftp`.
   The dependency closure is computed (`otool -L` on macOS, a pure-Python ELF
   `DT_NEEDED` reader on Linux) and only that closure is copied into `lib/`.
   System libraries (glibc, libc++, …) are never vendored.
4. **Verify** — every vendored library's dependencies must resolve within the
   bundle or to a known system library, or the build fails.
5. **Manifest** — records the source hash, compile flags, resolved conda
   packages, binary hash, and library inventory.

## Runtime use

`zpaqfranz` loads `libcurl` at run time (`dlopen`), so SFTP works only when the
process can find the vendored libcurl. `zpaqr.zpaqfranz.Zpaqfranz` prepends the
bundle's `lib/` to `DYLD_LIBRARY_PATH` (macOS) or `LD_LIBRARY_PATH` (Linux)
automatically:

```python
from zpaqr.zpaqfranz import Zpaqfranz
from zpaqr.platform import default_binary, default_lib_dir

engine = Zpaqfranz(str(default_binary()), lib_dir=default_lib_dir())
assert engine.sftp_available()
```

`python -m zpaqr doctor` reports the detected binary, libcurl dir, and SFTP
availability. The CLI auto-detects `dist/<target>/`; override with `--lib-dir`.

## Notes and limitations

- **macOS bundle is ~46 MiB**, ~32 MiB of which is `libicudata` pulled in by
  `libpsl` (a libcurl dependency irrelevant to SFTP). A slimmer build would
  compile libcurl without `libpsl`/`nghttp2`; see *Follow-ups* below.
- **Linux glibc floor** is 2.0.0 (zig's default), so the binary runs on any
  modern glibc distribution.
- **Linux binary is cross-compiled, not executed here** — no Linux emulator is
  installed. Its dependency closure is verified, but a real run should be done
  on a Linux host or in CI.

## Follow-ups

- Build libcurl from source with a minimal feature set (`--with-libssh2
  --without-libpsl --without-nghttp2`) to cut the macOS bundle to a few MiB.
- Add a Linux CI job (or a `qemu-x86_64` smoke test) to execute the
  `x86_64-linux-gnu` binary.
- Sign/notarize the macOS binary for distribution.
