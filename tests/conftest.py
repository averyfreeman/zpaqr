"""Test setup.

If a built runtime exists (``dist/<target>/bin/zpaqfranz``), put it on ``PATH``
so the integration tests that shell out to zpaqfranz run instead of skipping.
"""

from __future__ import annotations

import os

from zpaqr.platform import default_binary

_built = default_binary()
if _built is not None and _built.is_file():
    os.environ["PATH"] = os.pathsep.join([str(_built.parent), os.environ.get("PATH", "")])
