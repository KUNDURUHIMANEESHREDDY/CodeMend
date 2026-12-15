"""The declared Phase 2 scanner support matrix and capability gating.

Spec section 5.1 asks for "a small, tested supported matrix" and section 5.2 for
capability-based reporting: the product must say what was and was not run for a
given project type. This module is the single place that answer is computed.

The first support matrix is deliberately narrow: **Python projects analysed with
real, pip-installable tools**.

===============  ==================  ===================================
scanner id       category            tool
===============  ==================  ===================================
``ruff``         static analysis     ruff (lint + code quality)
``mypy``         type checking       mypy
``bandit``       Python security     bandit
``pip-audit``    dependency vulns    pip-audit (JSON)
``detect-secrets`` secrets           Yelp detect-secrets
===============  ==================  ===================================

Every other adapter in the tree is registered as *experimental*: it still runs
when explicitly enabled, but it is not part of the validated matrix and is
reported as such in `autofix doctor`, the run report and the docs.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from autofix_os.scanners.adapter import ScannerSpec

#: Identifier of this matrix. Bump it when the validated set changes.
MATRIX_ID = "phase2.python.v1"
MATRIX_DESCRIPTION = "Python static analysis, type checking, security, dependency and secret scanning"

#: Validated, end-to-end tested adapters (see tests/integration/test_phase2_real_scanners.py).
SUPPORTED_SCANNER_IDS: tuple[str, ...] = (
    "ruff",
    "mypy",
    "bandit",
    "pip-audit",
    "detect-secrets",
)

#: Registered but not part of the validated matrix. They run only when named in
#: ``scanners.enabled`` and are reported as experimental everywhere.
EXPERIMENTAL_SCANNER_IDS: tuple[str, ...] = (
    "secrets-regex",
    "semgrep",
    "gitleaks",
    "trivy",
    "checkov",
    "pyright",
    "osv-scanner",
    "eslint",
    "tsc",
)

#: Scanners that need network egress to work at all (reported, never assumed).
NETWORK_REQUIRED_SCANNER_IDS: tuple[str, ...] = ("pip-audit", "semgrep", "trivy", "osv-scanner")

#: Directories that must never be scanned for secrets: tool caches, VCS state
#: and dependency trees produce false positives and are not repository source.
DEFAULT_EXCLUDED_DIRS: tuple[str, ...] = (
    ".git",
    ".hg",
    ".svn",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    ".tox",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "vendor",
    "dist",
    "build",
    "target",
    "__pycache__",
    ".autofix",
)

#: Directory names ignored when locating dependency manifests / sources.
IGNORED_DIR_NAMES: frozenset[str] = frozenset(DEFAULT_EXCLUDED_DIRS)


@dataclass(frozen=True)
class MatrixEntry:
    """One row of the documented support matrix."""

    scanner_id: str
    category: str
    capability: str
    executable: str
    supported: bool
    requires_network: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "scanner_id": self.scanner_id,
            "category": self.category,
            "capability": self.capability,
            "executable": self.executable,
            "supported": self.supported,
            "requires_network": self.requires_network,
        }


def _spec_of(adapter: Any) -> ScannerSpec | None:
    spec = getattr(adapter, "spec", None)
    return spec if isinstance(spec, ScannerSpec) else None


def matrix_entries(adapters: list[Any] | None = None) -> list[MatrixEntry]:
    """The declared matrix, derived from the registered adapter specs."""
    if adapters is None:
        from autofix_os.scanners.registry import default_scanners

        adapters = default_scanners()
    entries: list[MatrixEntry] = []
    for adapter in adapters:
        spec = _spec_of(adapter)
        if spec is None:
            continue
        entries.append(
            MatrixEntry(
                scanner_id=spec.scanner_id,
                category=spec.category,
                capability=", ".join(spec.capabilities) or spec.category,
                executable=spec.executable,
                supported=spec.supported,
                requires_network=spec.requires_network,
            )
        )
    return entries


def resolve_languages(
    repo_path: str | Path,
    languages: Mapping[str, Any] | None = None,
) -> dict[str, float]:
    """Return the project language mix, detecting it only when not supplied.

    ``ScanService`` passes the already-detected mix so gating costs nothing; a
    direct adapter call detects it locally instead.
    """
    if languages is not None:
        return {str(k): float(v) for k, v in languages.items()}
    path = Path(repo_path)
    if not path.is_dir():
        return {}
    from autofix_os.discovery.language_detector import detect_languages

    return detect_languages(path)


def find_manifests(repo_path: str | Path, patterns: tuple[str, ...]) -> list[str]:
    """Repo-relative manifests matching *patterns*, searched to a bounded depth.

    Only the repository root and one nested level are searched, and ignored
    directories are skipped, so a vendored copy of a lockfile inside
    ``node_modules`` or a virtualenv can never drive a scan.
    """
    root = Path(repo_path)
    if not root.is_dir() or not patterns:
        return []
    found: list[str] = []
    for pattern in patterns:
        found.extend(str(p.relative_to(root)).replace("\\", "/") for p in root.glob(pattern) if p.is_file())
        for child in sorted(root.iterdir()):
            if not child.is_dir() or child.name in IGNORED_DIR_NAMES:
                continue
            found.extend(
                str(p.relative_to(root)).replace("\\", "/") for p in child.glob(pattern) if p.is_file()
            )
    return sorted(dict.fromkeys(found))


def applicability_reason(
    spec: ScannerSpec,
    repo_path: str | Path,
    languages: Mapping[str, Any] | None,
) -> str | None:
    """Reason this scanner cannot analyse *repo_path*, or ``None`` if it can."""
    resolved = resolve_languages(repo_path, languages)
    if not spec.applies_to_languages(resolved):
        wanted = ", ".join(sorted(spec.languages)) or "supported"
        have = ", ".join(sorted(resolved)) or "none"
        return f"unsupported: no {wanted} sources detected (project languages: {have})"
    if spec.requires_files and not find_manifests(repo_path, spec.requires_files):
        joined = ", ".join(spec.requires_files)
        return f"unsupported: no dependency manifest matching {joined} was found"
    return None
