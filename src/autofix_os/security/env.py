"""Minimal allowlisted child environment for subprocess execution.

The parent environment is deliberately **not** inherited: a child that may run
repository-influenced tooling gets an allowlist instead of a denylist, so a new
credential-carrier variable cannot leak merely because nobody thought to add its
name (audit finding H4). ``AWS_PROFILE``, ``SSH_AUTH_SOCK``, ``GIT_SSH_COMMAND``,
``GPG_AGENT_INFO``, ``KUBECONFIG``, ``DOCKER_CONFIG`` and
``GOOGLE_APPLICATION_CREDENTIALS`` are all dropped, as is everything unknown.

``PYTHONPATH`` is intentionally absent: forwarding the operator's import path
would let the host's modules shadow (or be shadowed by) a repository under test.
``python -m ...`` already puts the working directory first on ``sys.path``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

#: Variables copied into a child. Each is a location or a rendering/runtime
#: preference, never a credential value:
#:
#: * ``PATH``/``PATHEXT``/``COMSPEC`` + ``SystemRoot``/``SYSTEMROOT``/``windir``:
#:   locate the executable and the Windows system DLLs it loads.
#: * ``TEMP``/``TMP``/``TMPDIR``: scratch space for tools that need it.
#: * ``HOME``/``USERPROFILE``/``HOMEDRIVE``/``HOMEPATH``/``APPDATA``/
#:   ``LOCALAPPDATA``/``PROGRAMDATA``: per-user config and cache directories
#:   (``git`` reads ``~/.gitconfig``; ``ruff`` caches under the local app data).
#: * ``LANG``/``LC_ALL``/``LC_CTYPE``/``TZ``/``TERM``/``NO_COLOR``/``CLICOLOR``:
#:   locale and non-interactive, colour-free output.
#: * ``PYTHONUNBUFFERED``/``PYTHONIOENCODING``/``PYTHONUTF8``: deterministic,
#:   UTF-8, unbuffered console output from Python-based scanners.
ENV_ALLOWLIST: tuple[str, ...] = (
    "PATH",
    "PATHEXT",
    "SystemRoot",
    "SYSTEMROOT",
    "windir",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "TMPDIR",
    "HOME",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "TERM",
    "NO_COLOR",
    "CLICOLOR",
    "PYTHONUNBUFFERED",
    "PYTHONIOENCODING",
    "PYTHONUTF8",
)

#: Forced values. ``NO_PROXY=*`` is the pre-existing best-effort network hint;
#: real network denial remains the container policy's job.
#: ``NoDefaultCurrentDirectoryInExePath`` stops Windows ``CreateProcess`` from
#: searching the working directory (often the scanned repository) for a bare
#: executable name, so a repository-local ``ruff.exe`` cannot be run.
ENV_FORCED: dict[str, str] = {
    "NO_PROXY": "*",
    "NO_COLOR": "1",
    "NODEFAULTCURRENTDIRECTORYINEXEPATH": "1",
}


def build_child_env(
    base: Mapping[str, str] | None = None,
    overrides: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Return the child environment for *base* (default: ``os.environ``).

    Only :data:`ENV_ALLOWLIST` entries are copied, then :data:`ENV_FORCED`, then
    caller-supplied *overrides* -- so an explicit caller value always wins and
    remains the only way to pass something allowlisted-adjacent.
    """
    source = os.environ if base is None else base
    env = {key: source[key] for key in ENV_ALLOWLIST if key in source}
    env.update(ENV_FORCED)
    if overrides:
        env.update(overrides)
    return env
