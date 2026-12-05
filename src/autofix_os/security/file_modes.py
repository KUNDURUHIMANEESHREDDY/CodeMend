"""Restrictive filesystem modes for local state.

The SQLite database, artifacts and configuration can hold source excerpts,
patch diffs or a provider API key. On POSIX they are created with the
operator's umask, which is commonly world-readable, so the mode is set
explicitly. Windows has no POSIX mode: access there is governed by the ACLs of
the user profile directory, which is documented rather than emulated.
"""

from __future__ import annotations

import contextlib
import sys
from pathlib import Path

#: Owner-only for directories that hold state.
PRIVATE_DIR_MODE = 0o700
#: Owner-only for files that hold state.
PRIVATE_FILE_MODE = 0o600


def secure_dir(path: Path, mode: int = PRIVATE_DIR_MODE) -> None:
    """Best-effort owner-only mode for *path* (no-op on Windows)."""
    if sys.platform == "win32":
        return
    with contextlib.suppress(OSError):
        path.chmod(mode)


def secure_file(path: Path, mode: int = PRIVATE_FILE_MODE) -> None:
    """Best-effort owner-only mode for *path* (no-op on Windows)."""
    if sys.platform == "win32":
        return
    with contextlib.suppress(OSError):
        path.chmod(mode)
