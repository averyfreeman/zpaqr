"""Retention spec validation and output parsing."""

from __future__ import annotations

import pytest

from zpaqr.errors import ConfigError
from zpaqr.retention import _parse_kept, validate_spec


def test_validate_spec_ok() -> None:
    assert validate_spec("7d4w12my") == "7d4w12my"
    assert validate_spec("7d 4w 12m") == "7d4w12m"


def test_validate_spec_rejects_junk() -> None:
    with pytest.raises(ConfigError):
        validate_spec("keep everything")
    with pytest.raises(ConfigError):
        validate_spec("")


def test_parse_kept_test_line() -> None:
    text = "-test: 1 versions of 1 would be kept (7d 1, 4w 1, 12m 1, y 1, reserve (-n 10) 0)"
    assert _parse_kept(text) == 1


def test_parse_kept_taken_line() -> None:
    assert _parse_kept("Versions taken 3 of 9: 3 files written") == 3
    assert _parse_kept("nothing to see") is None
