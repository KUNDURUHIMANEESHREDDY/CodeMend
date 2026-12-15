"""Byte-exact blob restoration from a Git repo.

Restores patch-relevant files from recorded blobs using
``git cat-file -p`` plumbing, which bypasses smudge and yields the exact
bytes recorded for each path. Text-file line endings are normalized
(CRLF/CR → LF) so restored working-tree bytes match the LF patch context
that ``git apply`` expects; binary files (containing NUL) pass through
unchanged. Safe for symlinks and gitlinks.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from autofix_os.domain.errors import VerificationFailureError
from autofix_os.github.runner import CommandRunner

#: Timeout for one ``git cat-file`` call, in seconds.
_CAT_FILE_TIMEOUT = 60.0


class BlobRestorer:
    """Restore recorded blob bytes for the given paths from a Git repo.

    Uses ``git cat-file -p HEAD:<rel>`` (plumbing) per path, bypassing
    smudge so binary files, symlinks, and gitlinks come back byte-exact.

    Args:
        runner: The command seam. Tests replace it; production uses
            :class:`~autofix_os.github.runner.SubprocessRunner`.
    """

    def __init__(self, runner: CommandRunner) -> None:
        self._runner = runner

    def restore(self, repo_dir: Path, paths: Iterable[str]) -> dict[str, bytes]:
        """Return ``{rel_path: raw_blob_bytes}`` for each path.

        Only the requested paths are restored — not every tracked file.
        Raises :class:`VerificationFailureError` if any path's blob cannot
        be read.
        """
        result: dict[str, bytes] = {}
        for rel in paths:
            result[rel] = self._restore_one(repo_dir, rel)
        return result

    def _restore_one(self, repo_dir: Path, rel: str) -> bytes:
        result = self._runner.run_bytes(
            ["git", "cat-file", "-p", "HEAD:" + rel],
            cwd=repo_dir,
            timeout=_CAT_FILE_TIMEOUT,
        )
        if not result.ok:
            detail = result.stderr_bytes.decode("utf-8", errors="replace").strip()
            raise VerificationFailureError(
                f"could not restore {rel} from the recorded blob: {detail}"
            )
        data = result.stdout_bytes
        # On Windows write_text() stores CRLF in blobs; git apply expects LF
        # context lines. Normalize CRLF/CR → LF for text files; binary files
        # (containing NUL) pass through byte-exact.
        if b"\x00" not in data:
            data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        return data
