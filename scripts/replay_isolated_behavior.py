"""Manual, read-only Git-SHA-pinned behavior replay in an offline Docker container."""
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
    parser.add_argument("--image", default="python:3.13-slim")
    parser.add_argument("--execute", action="store_true", help="Opt in to restricted Docker replay")
    parser.add_argument("--regression-exit", type=int, default=20)
    args = parser.parse_args()
    outcome = verify_isolated_behavior(
        baseline_root=args.baseline_root,
        baseline_sha=args.baseline_sha,
        changed_root=args.changed_root,
        changed_sha=args.changed_sha,
        probe=args.probe,
        probe_sha256=args.probe_sha256,
        image=args.image,
        execute=args.execute,
        regression_exit=args.regression_exit,
    )
    print(json.dumps(outcome.as_dict(), sort_keys=True))


if __name__ == "__main__":
    main()
