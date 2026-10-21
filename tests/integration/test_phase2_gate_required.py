"""A required acceptance gate must fail, not skip.

The Phase 2 acceptance gate proves the real scanner matrix: the real
installed tools, against the committed fixtures, with nothing mocked. When it
cannot run -- the tools are missing, or the network gate is off -- pytest
*skips* the module, and a skipped gate is a green run that proved nothing.

That is exactly what happened in CI: the step ran the module without the
network gate, all thirteen tests skipped, and the job passed with a green
tick. The only real check in that step was the separate ``scanners.smoke``
grep, so the acceptance gate itself was never exercised.

CI therefore declares the gate required (``AUTOFIX_PHASE2_REQUIRED=1``) and
this module turns "the gate would have skipped" into a failure that names the
precondition that is missing. A local run keeps the default (the gate may
skip), so the ordinary suite stays hermetic.
"""

from __future__ import annotations

import os
import shutil

#: The tools the Phase 2 gate runs for real.
REQUIRED_TOOLS: tuple[str, ...] = ("ruff", "mypy", "bandit", "pip-audit", "detect-secrets")

#: Whether this run declares the gate required.
REQUIRED: bool = os.environ.get("AUTOFIX_PHASE2_REQUIRED", "").strip() == "1"

#: The gate needs the network: pip-audit resolves the fixture's packages and
#: reads an advisory database.
NETWORK_ENABLED: bool = os.environ.get("AUTOFIX_NETWORK_TESTS", "").strip() == "1"


def test_a_required_phase2_gate_cannot_skip() -> None:
    """A required gate that cannot run must fail the run, not skip it."""
    if not REQUIRED:
        # Not required here: the gate is allowed to skip, which is what keeps
        # the ordinary suite hermetic and offline.
        return

    missing = [tool for tool in REQUIRED_TOOLS if shutil.which(tool) is None]
    assert not missing, (
        "the Phase 2 acceptance gate is required (AUTOFIX_PHASE2_REQUIRED=1) but "
        f"these tools are missing: {', '.join(missing)}. Install them with: "
        "pip install 'autofix-os[phase2]'."
    )
    assert NETWORK_ENABLED, (
        "the Phase 2 acceptance gate is required (AUTOFIX_PHASE2_REQUIRED=1) but the "
        "network gate is off: pip-audit resolves the fixture's packages and reads an "
        "advisory database, so the gate cannot prove anything without it. Set "
        "AUTOFIX_NETWORK_TESTS=1."
    )
