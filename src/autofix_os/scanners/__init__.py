"""Scanners package."""

from autofix_os.scanners.adapter import ScannerAdapter, ScannerResult
from autofix_os.scanners.bandit_adapter import BanditAdapter, BanditScanner
from autofix_os.scanners.checkov_adapter import CheckovAdapter, CheckovScanner
from autofix_os.scanners.eslint_adapter import EslintAdapter, EslintScanner
from autofix_os.scanners.fake_adapter import FakeScannerAdapter
from autofix_os.scanners.gitleaks_adapter import GitleaksAdapter, GitleaksScanner
from autofix_os.scanners.mypy_adapter import MypyAdapter, MypyScanner
from autofix_os.scanners.osv_adapter import (
    OSVAdapter,
    OsvAdapter,
    OSVScannerAdapter,
    OsvScannerAdapter,
)
from autofix_os.scanners.pyright_adapter import PyrightAdapter, PyrightScanner
from autofix_os.scanners.registry import default_scanners, get_scanners
from autofix_os.scanners.ruff_adapter import RuffAdapter, RuffScanner
from autofix_os.scanners.secrets_adapter import SecretsAdapter, SecretsScanner
from autofix_os.scanners.semgrep_adapter import SemgrepAdapter, SemgrepScanner
from autofix_os.scanners.trivy_adapter import TrivyAdapter, TrivyScanner
from autofix_os.scanners.tsc_adapter import TscAdapter, TscScanner

__all__ = [
    "ScannerAdapter",
    "ScannerResult",
    "FakeScannerAdapter",
    "RuffAdapter",
    "RuffScanner",
    "SecretsAdapter",
    "SecretsScanner",
    "BanditAdapter",
    "BanditScanner",
    "MypyAdapter",
    "MypyScanner",
    "PyrightAdapter",
    "PyrightScanner",
    "SemgrepAdapter",
    "SemgrepScanner",
    "OSVScannerAdapter",
    "OsvScannerAdapter",
    "OSVAdapter",
    "OsvAdapter",
    "GitleaksAdapter",
    "GitleaksScanner",
    "CheckovAdapter",
    "CheckovScanner",
    "EslintAdapter",
    "EslintScanner",
    "TscAdapter",
    "TscScanner",
    "TrivyAdapter",
    "TrivyScanner",
    "default_scanners",
    "get_scanners",
]
