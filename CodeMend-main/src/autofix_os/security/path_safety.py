"""Path safety helpers: canonicalization, traversal and symlink checks."""

from __future__ import annotations

import fnmatch
import os
import re
import tempfile
from collections.abc import Iterable
from pathlib import Path


class PathSafetyError(Exception):
    pass


#: POSIX system trees that must never be treated as the repository under analysis.
_POSIX_SYSTEM_DIRS = (
    "/etc",
    "/usr",
    "/bin",
    "/sbin",
    "/lib",
    "/lib64",
    "/boot",
    "/dev",
    "/sys",
    "/proc",
    "/root",
    "/var",
)
#: Environment variables naming OS/application trees on Windows.
_WINDOWS_SYSTEM_ENV = (
    "SystemRoot",
    "windir",
    "ProgramFiles",
    "ProgramFiles(x86)",
    "CommonProgramFiles",
    "ProgramData",
)


#: Windows prefixes that address a device or bypass the Win32 path parser.
#: ``Path.resolve`` keeps them as the first path component, so a denylist that
#: compares components never sees ``C:\\Windows`` behind ``\\\\?\\C:\\``.
_EXTENDED_PREFIX = "\\\\?\\"
_DEVICE_PREFIX = "\\\\.\\"

#: Every spelling of the extended-length prefix: the Windows form, the
#: forward-slash form the same OS parser accepts, and the two mixed forms.
_EXTENDED_PREFIXES = ("\\\\?\\", "\\\\?/", "//?\\", "//?/")


def _extended_length_target(raw: str) -> str | None:
    """The path an extended-length alias points at, or ``None``."""
    for prefix in _EXTENDED_PREFIXES:
        if raw.startswith(prefix):
            rest = raw[len(prefix) :]
            if rest[:4].upper() == "UNC\\":
                return "\\\\" + rest[4:]
            return rest
    return None


def _normalize_windows_prefix(raw: str) -> str:
    """Strip an extended-length prefix so the real path reaches the denylist."""
    if raw.startswith(_DEVICE_PREFIX):
        raise PathSafetyError(f"device paths are not allowed: {raw}")
    target = _extended_length_target(raw)
    if target is not None:
        return target
    return raw


def canonicalize(path: str | Path) -> Path:
    p = Path(_normalize_windows_prefix(os.fspath(path))).expanduser()
    try:
        resolved = p.resolve(strict=False)
    except Exception as exc:
        raise PathSafetyError(f"cannot resolve path: {path}") from exc
    return resolved


def is_within(path: Path, roots: Iterable[Path]) -> bool:
    for root in roots:
        try:
            path.relative_to(root.resolve())
            return True
        except ValueError:
            continue
    return False


def _components(path: Path) -> tuple[str, ...]:
    """Case-folded components, so the comparison is component-wise, never substring."""
    return tuple(part.casefold() for part in path.parts)


def _exact_protected_roots() -> list[Path]:
    """Roots refused *exactly*; a directory nested under them is still allowed.

    The user home belongs here rather than in the containment list below, so a
    normal checkout such as ``C:\\Users\\<user>\\Downloads\\x`` stays usable.
    """
    roots = [Path("/"), Path.home()]
    if os.name == "nt":
        for letter in "abcdefghijklmnopqrstuvwxyz":
            drive = Path(f"{letter}:\\")
            if drive.exists():
                roots.append(drive)
    return roots


def _state_directories() -> list[Path]:
    """The tool's own state directories, which are never a repository."""
    try:
        # Imported lazily to avoid a config<->security import cycle; the
        # guardrail must degrade to the OS denylist, not fail the caller.
        from autofix_os.config.paths import get_default_paths

        paths = get_default_paths()
    except Exception:  # noqa: BLE001 - guardrail is best-effort
        return []
    return [paths.config_dir, paths.data_dir]


def _protected_trees() -> list[Path]:
    """System/OS/application trees whose contents are refused as a repository."""
    trees = [Path(d) for d in _POSIX_SYSTEM_DIRS]
    for name in _WINDOWS_SYSTEM_ENV:
        value = os.environ.get(name)
        if value:
            trees.append(Path(value))
    return trees


def _is_scratch_space(resolved: Path) -> bool:
    """True when *resolved* is inside the operating system's temporary directory.

    The temporary directory is scratch space by definition, and on macOS it
    lives under /var (which is a symlink to /private/var), so the system-tree
    denylist would otherwise refuse every repository created there -- a
    temporary checkout, a test fixture, a scratch clone.
    """
    try:
        temp_root = Path(tempfile.gettempdir()).resolve()
    except OSError:
        return False
    return is_within(resolved, [temp_root])


def _is_protected(resolved: Path) -> bool:
    comps = _components(resolved)
    for root in _exact_protected_roots():
        try:
            if comps == _components(root.resolve()):
                return True
        except OSError:
            continue
    for state_dir in _state_directories():
        try:
            state_comps = _components(state_dir.resolve())
        except OSError:
            continue
        if state_comps and comps[: len(state_comps)] == state_comps:
            return True
    if _is_scratch_space(resolved):
        return False
    for tree in _protected_trees():
        try:
            tree_comps = _components(tree.resolve())
        except OSError:
            continue
        if tree_comps and comps[: len(tree_comps)] == tree_comps:
            return True
    return False


def _resolve_extended_target(target: str) -> Path | None:
    """Resolve the real path an extended-length alias points at.

    UNC targets are skipped on purpose: resolving one asks the network for a
    share, and an alias is refused either way.
    """
    if target.startswith("\\\\"):
        return None
    try:
        return canonicalize(target)
    except PathSafetyError:
        return None


def validate_repo_path(path: str | Path, allowed_roots: list[Path]) -> Path:
    raw = os.fspath(path)
    aliased = _extended_length_target(raw)
    if aliased is not None:
        # An extended-length alias is refused outright. The OS parser
        # addresses it differently from the same text without the prefix, so
        # a guard that only strips the prefix trusts a spelling it cannot
        # vouch for: the alias is a way to name one directory twice.
        target = _resolve_extended_target(aliased)
        if target is not None and _is_protected(target):
            raise PathSafetyError(
                "refusing protected system/OS/application directory as repository"
            )
        raise PathSafetyError(
            "extended-length path prefixes are not allowed: "
            f"refusing an aliased path spelling ({raw})"
        )
    resolved = canonicalize(raw)
    # The protected check comes first: whether a system tree exists on this
    # host is not a property of the path. /proc and /sys exist on Linux and
    # not on macOS, and the same refusal must be reported for both.
    if _is_protected(resolved):
        raise PathSafetyError("refusing protected system/OS/application directory as repository")
    if not resolved.exists() or not resolved.is_dir():
        raise PathSafetyError("path does not exist or is not a directory")
    if allowed_roots and not is_within(resolved, allowed_roots):
        raise PathSafetyError("path is outside allowed repository roots")
    # symlink escape check: ensure resolved stays under a root after resolving
    return resolved


#: Repository-relative globs a repair patch always protects, whatever the
#: operator config says. Configuration can only *add* to this set, never remove
#: from it. Kept as globs (not regexes) so the diff policy, the verification
#: engine and the patch tools can share one definition.
#:
#: The set covers two things: the files the judging run reads -- the test tree
#: and the configuration that decides how pytest executes -- and the files a
#: patch must not be able to rewrite about itself (``SECURITY.md``, the policy
#: files). A patch that edits one of them would make the verdict a claim
#: about the patch under review.
ALWAYS_PROTECTED_PATTERNS: tuple[str, ...] = (
    "tests/**",
    "test/**",
    "conftest.py",
    "test_*.py",
    "*_test.py",
    ".github/workflows/**",
    # Runner configuration: it decides how the verifier executes the suite.
    "pyproject.toml",
    "pytest.ini",
    "tox.ini",
    "setup.cfg",
    # Interpreter entry points that shadow pytest or the interpreter itself.
    "pytest.py",
    "pytest/**",
    "sitecustomize.py",
    "usercustomize.py",
    # Policy files a patch must not be able to rewrite.
    "SECURITY.md",
    ".pre-commit-config.yaml",
    ".pre-commit-config.yml",
    "ruff.toml",
    "mypy.ini",
    ".autofix.toml",
)

#: Historic name of :data:`ALWAYS_PROTECTED_PATTERNS`, kept because other
#: modules import it.
CORE_PROTECTED_PATTERNS = ALWAYS_PROTECTED_PATTERNS

_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")


def normalize_protected_pattern(pattern: str) -> str:
    """Normalize one configured protected-path glob, or fail closed.

    The result is POSIX-ish and repository-relative: backslashes become ``/``,
    empty and ``.`` segments are dropped, and anything that could address a
    location outside the repository (an absolute path, a drive letter, a
    ``..`` segment, a NUL/control byte) is rejected instead of being silently
    ignored. A rejected entry must stop configuration loading: an operator who
    wrote ``/etc/**`` or ``../../**`` should be told the entry is invalid, not
    silently left unprotected.
    """
    if not isinstance(pattern, str):
        raise PathSafetyError(f"protected path must be a string, got {type(pattern).__name__}")
    raw = pattern.strip().replace("\\", "/")
    if not raw:
        raise PathSafetyError("protected path entries may not be empty")
    if any(ord(char) < 0x20 for char in raw):
        raise PathSafetyError(f"protected path contains a control character: {pattern!r}")
    if raw.startswith("/"):
        raise PathSafetyError(f"protected path must be repository-relative: {pattern!r}")
    if _DRIVE_PREFIX.match(raw):
        raise PathSafetyError(f"protected path must not name a drive: {pattern!r}")
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise PathSafetyError(f"protected path must not traverse upward: {pattern!r}")
    if not parts:
        raise PathSafetyError(f"protected path is empty after normalization: {pattern!r}")
    return "/".join(parts)


def normalize_protected_patterns(patterns: Iterable[str]) -> list[str]:
    """Normalize a protected-path list, deduplicating while preserving order."""
    normalized: list[str] = []
    for pattern in patterns:
        entry = normalize_protected_pattern(pattern)
        if entry not in normalized:
            normalized.append(entry)
    return normalized


def _match_path(repo_relative: str) -> str:
    raw = repo_relative.replace("\\", "/")
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    return "/".join(parts).casefold()


def _glob_variants(pattern: str) -> Iterable[str]:
    """A glob and, unless already anchored, its "anywhere in the tree" form.

    ``tests/**`` protects a top-level ``tests/`` directory; ``**/tests/**``
    protects ``pkg/tests/`` too. The built-in regexes this replaces used
    ``(^|/)``, i.e. they matched at any depth, so the expansion keeps the old
    coverage instead of narrowing it.
    """
    yield pattern
    if not pattern.startswith("**/"):
        yield "**/" + pattern


def path_is_protected(repo_relative: str, extra: Iterable[str] = ()) -> bool:
    """True when *repo_relative* matches the core set or an operator entry.

    Matching is component/glob based and case-folded, so it does not depend on
    the host filesystem's case sensitivity. Malformed ``extra`` entries raise
    :class:`PathSafetyError` rather than being skipped (fail closed).
    """
    candidate = _match_path(repo_relative)
    for pattern in (*ALWAYS_PROTECTED_PATTERNS, *normalize_protected_patterns(extra)):
        for variant in _glob_variants(pattern.casefold()):
            if fnmatch.fnmatchcase(candidate, variant):
                return True
    return False


def safe_relative_path(base: Path, candidate: str) -> Path:
    """Resolve a relative candidate against base and ensure it stays inside base."""
    # reject absolute and traversal
    p = Path(candidate)
    if p.is_absolute():
        raise PathSafetyError("absolute paths are not allowed")
    if any(part in ("..",) for part in p.parts):
        raise PathSafetyError("path traversal is not allowed")
    full = (base / p).resolve()
    try:
        full.relative_to(base.resolve())
    except ValueError as exc:
        raise PathSafetyError("path escapes repository root") from exc
    return full


#: Git's C-style escapes, used for a path it cannot print raw.
_C_ESCAPES = {
    "a": "\a",
    "b": "\b",
    "t": "\t",
    "n": "\n",
    "v": "\v",
    "f": "\f",
    "r": "\r",
    '"': '"',
    "\\": "\\",
}


def _decode_c_quoted(value: str) -> str:
    """Decode one git C-quoted path."""
    out: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char != "\\" or index + 1 >= len(value):
            out.append(char)
            index += 1
            continue
        escape = value[index + 1]
        if escape in _C_ESCAPES:
            out.append(_C_ESCAPES[escape])
            index += 2
            continue
        if escape in "01234567":
            digits = ""
            cursor = index + 1
            while cursor < len(value) and len(digits) < 3 and value[cursor] in "01234567":
                digits += value[cursor]
                cursor += 1
            out.append(chr(int(digits, 8)))
            index = cursor
            continue
        out.append(escape)
        index += 2
    return "".join(out)


def parse_diff_path(value: str) -> str | None:
    """Parse one unified-diff header path into a repository-relative path.

    Git writes a path in several shapes, and a guard that understands only one
    of them simply does not see the file:

    * ``b/path`` -- the usual form;
    * ``"b/with space/path"`` -- C-quoted, because the path holds a character
      git refuses to print raw;
    * ``b/path<TAB>2024-01-01 00:00:00 +0000`` -- with a timestamp suffix;
    * ``/dev/null`` -- the absent side of an addition or a deletion.

    All of them are parsed here, so the diff policy and the binary policy
    agree on which file a header names. ``None`` means "no path here".
    """
    raw = value.strip()
    if not raw:
        return None
    # A timestamp suffix is separated by a TAB. A quoted path keeps its own
    # TABs escaped, so the split is safe before the quotes are decoded.
    head = raw.split("\t", 1)[0].strip()
    if head.startswith('"'):
        closing = head.rfind('"')
        path = _decode_c_quoted(head[1:closing] if closing > 0 else head[1:])
    else:
        path = head
    if not path or path == "/dev/null":
        return None
    if path.startswith(("a/", "b/")):
        path = path[2:]
    if not path or path == "/dev/null":
        return None
    return path


def split_diff_git_paths(line: str) -> tuple[str | None, str | None]:
    """The two paths a ``diff --git a/x b/x`` header names.

    ``(None, None)`` when the line is not a git header. The C-quoted form
    (``diff --git "a/x y" "b/x y"``) is understood as well.
    """
    rest = line[len("diff --git ") :].strip()
    if not rest:
        return None, None
    if rest.startswith('"'):
        closing = rest.find('"', 1)
        if closing < 0:
            return None, None
        left = _decode_c_quoted(rest[1:closing])
        tail = rest[closing + 1 :].strip()
        if not tail.startswith('"'):
            return left, None
        closing = tail.find('"', 1)
        if closing < 0:
            return left, None
        return left, _decode_c_quoted(tail[1:closing])
    left, separator, right = rest.rpartition(" b/")
    if not separator:
        return None, None
    return left, "b/" + right
