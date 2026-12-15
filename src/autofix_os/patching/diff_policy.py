"""Diff policy enforcement: limits on file count, lines changed, and disallowed file paths."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from pathlib import Path

from autofix_os.security.binary_policy import (
    binary_content_violation,
    binary_marker_paths,
)
from autofix_os.security.path_safety import (
    PathSafetyError,
    parse_diff_path,
    path_is_protected,
    safe_relative_path,
    split_diff_git_paths,
)


class DiffPolicyViolationError(Exception):
    """Raised when a proposed patch violates diff or path safety policy."""


@dataclass
class DiffDecision:
    allowed: bool
    rejection_reason: str | None = None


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
    #: Extra repository globs this policy protects. The always-protected core
    #: (the test tree, the runner configuration, the policy files) is enforced
    #: by the policy itself and no configuration can switch it off, so this
    #: list only ever *adds* to it.
    protected_patterns: list[str] = field(default_factory=list)

    #: Binary changes are rejected unless the operator allows them *and* the
    #: extension is listed. Both default to "reject", so a caller that knows
    #: nothing about binaries still fails closed.
    allow_binary_changes: bool = False
    allowed_binary_extensions: list[str] = field(default_factory=list)

    @classmethod
    def from_config(cls, config: object) -> DiffPolicy:
        """Build the policy an operator configured, core protections included.

        ``policy.forbid_protected_path_edits`` remains the operator-only master
        switch (a repository policy may only force it on, never off). It
        decides whether the operator's own ``policy.protected_paths`` are
        enforced; the always-protected core is enforced either way, because a
        patch that edits the grading configuration would make the verdict a
        claim about the patch under review.
        """
        policy = getattr(config, "policy")  # noqa: B009 - config is typed as object
        resources = getattr(config, "resources")  # noqa: B009 - config is typed as object
        protected: list[str] = []
        if getattr(policy, "forbid_protected_path_edits", True):
            protected = list(getattr(policy, "protected_paths", []))
        return cls(
            max_changed_files=getattr(resources, "max_changed_files_per_repair", 20),
            max_diff_lines=getattr(resources, "max_changed_lines_per_repair", 500),
            protected_patterns=protected,
            allow_binary_changes=getattr(policy, "allow_binary_changes", False),
            allowed_binary_extensions=list(getattr(policy, "allowed_binary_extensions", [])),
        )

    def extract_affected_files(self, diff_text: str) -> list[str]:
        """Extract relative target file paths from unified diff headers.

        Git writes a path in several shapes (``+++ b/path``, a C-quoted
        ``+++ "b/path"`` and a ``+++ b/path<TAB>timestamp``), and a parser
        that understands only one of them does not see the file at all. The
        shared parser in :mod:`autofix_os.security.path_safety` handles every
        shape, so the protected-path rules apply to the file the diff really
        names. The ``diff --git`` header is parsed as well, so a rename is
        visible even when it carries no hunk.

        Binary diffs carry no ``---``/``+++`` lines (git prints
        ``Binary files ... differ`` or a ``GIT binary patch`` body instead), so
        the git binary markers are parsed too. Without that, a binary-only
        patch would look like it affects no files and would slip past the
        file-count and binary policies.
        """
        affected: set[str] = set()
        lines = diff_text.splitlines()
        for index, line in enumerate(lines):
            raws: tuple[str, ...] = ()
            if (
                line.startswith("--- ")
                and index + 1 < len(lines)
                and lines[index + 1].startswith("+++ ")
                # A hunk header follows the pair; without it the two lines are
                # diff *content* (a removed line that starts with "-- "), not
                # a file header.
                and lines[index + 2 : index + 3]
                and lines[index + 2].startswith("@@")
            ):
                raws = (line[4:], lines[index + 1][4:])
            elif line.startswith("diff --git "):
                left, right = split_diff_git_paths(line)
                raws = tuple(raw for raw in (left, right) if raw)
            for raw in raws:
                path = parse_diff_path(raw)
                if path:
                    affected.add(path)
        affected.update(binary_marker_paths(diff_text))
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

            try:
                protected = path_is_protected(norm_f, self.protected_patterns)
            except PathSafetyError as err:
                # A malformed protected entry is a configuration error, and
                # a configuration error must never let a patch through.
                raise DiffPolicyViolationError(
                    f"Protected-path configuration is invalid: {err}"
                ) from err
            if protected:
                raise DiffPolicyViolationError(
                    f"Patch modifies protected file '{f}': protected paths may not be "
                    "edited by a repair patch, because the verifier would then be "
                    "graded by the patch under review."
                )

            if worktree is not None:
                # Enforce path traversal safety
                try:
                    safe_relative_path(worktree, f)
                except PathSafetyError as err:
                    raise DiffPolicyViolationError(
                        f"Patch attempts dangerous path traversal: {err}"
                    ) from err

        if worktree is not None:
            # The diff text alone cannot tell that a file is binary: git
            # renders a file without a NUL byte as text. The bytes of the
            # changed files are read instead.
            violation = binary_content_violation(
                worktree,
                files,
                allow_binary_changes=self.allow_binary_changes,
                allowed_extensions=self.allowed_binary_extensions,
            )
            if violation is not None:
                raise DiffPolicyViolationError(violation)

        return True, "Diff policy checks passed"


def evaluate_diff_policy(diff_text: str, worktree: Path | None = None, policy: DiffPolicy | None = None) -> DiffDecision:
    pol = policy or DiffPolicy()
    try:
        allowed, msg = pol.validate_patch(diff_text, worktree=worktree)
        return DiffDecision(allowed=allowed, rejection_reason=None if allowed else msg)
    except DiffPolicyViolationError as exc:
        return DiffDecision(allowed=False, rejection_reason=str(exc))
