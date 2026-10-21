# Contributing to AutoFix OS

Thanks for helping. AutoFix OS is a terminal-first, local-first code analysis
and repair tool. Two rules shape every contribution:

1. **Documentation must match real behaviour.** Spec section 19 item 5 forbids
   claiming that a command, scanner, sandbox, publication step, or package
   works unless it was actually run and tested. Spec section 19 item 4 forbids
   placeholders that return fake findings or fake successful repairs.
2. **The CLI is the product.** Do not add a web dashboard or require an HTTP
   API for the initial release (spec section 19 item 2). The FastAPI API,
   dashboard and auth code under `src/autofix_os/api/`, `dashboard/`, `auth/`
   and `main.py` are legacy from an earlier spec, excluded from the type gate,
   and must not be advertised as supported. Do not build on them.

## Development setup

Requires **Python 3.11+** and **Git**. Docker is optional (see
[`docs/supported-matrix.md`](docs/supported-matrix.md)).

```bash
git clone <repo-url>
cd repair
python -m pip install -e ".[dev]"
```

`.[dev]` adds `pytest`, `pytest-asyncio`, `ruff` and `mypy`.

## Running the CLI from a checkout

The console entry point is `autofix` once the package is installed. Without an
install, run the module directly:

```bash
# Windows PowerShell
$env:PYTHONPATH = "src"
python -m autofix_os.cli.main --help
python -m autofix_os.cli.main version
python -m autofix_os.cli.main doctor
python -m autofix_os.cli.main config show --paths

# POSIX
PYTHONPATH=src python -m autofix_os.cli.main --help
```

## The gate

These are the exact commands the project's CI gate runs on every supported OS
(`.github/workflows/ci.yml`):

```bash
python -m ruff check src tests
python -m mypy
python -m pytest -q
```

Plus a CLI smoke check that must keep working:

```bash
python -m autofix_os.cli.main version
python -m autofix_os.cli.main --help
python -m autofix_os.cli.main config show --paths
python -m autofix_os.cli.main policy show
python -m autofix_os.cli.main --json version
```

Notes on the gate:

- `mypy` runs in **strict** mode (`pyproject.toml`, `[tool.mypy]`) over the whole
  `autofix_os` package, with **no exclusions**. An earlier revision excluded the
  legacy web layer (`api/`, `dashboard/`, `main.py`) and hid 44 real strict
  errors; those are fixed and typed like everything else, so the whole package
  is checked. **Do not narrow the type gate with an exclusion.**
- If you change a command, an exit code, or the JSON output shape, update
  [`docs/cli-reference.md`](docs/cli-reference.md) in the same change.
- If you change the supported platforms, languages or precondition checks,
  update [`docs/supported-matrix.md`](docs/supported-matrix.md).
- Run `ruff format` if you use it locally; the gate checks `ruff check`, which
  covers `E`, `F`, `I`, `B`, `UP`, `SIM`.

## Making a change

1. **Read the code you are documenting or changing.** AutoFix OS has a small
   number of deliberately honest modules; guessed behaviour is the most common
   source of bad contributions.
2. **Keep CLI handlers thin.** Parse arguments, call an application service,
   render the result, map the domain outcome to an exit code. Business rules
   belong in `application/`, `domain/`, `policy/` or `verification/`, never in
   `cli/` (spec section 3.1).
3. **Use the standard exit codes** from `src/autofix_os/domain/exit_codes.py`
   (spec section 2.4). Do not invent new codes.
4. **Never weaken a security control** to make a test pass. Redaction, path
   containment, environment scrubbing and output caps are load-bearing.
5. **Add tests** for new behaviour. Scanner adapters are tested with a mocked
   broker (see `tests/unit/test_additional_scanners.py`); if you add a real
   end-to-end test against a real binary, record the exact command and result.
6. **Do not commit secrets.** No live credentials in `.toml`, `.env`, policy
   files, fixtures, logs or test data. Use environment injection or the `gh`
   credential store.

## Branch and PR expectations

- Branch from `main`; use a short descriptive branch name.
- Keep the change focused. One capability per PR where practical.
- The PR description must state, explicitly:
  - **what was implemented**;
  - **the exact commands you ran** and their results;
  - **what was not run** (for example a real scanner binary that was absent);
  - **known gaps and security implications** of the change.
- A change that documents a capability as working must include the evidence
  that it works. A change that adds a capability that could not be validated
  end-to-end must document it as a known gap.
- Do not reformat or rewrite unrelated files, and do not delete the legacy web
  code unless a maintainer has explicitly decided its fate.

## Reporting issues

Use the issue template that best matches the report. For anything security
related, follow [`SECURITY.md`](SECURITY.md) instead of opening a public issue.

When reporting a bug, include:

- `autofix version` output and your OS/Python version;
- the exact command and the full output;
- whether the target path is a Git repository;
- the relevant entry from `autofix doctor`.

## Documentation style

- Terminal-first: show commands and their real output, not screenshots.
- State limitations next to the capability they bound, not in a footnote.
- Prefer "not implemented yet" / "not validated end-to-end" over vague
  qualifiers such as "experimental" or "coming soon".
- Reference spec sections by number when a behaviour is traceable to the
  specification: `autofix_os_terminal_production_spec.md`.

## License

By contributing you agree that your contribution is licensed under the MIT
License in [`LICENSE`](LICENSE).
