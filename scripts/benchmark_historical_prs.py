"""Historical PR issue-family benchmark for AutoFix OS.

Only public PR metadata, diffs, and Git snapshots are read. No public PR code
is executed or imported. Labels are manually curated from linked maintainer
reports and fixes, and describe one issue family, not global PR correctness.
The local-model option never publishes comments.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from autofix_os.github.api import GhApiClient
from autofix_os.github.cross_file_review import _trusted_checkout, model_review
from autofix_os.github.pr_review import _items, _slug
from autofix_os.github.runner import SubprocessRunner
from autofix_os.llm.openai_compat import OpenAICompatibleProvider

_SHA = re.compile(r"^[0-9a-f]{40}$")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,95}$")
_LABELS = {"introduced", "mitigated"}
_MANIFEST = Path(__file__).resolve().parents[1] / "benchmarks/historical_prs_v1.json"


def load_cases(path: Path = _MANIFEST) -> list[dict[str, Any]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or doc.get("schema_version") != 1:
        raise ValueError("unsupported or absent benchmark schema")
    cases = doc.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("empty benchmark manifest")
    used_ids: set[str] = set()
    for entry in cases:
        if not isinstance(entry, dict):
            raise ValueError("benchmark case must be an object")
        identifier = entry.get("id")
        if not isinstance(identifier, str) or not _ID.fullmatch(identifier):
            raise ValueError("invalid benchmark case ID")
        if identifier in used_ids:
            raise ValueError("duplicate benchmark case ID")
        used_ids.add(identifier)
        _slug(entry.get("repo", ""), entry.get("pr", 0))
        if entry.get("label") not in _LABELS:
            raise ValueError("unsupported or missing issue-specific label")
        if not isinstance(entry.get("family"), str) or not entry["family"]:
            raise ValueError("issue family is required")
        if not all(
            isinstance(entry.get(key), str) and _SHA.fullmatch(entry[key])
            for key in ("base_sha", "head_sha")
        ):
            raise ValueError("cases must pin both full commit SHAs")
        paths = entry.get("target_paths")
        if not isinstance(paths, list) or not paths or any(
            not isinstance(item, str) or not item or item.startswith("/")
            or ".." in item.split("/") or "\\" in item for item in paths
        ):
            raise ValueError("target source paths must be safe relative paths")
        links = entry.get("evidence_urls")
        if not isinstance(links, list) or not links or any(
            not isinstance(url, str)
            or urlsplit(url).scheme != "https"
            or urlsplit(url).hostname != "github.com"
            or not urlsplit(url).path.startswith("/")
            for url in links
        ):
            raise ValueError("public GitHub evidence link required")
        if not isinstance(entry.get("ground_truth"), str) or len(entry["ground_truth"]) < 20:
            raise ValueError("benchmark label must explain its narrow ground truth")
    return cases


def _git(args: list[str], *, timeout: int = 100) -> None:
    outcome = subprocess.run(
        ["git", "-c", "core.hooksPath=NUL", *args],
        capture_output=True,
        check=False,
        timeout=timeout,
        shell=False,
    )
    if outcome.returncode:
        raise RuntimeError(f"trusted Git preparation failed (exit {outcome.returncode})")


def _checkout(
    *,
    case: dict[str, Any],
    workspace: Path,
    fetch: bool,
) -> Path:
    destination = workspace / case["id"]
    gitdir = destination / ".git"
    if not gitdir.exists():
        if not fetch:
            raise FileNotFoundError(
                "exact-base checkout missing; use --fetch-public-bases explicitly"
            )
        destination.mkdir(parents=True, exist_ok=True)
        _git(["init", "--quiet", str(destination)])
        _git(["-C", str(destination), "remote", "add", "origin",
              f"https://github.com/{case['repo']}.git"])
        _git(["-C", str(destination), "fetch", "--quiet", "--depth", "1",
              "origin", case["base_sha"]])
        _git(["-C", str(destination), "checkout", "--quiet", "--detach", "FETCH_HEAD"])
    return _trusted_checkout(destination, case["base_sha"])


def _case_result(
    client: GhApiClient,
    case: dict[str, Any],
    *,
    workspace: Path | None,
    fetch: bool,
    provider: OpenAICompatibleProvider | None,
) -> dict[str, Any]:
    start = time.monotonic()
    repo = case["repo"]
    number = case["pr"]
    slug = _slug(repo, number)
    metadata = client.request("GET", slug).body
    head = metadata.get("head") if isinstance(metadata.get("head"), dict) else {}
    base = metadata.get("base") if isinstance(metadata.get("base"), dict) else {}
    if metadata.get("merged") is not True:
        raise ValueError("historical benchmark requires a merged PR")
    if head.get("sha") != case["head_sha"] or base.get("sha") != case["base_sha"]:
        raise ValueError("historical PR SHA drift; benchmark snapshot invalid")

    files = _items(client, f"{slug}/files", cap=300)
    touched = {f.get("filename") for f in files if isinstance(f.get("filename"), str)}
    if not touched.intersection(case["target_paths"]):
        raise ValueError("curated target path is not in the actual PR diff")

    result: dict[str, Any] = {
        "id": case["id"],
        "repo": repo,
        "pr": number,
        "label": case["label"],
        "issue_family": case["family"],
        "evidence_urls": case["evidence_urls"],
        "target_paths": case["target_paths"],
        "changed_file_count": len(files),
        "metadata_verified": True,
        "model_status": "not_run",
        "model_inference_invoked": False,
        "outcome": "not_evaluated",
        "verified_candidates": 0,
        "targeted_candidates": 0,
        "comments_posted": 0,
    }
    if workspace is None:
        result["elapsed_seconds"] = round(time.monotonic() - start, 2)
        return result

    root = _checkout(case=case, workspace=workspace, fetch=fetch)
    if provider is None:
        # An exact-base checkout is validated but a model cannot be assessed
        # without an explicit user-selected local-only model.
        result["model_status"] = "not_run"
        result["outcome"] = "not_evaluated"
    else:
        try:
            report = model_review(
                client, repo, number, context_root=root, provider=provider,
                historical_mode=True,
            )
            result["model_status"] = report.model_status
            result["model_inference_invoked"] = report.model_status not in {
                "not_requested", "insufficient_cross_file_evidence", "context_budget_exceeded"
            }
            result["verified_candidates"] = len(report.candidates)
            matched = [
                candidate for candidate in report.candidates
                if candidate.path in case["target_paths"]
            ]
            result["targeted_candidates"] = len(matched)
            if report.model_status in {
                "insufficient_cross_file_evidence", "context_budget_exceeded"
            }:
                result["outcome"] = "unsupported_or_abstained"
            elif matched:
                # A static-contract finding in a named file has not yet been
                # manually adjudicated to THIS issue family.
                result["outcome"] = "requires_issue_specific_adjudication"
            elif report.candidates:
                result["outcome"] = "other_verified_issue_not_adjudicated"
            else:
                result["outcome"] = "no_matching_finding"
        except Exception as exc:
            # Model errors are NOT scored as clean reviews.
            result["model_status"] = "failed_closed"
            result["outcome"] = "provider_or_evidence_error"
            result["error_type"] = type(exc).__name__
    result["elapsed_seconds"] = round(time.monotonic() - start, 2)
    return result


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    labels = {"introduced": 0, "mitigated": 0}
    counts: dict[str, int] = {}
    for row in results:
        labels[row["label"]] += 1
        counts[row["outcome"]] = counts.get(row["outcome"], 0) + 1

    evaluated = sum(
        row["outcome"] in {
            "no_matching_finding",
            "requires_issue_specific_adjudication",
            "other_verified_issue_not_adjudicated",
        }
        for row in results
    )
    # These conservative metrics never imply that a mitigation PR is
    # globally bug-free, or that an unadjudicated candidate is a true bug.
    positive_misses = sum(
        row["label"] == "introduced"
        and row["outcome"] in {"no_matching_finding", "unsupported_or_abstained"}
        for row in results
    )
    return {
        "cases": len(results),
        "issue_specific_labels": labels,
        "outcomes": counts,
        "review_runs_with_result": evaluated,
        "model_inference_invocations": sum(
            row.get("model_inference_invoked") is True for row in results
        ),
        "mitigation_controls_not_evaluable": sum(
            row["label"] == "mitigated"
            and row["outcome"] in {"unsupported_or_abstained", "not_evaluated"}
            for row in results
        ),
        "historical_positive_missed_or_abstained": positive_misses,
        "issue_family_true_positives_adjudicated": 0,
        "general_precision": None,
        "general_recall": None,
        "unadjudicated_claims_never_scored_as_true_positives": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=_MANIFEST)
    parser.add_argument("--workspace", type=Path,
                        help="isolated cache for clean historical PR base checkouts")
    parser.add_argument("--fetch-public-bases", action="store_true")
    parser.add_argument("--local-ollama-model",
                        help="explicit localhost-only inference; never publishes")
    parser.add_argument("--case", action="append", dest="selected",
                        help="one case ID (repeat to select several)")
    parser.add_argument("--output", type=Path,
                        help="optional JSON output path; never writes into public checkouts")
    options = parser.parse_args()
    if options.fetch_public_bases and options.workspace is None:
        parser.error("--fetch-public-bases requires --workspace")
    if options.local_ollama_model and options.workspace is None:
        parser.error("--local-ollama-model requires --workspace")
    cases = load_cases(options.manifest)
    if options.selected:
        unknown = set(options.selected) - {row["id"] for row in cases}
        if unknown:
            parser.error(f"unknown case ID(s): {sorted(unknown)}")
        cases = [row for row in cases if row["id"] in options.selected]

    model = None
    if options.local_ollama_model:
        model = OpenAICompatibleProvider(
            provider_name="ollama",
            model=options.local_ollama_model,
            base_url="http://127.0.0.1:11434/v1",
            api_key=None,
            data_sharing_consent=True,
            timeout_seconds=45,
            max_output_tokens=1200,
            token_budget=4000,
            max_retries=0,
        )

    client = GhApiClient(SubprocessRunner())
    records: list[dict[str, Any]] = []
    for case in cases:
        try:
            record = _case_result(
                client, case,
                workspace=options.workspace,
                fetch=options.fetch_public_bases,
                provider=model,
            )
        except Exception as exc:
            record = {
                "id": case["id"], "label": case["label"],
                "repo": case["repo"], "pr": case["pr"],
                "issue_family": case["family"], "outcome": "not_evaluated",
                "error_type": type(exc).__name__,
                "metadata_verified": False, "comments_posted": 0,
            }
        records.append(record)
        print(
            f"{record['id']}: {record['outcome']} "
            f"({record.get('model_status', 'not_run')})",
            flush=True,
        )

    output = {
        "schema_version": 1,
        "method": (
            "Pinned public merged PRs with curated issue-family labels; "
            "exact-base clean Git checkout and optional local Ollama review. "
            "No PR code execution or GitHub writes."
        ),
        "model": options.local_ollama_model or None,
        "results": records,
        "summary": summarize(records),
    }
    encoded = json.dumps(output, indent=2, sort_keys=True) + "\n"
    if options.output:
        options.output.parent.mkdir(parents=True, exist_ok=True)
        options.output.write_text(encoded, encoding="utf-8")
    print(encoded, flush=True)


if __name__ == "__main__":
    main()
