"""Opt-in read-only cross-repository evidence + isolated before/after probe.

Requires KALDRAX's optional cross_repository module installed from a trusted
checkout. External-call evidence and behavior reproduction are reported
separately: a coincident method name does NOT prove the downstream type.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from autofix_os.github.cross_file_review import _trusted_checkout
from autofix_os.github.isolated_behavior import verify_isolated_behavior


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
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--probe-sha256", required=True)
    parser.add_argument("--image", default="python:3.13-slim")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--output", type=Path, help="Optional JSON report destination")
    args = parser.parse_args()

    try:
        from kaldrax.cross_repository import discover_external_calls
    except ImportError as exc:
        raise SystemExit(
            "KALDRAX cross_repository is not installed; install reviewed draft code first."
        ) from exc

    consumer = _trusted_checkout(args.consumer_root, args.consumer_sha)
    scan = discover_external_calls(
        consumer,
        provider_package=args.provider_package,
        members=set(args.member),
    )
    replay = verify_isolated_behavior(
        baseline_root=args.baseline_root,
        baseline_sha=args.baseline_sha,
        changed_root=args.changed_root,
        changed_sha=args.changed_sha,
        probe=args.probe,
        probe_sha256=args.probe_sha256,
        image=args.image,
        execute=args.execute,
    )
    report = {
        "schema_version": 1,
        "consumer_commit": args.consumer_sha,
        "provider_base_commit": args.baseline_sha,
        "provider_changed_commit": args.changed_sha,
        "external_call_evidence": scan.to_dict(),
        "independently_observed_behavior": replay.as_dict(),
        "interpretation": (
            "Separate evidence streams. A matching external call and observed "
            "provider regression support investigation, but do not establish "
            "that the external application executed or failed."
        ),
        "github_comments_posted": 0,
    }
    encoded = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded)


if __name__ == "__main__":
    main()
