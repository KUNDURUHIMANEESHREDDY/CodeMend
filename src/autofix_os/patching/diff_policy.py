"""Diff policy enforcement: limits on file count, lines changed, and disallowed file paths."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path

from autofix_os.security.path_safety import PathSafetyError, safe_relative_path


class DiffPolicyViolationError(Exception):
    """Raised when a proposed patch violates diff or path safety policy."""


@dataclass
class DiffPolicy:
    max_changed_files: int = 20
    max_diff_lines: int = 500
    disallowed_patterns: list[str] = field(
        default_factory=lambda: [
            ".env*",
            "*.pem",
            "*.key",
            "secrets/*",
            ".git/*",
            ".github/workflows/*",
        ]
    )

    def extract_affected_files(self, diff_text: str) -> list[str]:
        """Extract relative target file paths from unified diff headers."""
        affected = set()
        for line in diff_text.splitlines():
            # Check +++ b/path or --- a/path
            if line.startswith("+++ b/"):
                p = line[6:].strip()
                if p and p != "/dev/null":
                    affected.add(p)
            elif line.startswith("--- a/"):
                p = line[6:].strip()
                if p and p != "/dev/null":
                    affected.add(p)
        return sorted(affected)

    def validate_patch(self, diff_text: str, worktree: Path | None = None) -> tuple[bool, str]:
        if not diff_text or not diff_text.strip():
            return True, "Empty patch"

        files = self.extract_affected_files(diff_text)
        if len(files) > self.max_changed_files:
            raise DiffPolicyViolationError(
                f"Patch affects {len(files)} files, which exceeds maximum of {self.max_changed_files}"
            )

        # Count total added and removed lines
        total_changed_lines = sum(
            1
            for line in diff_text.splitlines()
            if (line.startswith("+") or line.startswith("-"))
            and not line.startswith("+++")
            and not line.startswith("---")
        )
        if total_changed_lines > self.max_diff_lines:
            raise DiffPolicyViolationError(
                f"Patch has {total_changed_lines} changed lines, which exceeds maximum of {self.max_diff_lines}"
            )

        for f in files:
            norm_f = f.replace("\\", "/")
            basename = norm_f.split("/")[-1]
            for pat in self.disallowed_patterns:
                if fnmatch.fnmatch(norm_f, pat) or fnmatch.fnmatch(basename, pat):
                    raise DiffPolicyViolationError(
                        f"Patch touches disallowed file path '{f}' (matches rule '{pat}')"
                    )

            if worktree is not None:
                # Enforce path traversal safety
                try:
                    safe_relative_path(worktree, f)
                except PathSafetyError as err:
                    raise DiffPolicyViolationError(
                        f"Patch attempts dangerous path traversal: {err}"
                    ) from err

        return True, "Diff policy checks passed"
