"""Binary-change policy for candidate repair patches (spec 6.4 / 11.2).

A binary change is opaque: the verifier can apply it but cannot review it, and
"verification passed" would then be a claim about bytes nobody read. The policy
is therefore fail-closed:

* detection looks at the candidate patch *content* (a git binary marker or a
  NUL byte), not only at the file name;
* the changed files' bytes are read too, because git renders a file without a
  NUL byte as text -- a diff-text check alone would see nothing wrong with
  ``b"\\x80\\x81\\x82"`` behind a ``.py`` name;
* a known binary extension is an additional signal so a file git happens to
  render as text is still treated as binary;
* ``policy.allow_binary_changes`` false rejects every binary change;
* ``policy.allow_binary_changes`` true only accepts extensions listed in
  ``policy.allowed_binary_extensions`` -- an empty list accepts none.

This module is deliberately outside the verification engine: the engine calls
one function, and the policy is unit-testable without a database or worktree.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from autofix_os.security.path_safety import parse_diff_path

#: Bytes read when deciding whether a file is binary.
_SAMPLE_SIZE = 8192

#: A file whose printable share is below this is treated as binary.
_TEXT_BYTE_RATIO = 0.7

#: Extensions that are binary by construction.
BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".tif", ".tiff",
        ".psd", ".pdf", ".zip", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar",
        ".tar", ".jar", ".whl", ".egg", ".exe", ".dll", ".so", ".dylib", ".pyd",
        ".class", ".o", ".a", ".lib", ".obj", ".bin", ".pyc", ".pyo", ".woff",
        ".woff2", ".ttf", ".otf", ".eot", ".mp3", ".mp4", ".avi", ".mov", ".webm",
        ".ogg", ".wav", ".sqlite", ".db", ".parquet", ".npy", ".npz", ".pkl",
    }
)

_BINARY_FILES_RE = re.compile(r"^Binary files (?P<left>.+) and (?P<right>.+) differ\s*$")


def extension_of(repo_relative: str) -> str:
    """Lower-case extension of the last path component, or ``""``."""
    name = repo_relative.replace("\\", "/").rsplit("/", 1)[-1]
    dot = name.rfind(".")
    return name[dot:].lower() if dot > 0 else ""


def _clean_diff_path(value: str) -> str | None:
    """The repository-relative path a diff header names, if any.

    The shared parser is used here, so the binary policy and the diff policy
    can never disagree about which file a header refers to.
    """
    return parse_diff_path(value)


def _header_path(line: str) -> str | None:
    """``diff --git a/x b/x`` -> ``x`` (the post-image side)."""
    rest = line[len("diff --git ") :].strip()
    left, separator, right = rest.rpartition(" b/")
    if not separator:
        return None
    path = _clean_diff_path("b/" + right)
    if path is None:
        return _clean_diff_path(left)
    return path


def _binary_line_path(line: str) -> str | None:
    match = _BINARY_FILES_RE.match(line)
    if match is None:
        return None
    right = _clean_diff_path(match.group("right"))
    if right is not None:
        return right
    return _clean_diff_path(match.group("left"))


def binary_marker_paths(diff_text: str) -> list[str]:
    """Paths git itself reports as binary changes in *diff_text*."""
    paths: list[str] = []
    header: str | None = None
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            header = _header_path(line)
        elif line.startswith("Binary files "):
            path = _binary_line_path(line)
            if path is not None and path not in paths:
                paths.append(path)
        elif line.startswith("GIT binary patch") and header and header not in paths:
            paths.append(header)
    return paths


def looks_binary(data: bytes) -> bool:
    """True when *data* is binary content rather than text.

    Three signals, in order of confidence:

    * a NUL byte -- the classic marker, and the one git itself uses;
    * bytes that are not valid UTF-8 -- a file git rendered as text is
      almost always UTF-8, so this is a strong signal (a multi-byte
      character cut in half at the very end of a *sample* is not: that is a
      truncated text file);
    * a low share of printable bytes -- a file that is mostly control
      characters is not something a reviewer can read either.
    """
    if not data:
        return False
    if b"\x00" in data:
        return True
    sample = data[:_SAMPLE_SIZE]
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError as exc:
        # The sample cut a multi-byte character in half at its end: a text
        # file that was truncated, not a binary one.
        truncated_tail = len(data) > len(sample) and exc.start >= len(sample) - 4
        return not truncated_tail
    printable = sum(1 for byte in sample if 32 <= byte < 127 or byte in (9, 10, 13))
    return printable / len(sample) < _TEXT_BYTE_RATIO


def binary_content_violation(
    worktree: Path,
    changed_paths: Iterable[str],
    *,
    allow_binary_changes: bool,
    allowed_extensions: Iterable[str],
) -> str | None:
    """Reject a patch whose *bytes* are binary, however the file is named.

    Git renders a file as text unless it contains a NUL byte, so a file of
    ``b"\\x80\\x81\\x82"`` produces an ordinary text diff and a check that
    only reads the diff sees nothing wrong with it. The bytes are read from
    the worktree instead: an opaque change cannot be reviewed, so it must
    not be accepted as one.

    ``None`` means "no binary content, or every binary change is allowed".
    """
    allowed = {str(extension).strip().lower() for extension in allowed_extensions}
    try:
        root = worktree.resolve()
    except OSError:
        return None
    for path in sorted({str(item).replace("\\", "/") for item in changed_paths}):
        extension = extension_of(path)
        if extension in BINARY_EXTENSIONS:
            # A known binary extension is already reported by the diff-text
            # check; this one only adds the content-based reason.
            continue
        try:
            target = (root / path).resolve()
            target.relative_to(root)
        except (OSError, ValueError):
            # A path that escapes the worktree is not this check's business.
            continue
        try:
            data = target.read_bytes()
        except OSError:
            # A deleted file has no content left to look at.
            continue
        if not looks_binary(data):
            continue
        if not allow_binary_changes:
            return (
                f"Patch adds or modifies binary file '{path}' (its bytes are not text, "
                "although the name is); policy.allow_binary_changes is false, so "
                "opaque binaries are rejected."
            )
        if extension not in allowed:
            return (
                f"Patch adds or modifies binary file '{path}' (its bytes are not text); "
                f"extension '{extension or '(none)'}' is not in "
                f"policy.allowed_binary_extensions {sorted(allowed)}, so the change is "
                "rejected."
            )
    return None


def binary_change_violation(
    diff_text: str,
    changed_paths: Iterable[str],
    *,
    allow_binary_changes: bool,
    allowed_extensions: Iterable[str],
) -> str | None:
    """Return a rejection message for the first disallowed binary change.

    ``None`` means "no binary change, or every binary change is allowed".
    """
    paths = [str(path).replace("\\", "/") for path in changed_paths]
    reasons: dict[str, str] = {}

    for path in binary_marker_paths(diff_text):
        reasons.setdefault(path, "git reports a binary diff, so there is no reviewable text")
    for path in paths:
        extension = extension_of(path)
        if extension in BINARY_EXTENSIONS:
            reasons.setdefault(path, f"known binary extension '{extension}'")

    if "\x00" in diff_text:
        # A NUL byte anywhere in the candidate content is binary by definition.
        # Attribute it to the first path we know about so the message names one.
        fallback = paths[0] if paths else "<patch content>"
        reasons.setdefault(fallback, "the candidate patch content contains a NUL byte")

    if not reasons:
        return None

    allowed = {str(extension).strip().lower() for extension in allowed_extensions}
    for path in sorted(reasons):
        reason = reasons[path]
        extension = extension_of(path)
        if not allow_binary_changes:
            return (
                f"Patch adds or modifies binary file '{path}' ({reason}); "
                "policy.allow_binary_changes is false, so opaque binaries are rejected."
            )
        if extension not in allowed:
            return (
                f"Patch adds or modifies binary file '{path}' ({reason}); extension "
                f"'{extension or '(none)'}' is not in policy.allowed_binary_extensions "
                f"{sorted(allowed)}, so the change is rejected."
            )
    return None
