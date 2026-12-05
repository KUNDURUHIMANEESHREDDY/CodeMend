"""The resolved wheelhouse stops being world-writable once resolution ends.

The resolution container runs as an unprivileged user, so the wheelhouse is
created world-writable. After the host has hashed the wheels into the lock,
nothing needs to write there again, and a local user must not be able to swap a
wheel before the judging install.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from autofix_os.sandbox.prefetch import _seal_wheelhouse


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_the_sealed_wheelhouse_is_not_writable_by_others(tmp_path: Path) -> None:
    wheelhouse = tmp_path / "wheelhouse"
    wheelhouse.mkdir()
    wheelhouse.chmod(0o777)
    wheel = wheelhouse / "demo-1.0-py3-none-any.whl"
    wheel.write_bytes(b"wheel")
    wheel.chmod(0o666)

    _seal_wheelhouse(wheelhouse, [wheel])

    assert stat.S_IMODE(wheelhouse.stat().st_mode) == 0o755
    assert stat.S_IMODE(wheel.stat().st_mode) == 0o444
