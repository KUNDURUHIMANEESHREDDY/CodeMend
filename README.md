# AutoFix OS / RepoFixOS

**Terminal-first, local-first code analysis and independently verified repair.**

AutoFix OS is a command-line tool that scans a repository for defects,
vulnerabilities and secrets, records what it found in a durable local state
store, and - in repair modes - attempts a bounded, policy-controlled fix inside
a disposable Git worktree. There is no server and no browser UI: the product
is the command, its output, its exit codes, and the state it keeps.

> **RepoFixOS audits a repository, prioritizes evidence-backed findings, and
> can prepare candidate fixes in an isolated workspace. It verifies proposed
> changes using configured checks and provides a reviewable report. It does not
> guarantee detection of every defect, and it will not push, merge, deploy, or
> perform destructive operations without explicit authorization.**

The command is installed as both `repofix` (the canonical name) and
`autofix`. They are the same program.

This README describes what the code **actually does today**. Where a capability
is incomplete, it says so next to the feature because spec section 19 item 5
forbids claiming that a command, scanner, sandbox, or publication step works
unless it was run and tested.

> **Project status: phased implementation, not yet production-ready.** The
> validated Python scanner matrix, durable SQLite state, isolated worktrees, an
> independent verification gate, real GitHub publication (tested against a local
> bare remote), a real OpenAI-compatible provider, backups and process-tree
> termination are implemented. Repository tests, `py_compile` and the
> patch-generation tools run through one execution seam: a disposable Docker
> container by default, or the host under the explicit trusted-local `process`
> runtime. The container path was proven on the machine this was built on: the
> image was built, a real repository suite ran inside it
> (`tests/integration/test_sandbox_container_real.py`,
> `tests/integration/test_sandbox_prove_real.py`), and `autofix sandbox prove`
> exercises the same production path on demand. What that proof does not cover:
> no adversarial escape attempt has been made against the container boundary,
> and the image carries the tool set, not a project's dependencies. Read
> [Limitations and known gaps](#limitations-and-known-gaps) before using it on
> anything you care about.

---

## Contents

- [Install](#install)
- [Prerequisites](#prerequisites)
- [First run](#first-run)
- [What a scan does](#what-a-scan-does)
- [Repair and independent verification](#repair-and-independent-verification)
- [Supported scanners and languages](#supported-scanners-and-languages)
- [Data sharing and LLM providers](#data-sharing-and-llm-providers)
- [GitHub publication](#github-publication)
- [Security model](#security-model)
- [Limitations and known gaps](#limitations-and-known-gaps)
- [Backup and restore](#backup-and-restore)
- [Troubleshooting](#troubleshooting)
- [Documentation](#documentation)
- [Legacy web code (unsupported)](#legacy-web-code-unsupported)
- [License](#license)

---

## Install

Requires **Python 3.11 or newer** and **Git**.

Normal CLI installation does not install the unsupported legacy web stack:

```bash
python -m pip install .
```

For contributors and the full repository test suite:

```bash
python -m pip install -e ".[dev]"
```

The `[dev]` extra includes the legacy web dependencies because existing API
and dashboard tests still import them. To inspect or maintain the unsupported
web code without installing the rest of the development tools, install the
explicit extra:

```bash
python -m pip install ".[legacy-web]"
```

Either normal or development installation provides the `autofix` console
script, declared in `pyproject.toml` as:

```toml
[project.scripts]
autofix = "autofix_os.cli.main:main"
```

Without an install, run the module directly:

```bash
# Windows PowerShell
$env:PYTHONPATH = "src"
python -m autofix_os.cli.main --help

# POSIX
PYTHONPATH=src python -m autofix_os.cli.main --help
```

Verify the install:

```text
$ autofix version
AutoFix OS version 0.1.0
```

---

## Prerequisites

| Component | Required? | Notes |
|---|---|---|
| Python 3.11+ | **Required** | `doctor` fails below 3.11 |
| Git | **Required** | Base SHA capture, worktrees, apply and publication |
| Scanner binaries | **Required for the validated matrix** | `ruff`, `mypy`, `bandit`, `pip-audit`, `detect-secrets`; a missing scanner is exit `4`, never clean |
| Docker | Required for the default `sandbox.runtime = "docker"` | The CLI, a running daemon and the configured image must all be present, or repair refuses before any side effect. `process` is an explicit trusted-local opt-in |
| GitHub CLI (`gh`) | Optional | Only for `autofix github ...`; auth is owned by `gh` |
| LLM provider | Optional | No model by default (`none`); `openai`, `custom` and `ollama` require consent; `mock` is an explicit opt-in for tests |

The authoritative matrix is in
[`docs/supported-matrix.md`](docs/supported-matrix.md).

---

## First run

```bash
# 1. Check prerequisites. Exit non-zero when a required control is unavailable.
autofix doctor

# 2. Create config, directories and the SQLite schema.
autofix init

# 3. See where state lives.
autofix config show --paths
```

---

## Legacy web code (unsupported)

An earlier product specification produced a FastAPI web API, an HTML dashboard,
and role-based authorization. That code is still in the tree:

- `src/autofix_os/api/`
- `src/autofix_os/dashboard/`
- `src/autofix_os/auth/`
- `src/autofix_os/main.py` (the FastAPI application object)

The terminal-first specification says not to add a web dashboard or require an
HTTP API for the initial release. The web code is not a supported entry point,
has no security guarantee, and should not receive new work. It has not been
deleted because its removal (and the dependent legacy tests) is a separate
decision.

The FastAPI and Uvicorn packages are now optional: normal CLI installation does
not install them. The explicit `legacy-web` extra is provided only for local
maintenance or inspection; it does not make the legacy API a supported or
production-hardened service.

---

## License

MIT. See [`LICENSE`](LICENSE).
