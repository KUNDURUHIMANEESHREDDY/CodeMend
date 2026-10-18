"""Scanner registry helpers."""

from __future__ import annotations

from typing import Any

from autofix_os.scanners.bandit_adapter import BanditAdapter
from autofix_os.scanners.checkov_adapter import CheckovAdapter
from autofix_os.scanners.gitleaks_adapter import GitleaksAdapter
from autofix_os.scanners.mypy_adapter import MypyAdapter
from autofix_os.scanners.osv_adapter import OSVScannerAdapter
from autofix_os.scanners.pyright_adapter import PyrightAdapter
from autofix_os.scanners.ruff_adapter import RuffAdapter
from autofix_os.scanners.secrets_adapter import SecretsAdapter
from autofix_os.scanners.semgrep_adapter import SemgrepAdapter
from autofix_os.scanners.trivy_adapter import TrivyAdapter


def default_scanners() -> list[Any]:
    return [
        RuffAdapter(),
        SecretsAdapter(),
        BanditAdapter(),
        MypyAdapter(),
        PyrightAdapter(),
        SemgrepAdapter(),
        OSVScannerAdapter(),
        GitleaksAdapter(),
        CheckovAdapter(),
        TrivyAdapter(),
    ]


def get_scanners() -> list[Any]:
    return default_scanners()


def build_scanners() -> list[Any]:
    return default_scanners()
