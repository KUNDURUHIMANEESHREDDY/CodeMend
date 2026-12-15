# Release engineering

CodeMend ships as two Python artifacts: `codemend-<version>.tar.gz`
(sdist) and `codemend-<version>-py3-none-any.whl`. Builds and publication are
owned by `.github/workflows/release.yml`; no credentials are stored in the
repository or workflow.

## Gate before tagging

All release gates must be green on the exact commit you intend to tag:

```text
python scripts/check_workflow_action_pins.py
python -m ruff check src tests
python -m mypy
python -m pytest -q
python -m build --outdir dist
python scripts/verify_distribution.py --dist dist --smoke-install
```

The distribution verifier (`scripts/verify_distribution.py`) is stdlib-only
and fails closed when:

- the wheel filename or metadata name/version drifts from `pyproject.toml`;
- the wheel omits the CLI entry points (`codemend`, `autofix`, `repofix`) or
  the `LICENSE` file;
- the wheel ships `tests/` or pulls a legacy web framework (FastAPI, Uvicorn,
  Starlette, etc.) into runtime `Requires-Dist`;
- the sdist omits required sources or `LICENSE`;
- `--smoke-install` clean-venv install fails, `codemend version` / `--help`
  fails, or uninstall leaves the console script or importable package behind.

CI's `locked-install` job separately verifies the hash-locked runtime
(`lockfile`) and rejects legacy web packages. The Security workflow owns the
dependency audit, Gitleaks history scan and locked-runtime SBOM.

## Cutting a release

1. Move `## [Unreleased]` in `CHANGELOG.md` to the new version and update the
   version in both `pyproject.toml` and `src/autofix_os/cli/main.py`
   (`__version__`). Commit and merge through the normal PR gates
   (`required` and `release gate`).
2. Tag the merged commit and push the tag:

   ```bash
   git tag -a v0.1.0 -m "CodeMend 0.1.0"
   git push origin v0.1.0
   ```

   The build job rejects tags that do not equal `v<pyproject version>`.

3. `Release` builds the sdist/wheel with `SOURCE_DATE_EPOCH` pinned to the
   commit timestamp, runs the distribution contract plus clean
   install/uninstall smoke test, generates `sbom.cdx.json` for the locked
   runtime, uploads artifacts, and creates GitHub build provenance for
   `dist/*` (public repositories).
4. The `publish` job runs only for tag refs and only after the protected
   `pypi` GitHub environment approves. It publishes with PyPI trusted
   publishing (OIDC `id-token: write`), not a stored API token.

`workflow_dispatch` on a branch or tag builds and verifies artifacts without
publishing (`publish` defaults to false); choosing `publish=true` on a tag
ref still waits for the `pypi` environment approval.

## One-time PyPI trusted publisher setup

Register a GitHub publisher on PyPI for project `codemend`:

- owner/repository: `KUNDURUHIMANEESHREDDY/CodeMend`
- workflow filename: `release.yml`
- environment: `pypi`

In GitHub, create the `pypi` environment with required reviewers and restrict
deployments to `v*` tags. Until that publisher and environment exist, leave
the workflow build-only (no tag push), or the `publish` job will fail closed.

## Verify a published release

```bash
python -m venv /tmp/codemend-release
/tmp/codemend-release/bin/pip install --no-cache-dir "codemend==0.1.0"
/tmp/codemend-release/bin/codemend version
/tmp/codemend-release/bin/codemend --help
```

On Windows use `Scripts\pip.exe`, `Scripts\codemend.exe` or the equivalent
venv paths.

## Rollback

PyPI releases are immutable: never move or reuse a tag. If a release is bad:

1. Yank the affected version on PyPI (it stays installable only by exact
   pin, and normal resolution skips it).
2. Delete or mark the GitHub Release/tag as superseded; do not retag.
3. Fix forward with a new patch version, repeating the PR gates and tag
   flow above.

`python -m pip install --force-reinstall codemend==<previous>` remains the
operator fallback for pinned deployments.
