"""Smoke contract for optional read-only holdout benchmarking."""
from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_benchmark_is_not_required_to_execute_untrusted_repo_code(tmp_path: Path) -> None:
    pytest.importorskip("kaldrax.repository_intelligence")
    module_path = ROOT / "scripts" / "benchmark_pr_review_holdouts.py"
    spec = importlib.util.spec_from_file_location("pr_review_holdouts", module_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    source = tmp_path / "src" / "widget"
    source.mkdir(parents=True)
    (source / "__init__.py").write_text("", encoding="utf-8")
    (source / "helper.py").write_text(
        "def greet():\n    return 'hello'\n", encoding="utf-8"
    )
    (source / "consumer.py").write_text(
        "from .helper import greet\n\ndef render():\n    return greet()\n",
        encoding="utf-8",
    )
    # KALDRAX intentionally requires a real Git root. Initialize only the
    # original synthetic fixture; do not import or execute its Python source.
    for args in (
        ["git", "init", "-q"],
        ["git", "add", "."],
        ["git", "-c", "user.name=Benchmark", "-c",
         "user.email=benchmark@example.invalid", "commit", "-qm", "baseline"],
    ):
        subprocess.run(args, cwd=tmp_path, check=True, timeout=10, capture_output=True)
    result = module.benchmark_repository(tmp_path, limit=2)
    assert result["sampled_pairs"] >= 1
    assert result["true_positive"] == result["sampled_pairs"]
    assert result["false_positive"] == 0
    # Not a synthetic mutation written to disk: the checkout remains unchanged.
    assert (source / "helper.py").read_text(encoding="utf-8") == (
        "def greet():\n    return 'hello'\n"
    )
