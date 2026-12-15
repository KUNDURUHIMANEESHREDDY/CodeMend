# Phase 2 non-Python fixture

A tiny JavaScript project. It contains:

* **no** `.py` source files, and
* **no** `requirements*.txt` (or any other Python manifest).

It exists to prove that "not applicable" is reported as `unsupported` — a gap —
and never silently rendered as a clean scan. With the default Phase 2 matrix,
`ruff`, `mypy`, `bandit` and `pip-audit` have nothing to analyse, while the
language-agnostic `detect-secrets` scanner still runs and completes.

The expected outcomes are:

* `ruff`, `mypy`, `bandit`, `pip-audit` -> `unsupported`
* `detect-secrets` -> `completed` with 0 findings
* run status -> `incomplete` (not clean), findings -> 0, `gaps` -> non-empty
