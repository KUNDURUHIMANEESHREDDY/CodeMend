"""Reproducible read-only holdout benchmark on real repository dependency pairs.

Creates hypothetical Python signature regressions in memory; does not modify,
import, install dependencies from, or execute any application checkout.
This tests a limited static verifier, not real-world defect recall.
"""
from __future__ import annotations

import argparse
import ast
import copy
import json
from pathlib import Path
from typing import Any

from autofix_os.github.cross_file_verifier import (
    _is_direct_import,
    _is_unshadowed,
    _required_args,
    verify_python_contract,
)


def _source(root: Path, relative: str) -> str | None:
    if Path(relative).is_absolute() or ".." in Path(relative).parts:
        return None
    current = root
    for part in Path(relative).parts:
        current = current / part
        if current.is_symlink():
            return None
    try:
        if (
            not current.resolve(strict=True).is_relative_to(root.resolve(strict=True))
            or not current.is_file() or current.stat().st_size > 40_000
        ):
            return None
        return current.read_text(encoding="utf-8")
    except (OSError, UnicodeError, ValueError):
        return None


def benchmark_repository(root: Path, limit: int = 4) -> dict[str, Any]:
    from kaldrax.repository_intelligence import RepositoryIntelligenceAnalyzer

    analysis = RepositoryIntelligenceAnalyzer(root).analyze()
    cases: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for edge in analysis.dependencies:
        if len(cases) >= limit:
            break
        caller_path, target_path = edge["source"], edge["target"]
        if (
            caller_path == target_path or not caller_path.endswith(".py")
            or not target_path.endswith(".py")
        ):
            continue
        caller_source, base_source = _source(root, caller_path), _source(root, target_path)
        if caller_source is None or base_source is None:
            continue
        try:
            caller_tree, base_tree = ast.parse(caller_source), ast.parse(base_source)
        except (SyntaxError, ValueError):
            continue
        for fn in base_tree.body:
            if not isinstance(fn, ast.FunctionDef) or fn.decorator_list or fn.name.startswith("_"):
                continue
            symbol = fn.name
            if (caller_path, target_path, symbol) in seen:
                continue
            if (
                not _is_direct_import(caller_tree, target_path, symbol, caller_path)
                or not _is_unshadowed(caller_tree, symbol)
            ):
                continue
            required = _required_args(fn)
            if required is None:
                continue
            calls = [
                node for node in ast.walk(caller_tree)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == symbol and not node.keywords
                and not any(isinstance(arg, ast.Starred) for arg in node.args)
                and len(node.args) >= required
            ]
            if not calls:
                continue
            caller = calls[0]
            modified = copy.deepcopy(base_tree)
            changed_fn = next(
                node for node in modified.body
                if isinstance(node, ast.FunctionDef) and node.name == symbol
            )
            # Force a new missing required-argument condition without altering
            # any of the checked-out files. Keep original signatures intact.
            delta = len(caller.args) - required + 1
            changed_fn.args.posonlyargs = [
                ast.arg(arg=f"prreview_required_{i}") for i in range(delta)
            ] + changed_fn.args.posonlyargs
            try:
                head_source = ast.unparse(ast.fix_missing_locations(modified)) + "\n"
                parsed_head = ast.parse(head_source)
                changed_line = next(
                    node.lineno for node in parsed_head.body
                    if isinstance(node, ast.FunctionDef) and node.name == symbol
                )
            except (SyntaxError, ValueError):
                continue
            shared = dict(
                changed_path=target_path, changed_symbol=symbol,
                base_source=base_source, caller_source=caller_source,
                caller_line=caller.lineno, caller_path=caller_path,
            )
            positive = verify_python_contract(
                head_source=head_source, changed_line=changed_line, **shared,
            )
            negative = verify_python_contract(
                head_source=base_source, changed_line=fn.lineno, **shared,
            )
            cases.append({
                "target": target_path, "caller": caller_path, "symbol": symbol,
                "seeded_positive_detected": str(
                    positive.status == "static_contract_evidence"
                ),
                "unchanged_baseline_rejected": str(
                    negative.status != "static_contract_evidence"
                ),
            })
            seen.add((caller_path, target_path, symbol))
            if len(cases) >= limit:
                break

    tp = sum(c["seeded_positive_detected"] == "True" for c in cases)
    fp = sum(c["unchanged_baseline_rejected"] == "False" for c in cases)
    return {
        "repository": root.name,
        "scanned_files": analysis.scanned_files,
        "resolved_dependencies": len(analysis.dependencies),
        "sampled_pairs": len(cases),
        "true_positive": tp,
        "false_positive": fp,
        "precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "seeded_recall": round(tp / len(cases), 3) if cases else None,
        "cases": cases,
        "scope": "in-memory seeded signature breaks on real public dependency pairs",
        "limitations": "Not a model benchmark, no real historical bug labels, no PR execution.",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("repositories", nargs="+", type=Path)
    parser.add_argument("--limit", type=int, default=4)
    arguments = parser.parse_args()
    if not 1 <= arguments.limit <= 10:
        parser.error("--limit must be 1..10")
    print(json.dumps([
        benchmark_repository(path.resolve(), limit=arguments.limit)
        for path in arguments.repositories
    ], indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
