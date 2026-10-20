# Phase 2 seeded Python fixture — intentionally vulnerable

**Every credential in this fixture is fake.** The AWS access key and the GitHub
token are obviously-fake placeholders (`AKIAFAKE...`, `ghp_FAKE...`); they are
not real, never were real, and grant access to nothing. They exist only so the
`detect-secrets` adapter has a deterministic, well-known pattern to find.

This directory is a test fixture for AutoFix OS Phase 2. It is deliberately
broken so the real scanner matrix produces a known, reproducible set of
findings. **Do not "fix" the seeds, and do not copy this code anywhere.**

## Seeded defects

| Scanner | Seed | Expected observation |
| --- | --- | --- |
| ruff | `app/quality.py` | `F401` unused import; `B006` mutable default argument |
| mypy | `app/typed.py` | `return-value` error on an annotated function |
| bandit | `app/security.py` | `B105` hardcoded password, `B324` `hashlib.md5`, `B602` `subprocess` `shell=True`, `B301` `pickle.loads`, `B506` `yaml.load` |
| detect-secrets | `app/settings_fake.py` | fake `AWS Access Key` and fake `GitHub Token` |
| pip-audit | `requirements.txt` | `PyYAML==5.3.1` is affected by `PYSEC-2021-142` (aliases `CVE-2020-14343`, `GHSA-8q59-q68h-6hv4`) |

## Notes

* Files are importable/valid Python. `app/__init__.py` is intentionally absent so
  the scanners analyse plain modules without package-resolution noise.
* No `.git` directory is committed here; the integration test initialises one in
  a throwaway copy when it needs a commit SHA.
* The scans are read-only; the acceptance test asserts this tree is byte-for-byte
  unchanged after a full matrix run.
