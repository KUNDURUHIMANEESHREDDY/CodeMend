"""Real-tool checks for the experimental JavaScript/TypeScript adapters.

These tests run the real ``eslint`` and ``tsc`` binaries when they are on
PATH and skip (never silently pass) when they are missing. They are not part
of the validated Phase 2 matrix: the sandbox image does not carry Node tools
yet, so the adapters stay experimental.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from autofix_os.scanners.eslint_adapter import EslintAdapter
from autofix_os.scanners.tsc_adapter import TscAdapter

ESLINT_BIN = shutil.which("eslint")
TSC_BIN = shutil.which("tsc")
HAS_ESLINT = ESLINT_BIN is not None
HAS_TSC = TSC_BIN is not None


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.mark.skipif(not HAS_ESLINT, reason="eslint is not installed")
def test_real_eslint_finds_eval_and_ignores_repository_config(tmp_path: Path) -> None:
    (tmp_path / "app.js").write_text(
        "export function run(x) {\n  return eval(x);\n}\n", encoding="utf-8"
    )
    # Executable repo config must never be loaded: if ESLint read this file,
    # the run would throw and fail instead of reporting the finding.
    (tmp_path / "eslint.config.js").write_text(
        "throw new Error('repository config must not execute');\n", encoding="utf-8"
    )
    before = _snapshot(tmp_path)
    result = EslintAdapter(eslint_bin=ESLINT_BIN or "eslint").run(str(tmp_path), languages={"javascript": 1.0})
    assert result.status == "completed", result.error
    rules = {finding["rule_id"] for finding in result.findings}
    assert "no-eval" in rules
    assert _snapshot(tmp_path) == before


@pytest.mark.skipif(not HAS_ESLINT, reason="eslint is not installed")
def test_real_eslint_clean_fixture(tmp_path: Path) -> None:
    (tmp_path / "ok.js").write_text("export const value = 1;\n", encoding="utf-8")
    result = EslintAdapter(eslint_bin=ESLINT_BIN or "eslint").run(str(tmp_path), languages={"javascript": 1.0})
    assert result.status == "completed", result.error
    assert result.findings == []


@pytest.mark.skipif(not HAS_TSC, reason="tsc is not installed")
def test_real_tsc_finds_type_error_and_clean(tmp_path: Path) -> None:
    (tmp_path / "tsconfig.json").write_text(
        '{"compilerOptions": {"noEmit": true, "strict": true, "target": "ES2020", '
        '"module": "ESNext"}, "include": ["*.ts"]}\n',
        encoding="utf-8",
    )
    (tmp_path / "bad.ts").write_text(
        "export function add(a: number, b: number): number { return a + b; }\n"
        "export const bad: number = add(1, 'x');\n",
        encoding="utf-8",
    )
    before = _snapshot(tmp_path)
    result = TscAdapter(tsc_bin=TSC_BIN or "tsc").run(str(tmp_path), languages={"typescript": 1.0})
    assert result.status == "completed", result.error
    assert result.findings
    assert result.findings[0]["rule_id"].startswith("TS")
    assert result.findings[0]["file_path"] == "bad.ts"
    assert _snapshot(tmp_path) == before

    (tmp_path / "bad.ts").unlink()
    (tmp_path / "ok.ts").write_text(
        "export function add(a: number, b: number): number { return a + b; }\n",
        encoding="utf-8",
    )
    clean = TscAdapter(tsc_bin=TSC_BIN or "tsc").run(str(tmp_path), languages={"typescript": 1.0})
    assert clean.status == "completed", clean.error
    assert clean.findings == []
