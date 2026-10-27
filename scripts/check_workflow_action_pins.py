#!/usr/bin/env python3
"""Fail when a third-party GitHub Actions reference is not immutable."""

from __future__ import annotations

import re
import sys
from pathlib import Path

USE_LINE = re.compile(
    r'''^\s*(?:-\s*)?uses:\s*(?:(?P<single>'[^']+')|(?P<double>"[^"]+")|(?P<bare>[^\s#]+))'''
)
FULL_ACTION_SHA = re.compile(r"^[^@\s]+@[0-9a-fA-F]{40}$")
DOCKER_DIGEST = re.compile(r"^docker://.+@sha256:[0-9a-f]{64}$")


def find_unpinned_actions(workflows_dir: Path) -> list[str]:
    """Return actionable diagnostics for mutable external action references."""
    failures: list[str] = []
    workflow_files = sorted(workflows_dir.glob("*.yml")) + sorted(
        workflows_dir.glob("*.yaml")
    )
    for path in workflow_files:
        for line_number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            match = USE_LINE.match(line)
            if match is None:
                continue
            reference = (
                match.group("single")
                or match.group("double")
                or match.group("bare")
            )
            if reference is None:
                continue
            if reference.startswith(("'", '"')) and reference[-1:] == reference[:1]:
                reference = reference[1:-1]
            if reference.startswith("./"):
                continue
            if FULL_ACTION_SHA.fullmatch(reference) or DOCKER_DIGEST.fullmatch(
                reference
            ):
                continue
            failures.append(
                f"{path}:{line_number}: action must use a full commit SHA "
                f"(or a container digest): {reference}"
            )
    return failures


def main() -> int:
    workflows_dir = Path(".github/workflows")
    if not workflows_dir.is_dir():
        print(f"workflow directory not found: {workflows_dir}", file=sys.stderr)
        return 2
    failures = find_unpinned_actions(workflows_dir)
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print("All external workflow actions are pinned to immutable references.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
