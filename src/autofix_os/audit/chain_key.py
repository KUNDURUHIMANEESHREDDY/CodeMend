"""The audit chain's key: it lives outside the database, on purpose.

A hash chain over rows that live in the same database proves very little
against the adversary that matters: whoever can write the SQLite file can
recompute every hash and the anchor with it. The chain key is therefore kept
*outside* the database -- ``<config dir>/audit-chain.key``, or the
``AUTOFIX_AUDIT_KEY`` environment variable for managed deployments -- and the
rows are signed with HMAC-SHA256 instead of a bare SHA-256.

The file holds one hex key per line. The **first** line is the active key:
new events are signed with it. Verification accepts **any** key in the file,
so a rotation is "prepend the new key, keep the old one" and the events
written before the rotation still verify.

The honest limit: this makes the chain tamper-evident against a database
writer who does **not** hold the key. A writer on the same OS account who can
read the key file can still forge the chain. The key is a secret, not a
signature, and no report ever contains it.
"""

from __future__ import annotations

import os
from pathlib import Path

from autofix_os.config.paths import get_default_paths

#: Environment override for managed deployments. One hex key per line; the
#: first line is the active key.
KEY_ENV_VAR = "AUTOFIX_AUDIT_KEY"

#: Name of the key file inside the configuration directory.
KEY_FILE_NAME = "audit-chain.key"

#: Bytes of entropy in a chain key.
KEY_BYTES = 32


class ChainKeyUnavailable(RuntimeError):
    """The chain key is configured but cannot be used."""


def chain_key_path() -> Path:
    """Where the chain key lives: ``<config dir>/audit-chain.key``."""
    return get_default_paths().config_dir / KEY_FILE_NAME


def _parse_keys(text: str) -> list[bytes]:
    """The hex keys in *text*, active first, ignoring unusable lines."""
    keys: list[bytes] = []
    for line in text.splitlines():
        value = line.strip()
        if not value:
            continue
        try:
            key = bytes.fromhex(value)
        except ValueError:
            continue
        if key:
            keys.append(key)
    return keys


def load_keys() -> list[bytes]:
    """Every key the chain accepts, active first. Empty when there is none.

    Verification never *creates* a key: a missing key has to stay visible,
    not be papered over by writing one on the spot.
    """
    override = os.environ.get(KEY_ENV_VAR)
    if override is not None:
        return _parse_keys(override)
    try:
        text = chain_key_path().read_text(encoding="utf-8")
    except OSError:
        return []
    return _parse_keys(text)


def active_key() -> bytes:
    """The key new events are signed with, generated on first use.

    The key file is created with owner-only permissions. On POSIX that is
    ``0600``; on Windows the mode bits are ignored by the filesystem, so the
    file inherits the configuration directory's ACL -- the key is only as
    protected as that directory, which is per-user by default.
    """
    override = os.environ.get(KEY_ENV_VAR)
    if override is not None:
        keys = _parse_keys(override)
        if not keys:
            raise ChainKeyUnavailable(f"{KEY_ENV_VAR} is set but does not contain a hex key")
        return keys[0]

    path = chain_key_path()
    keys = load_keys()
    if keys:
        return keys[0]

    key = os.urandom(KEY_BYTES)
    _write_key_file(path, key)
    return key


def _write_key_file(path: Path, key: bytes) -> None:
    """Write *key* to *path* with owner-only permissions (best effort).

    The write goes through a temporary file so an interrupted write cannot
    leave a truncated key behind: half a key would invalidate the whole chain
    without saying why.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp")
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(handle, key.hex().encode("ascii") + b"\n")
    finally:
        os.close(handle)
    os.replace(temporary, path)
