"""Read-only cross-repository review evidence orchestration (explicit Docker opt-in).

Combines pinned version-range evidence, KALDRAX's optional AST caller scan
and the existing trusted probe verifier without executing consumer code or
publishing model-generated findings. Defaults to preview only.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from autofix_os.github.review_orchestration import orchestrate_cross_repo_review


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--consumer-root", type=Path, required=True)
    parser.add_argument("--consumer-sha", required=True)
    parser.add_argument("--provider-package", required=True)
    parser.add_argument("--member", action="append", required=True)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--baseline-sha", required=True)
    parser.add_argument("--changed-root", type=Path, required=True)
    parser.add_argument("--changed-sha", required=True)
    parser.add_argument("--probe", type=Path)
    parser.add_argument("--probe-sha256")
    parser.add_argument("--image")
    parser.add_argument(
        "--execute", action="store_true",
        help="Explicitly authorize isolated, approved-probe Docker execution",
    )
    parser.add_argument("--output", type=Path, help="Optional local JSON report path")
    args = parser.parse_args()

    report = orchestrate_cross_repo_review(
        consumer_root=args.consumer_root,
        consumer_sha=args.consumer_sha,
        provider_package=args.provider_package,
        members=set(args.member),
        baseline_root=args.baseline_root,
        baseline_sha=args.baseline_sha,
        changed_root=args.changed_root,
        changed_sha=args.changed_sha,
        probe=args.probe,
        probe_sha256=args.probe_sha256,
        image=args.image,
        execute_behavior=args.execute,
    ).as_dict()
    encoded = json.dumps(report, sort_keys=True, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded)


if __name__ == "__main__":
    main()
