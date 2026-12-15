"""Manual, opt-in, no-network behavioral contract comparison.

Requires two clean Git snapshots at exact SHAs plus a trusted probe with
a known SHA256. Does not execute repository code outside Docker.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from autofix_os.github.isolated_behavior import verify_isolated_behavior


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--baseline-sha", required=True)
    parser.add_argument("--changed-root", type=Path, required=True)
    parser.add_argument("--changed-sha", required=True)
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--probe-sha256", required=True)
    parser.add_argument("--image", required=True, help="Previously downloaded local image")
    parser.add_argument("--regression-exit", type=int, default=20)
    parser.add_argument(
        "--execute-isolated", action="store_true",
        help="Explicitly authorize running the trusted probe inside restricted Docker",
    )
    args = parser.parse_args()
    result = verify_isolated_behavior(
        baseline_root=args.baseline_root,
        baseline_sha=args.baseline_sha,
        changed_root=args.changed_root,
        changed_sha=args.changed_sha,
        probe=args.probe,
        probe_sha256=args.probe_sha256,
        image=args.image,
        regression_exit=args.regression_exit,
        execute=args.execute_isolated,
    )
    print(json.dumps(result.as_dict(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
