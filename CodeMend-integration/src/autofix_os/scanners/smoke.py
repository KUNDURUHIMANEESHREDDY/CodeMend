"""Phase 2 scanner test/verification entry point.

Runs the frozen scanner contract directly against every adapter that is
installed on this machine, so the matrix can be re-proved without the full CLI
wiring. Not a substitute for the real acceptance test in
``tests/integration/test_phase2_real_scanners.py``; this is a fast, dependency-free
smoke check that prints one line per scanner and exits non-zero when a scanner
that should have run instead failed, timed out or was missing.

Usage (from the workspace root):

    python -m autofix_os.scanners.smoke <path-to-repository>

Exit codes: 0 = every selected scanner produced a result; 1 = at least one
selected scanner did not run (not_installed/failed/timed_out).
"""

from __future__ import annotations

import sys
from pathlib import Path

from autofix_os.scanners.adapter import is_failure, produced_result
from autofix_os.scanners.matrix import MATRIX_ID, SUPPORTED_SCANNER_IDS, matrix_entries
from autofix_os.scanners.registry import build_scanner


def _selected_scanners(ids: list[str]) -> list[str]:
    return ids or list(SUPPORTED_SCANNER_IDS)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print(__doc__)
        return 2
    repo_path = Path(args[0]).resolve()
    scanner_ids = _selected_scanners(args[1:])
    if not repo_path.is_dir():
        print(f"not a directory: {repo_path}")
        return 2

    print(f"matrix: {MATRIX_ID}")
    print(f"repo:   {repo_path}")
    failed: list[str] = []
    for scanner_id in scanner_ids:
        adapter = build_scanner(scanner_id)
        result = adapter.run(str(repo_path), timeout=300)
        status = result.status
        marker = "ok " if produced_result(status) else "GAP"
        print(
            f"[{marker}] {scanner_id:<15} status={status:<14} exit={result.exit_code} "
            f"findings={len(result.findings)} version={result.scanner_version!r}"
        )
        if result.reason:
            print(f"        reason: {result.reason}")
        if is_failure(status):
            failed.append(scanner_id)
    print(f"registered scanners: {len(matrix_entries())}")
    print("failed: " + (", ".join(failed) if failed else "none"))
    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
