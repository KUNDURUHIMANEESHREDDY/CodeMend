"""Seeded security defects for the bandit seed set.

The credential below is an obviously-fake placeholder. Bandit's B105 title
embeds the literal, so AutoFix OS redacts it before anything is stored.
"""

from __future__ import annotations

import hashlib
import pickle
import subprocess
from typing import Any

import yaml

# Intentional B105 seed: a hardcoded credential. The value is fake.
PASSWORD = "hunter2-fake-hardcoded-9f3a"


def weak_digest(payload: str) -> str:
    """Intentional B324 seed: MD5 is not collision resistant."""
    return hashlib.md5(payload.encode("utf-8")).hexdigest()


def run_shell(command: str) -> subprocess.CompletedProcess[Any]:
    """Intentional B602 seed: shell=True with an interpolated command string."""
    return subprocess.run(command, shell=True, check=False)


def load_pickle(blob: bytes) -> Any:
    """Intentional B301 seed: unpickling untrusted bytes."""
    return pickle.loads(blob)


def load_yaml(document: str) -> Any:
    """Intentional B506 seed: yaml.load without SafeLoader."""
    return yaml.load(document)
