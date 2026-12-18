"""Platform/target detection and vendored-bundle discovery."""

from __future__ import annotations

import pytest

from zpaqr import platform as plat


def test_target_triple_for_running_platform() -> None:
    triple = plat.target_triple()
    if plat.sys.platform == "darwin":
        assert triple in {"aarch64-darwin", "x86_64-darwin"}
    elif plat.sys.platform.startswith("linux"):
        assert triple in {"x86_64-linux-gnu", "aarch64-linux-gnu"}
    else:  # pragma: no cover - unsupported host
        assert triple is None


def test_bundle_dir_missing_returns_none(tmp_path) -> None:
    assert plat.bundle_dir(tmp_path) is None
    assert plat.default_lib_dir(tmp_path) is None
    assert plat.default_binary(tmp_path) is None


def test_bundle_dir_found(tmp_path) -> None:
    triple = plat.target_triple()
    if triple is None:
        pytest.skip("no known target triple for this platform")
    lib = tmp_path / "dist" / triple / "lib"
    lib.mkdir(parents=True)
    bin_dir = tmp_path / "dist" / triple / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "zpaqfranz"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")

    assert plat.bundle_dir(tmp_path) == tmp_path / "dist" / triple
    assert plat.default_lib_dir(tmp_path) == lib
    assert plat.default_binary(tmp_path) == exe
