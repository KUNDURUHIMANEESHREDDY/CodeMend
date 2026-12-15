"""No-network tests for the historical, issue-specific PR benchmark."""
from __future__ import annotations

import importlib.util
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "benchmark_historical_prs.py"
SPEC = importlib.util.spec_from_file_location("historical_prs", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
BENCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BENCH)


def _manifest() -> dict[str, Any]:
    return json.loads(
        (ROOT / "benchmarks/historical_prs_v1.json").read_text(encoding="utf-8")
    )


def test_manifest_cites_real_pr_ids_with_issue_specific_labels() -> None:
    cases = BENCH.load_cases()
    assert len(cases) == 5
    assert sum(c["label"] == "introduced" for c in cases) == 2
    assert sum(c["label"] == "mitigated" for c in cases) == 3
    assert all(c["base_sha"] != c["head_sha"] for c in cases)
    assert all(c["evidence_urls"] for c in cases)


@pytest.mark.parametrize(("field", "value"), [
    ("id", "../bad"),
    ("repo", "../../other"),
    ("head_sha", "bad"),
    ("label", "bug-free"),
    ("target_paths", ["../secret"]),
    ("evidence_urls", ["http://example.net/made-up"]),
])
def test_manifest_rejects_untrusted_labels_and_paths(
    tmp_path: Path, field: str, value: Any,
) -> None:
    payload = _manifest()
    payload["cases"][0][field] = value
    path = tmp_path / "wrong.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError):
        BENCH.load_cases(path)


def test_duplicate_case_id_is_rejected(tmp_path: Path) -> None:
    payload = _manifest()
    payload["cases"][1]["id"] = payload["cases"][0]["id"]
    path = tmp_path / "duplicate.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        BENCH.load_cases(path)


class ReadOnlyAPI:
    def __init__(self, case: dict[str, Any]) -> None:
        self.case = case
        self.calls: list[tuple[str, str]] = []

    def request(self, method: str, path: str, *, body: Any = None) -> Any:
        self.calls.append((method, path))
        assert method == "GET"
        slug = f"repos/{self.case['repo']}/pulls/{self.case['pr']}"
        if path == slug:
            return SimpleNamespace(body={
                "merged": True,
                "head": {"sha": self.case["head_sha"]},
                "base": {"sha": self.case["base_sha"]},
            })
        if path.startswith(slug + "/files?"):
            return SimpleNamespace(body={"data": [
                {"filename": self.case["target_paths"][0], "status": "modified"}
            ]})
        raise AssertionError(f"unexpected path {path}")


def test_metadata_only_does_not_score_or_post() -> None:
    case = BENCH.load_cases()[0]
    api = ReadOnlyAPI(case)
    result = BENCH._case_result(api, case, workspace=None, fetch=False, provider=None)
    assert result["metadata_verified"] is True
    assert result["outcome"] == "not_evaluated"
    assert result["model_inference_invoked"] is False
    assert result["comments_posted"] == 0
    assert all(method == "GET" for method, _ in api.calls)


def test_pinned_historical_sha_must_match_verified_api() -> None:
    case = BENCH.load_cases()[0]
    modified = deepcopy(case)
    modified["head_sha"] = "a" * 40
    with pytest.raises(ValueError, match="drift"):
        BENCH._case_result(
            ReadOnlyAPI(case), modified, workspace=None, fetch=False, provider=None
        )


def test_non_related_historical_diff_refused() -> None:
    case = BENCH.load_cases()[0]
    other = deepcopy(case)
    other["target_paths"] = ["not/a/real/changed/file.py"]
    with pytest.raises(ValueError, match="target path"):
        BENCH._case_result(
            ReadOnlyAPI(case), other, workspace=None, fetch=False, provider=None
        )


def test_summary_separates_misses_abstentions_errors_and_no_model() -> None:
    records = [
        {"label": "introduced", "outcome": "no_matching_finding"},
        {"label": "introduced", "outcome": "provider_or_evidence_error"},
        {"label": "mitigated", "outcome": "unsupported_or_abstained"},
        {"label": "mitigated", "outcome": "not_evaluated"},
    ]
    summary = BENCH.summarize(records)
    assert summary["historical_positive_missed_or_abstained"] == 1
    assert summary["outcomes"]["provider_or_evidence_error"] == 1
    assert summary["review_runs_with_result"] == 1
    assert summary["general_precision"] is None
    assert summary["general_recall"] is None
