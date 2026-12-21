"""zpaqr — zpaq-based backup software for rsync.net and other SSH servers.

All core logic lives in Python modules that invoke external programs through
``subprocess`` argument lists (never a shell).  See ``PLAN.md`` §3.1.
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.1.2"
