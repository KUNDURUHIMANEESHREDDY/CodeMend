"""Regression tests for exact-source review and transparent coverage."""

from __future__ import annotations

import difflib
import subprocess
from pathlib import Path

from autofix_os.github.pr_review import inspect_patch, review_pull_request
from autofix_os.github.review_sarif import review_report_to_sarif
from autofix_os.review_local import review_local_diff
from tests.unit.test_pr_review import REPOSITORY, FakeAPI, Response


def patch_for(source: str) -> str:
    diff = list(difflib.unified_diff([], source.splitlines(keepends=True)))
    return "".join(diff[2:])


def test_multiline_ast_rules_anchor_exact_added_lines() -> None:
    source = (
        "async def handle(\n"
        "    value, *, cache={},\n"
        "):\n"
        "    try:\n"
        "        return {'timeout': 1,\n"
        "                'timeout': 2}\n"
        "    except:\n"
        "        return None\n"
    )
    findings = inspect_patch("app.py", patch_for(source), file_source=source)
    assert {(f.rule_id, f.line) for f in findings} == {
        ("python-mutable-default", 2),
        ("python-duplicate-dict-key", 6),
        ("python-bare-except", 7),
    }


def test_negative_controls_and_preexisting_issue() -> None:
    base = "def cache(items=[]):\n    return items\n"
    head = base + (
        'EXAMPLE = """\ndef example(cache={}):\n    except:\n"""\n'
        "def safe(items=None):\n    return {'a': 1, 'b': 2}\n"
    )
    diff = list(difflib.unified_diff(base.splitlines(True), head.splitlines(True)))
    assert inspect_patch("app.py", "".join(diff[2:]), file_source=head) == []


def test_github_review_and_sarif_use_new_rules_and_cap() -> None:
    source = "def cache(items=[]):\n    return {'x': 1, 'x': 2}\n"
    api = FakeAPI(files=[{"filename": "app.py", "patch": patch_for(source)}])
    report = review_pull_request(api, REPOSITORY, 12, max_findings=1)
    assert len(report.findings) == 1
    assert report.omitted_findings == 1
    assert report.as_dict()["status"] == "partial_review"
    assert "1 additional distinct" in report.walkthrough
    run = review_report_to_sarif(report)["runs"][0]
    assert run["properties"]["omittedFindings"] == 1
    assert run["results"][0]["ruleId"] == "python-mutable-default"
    assert all(method == "GET" for method, _, _ in api.calls)


def test_missing_source_does_not_fall_back_to_line_heuristics() -> None:
    class NoSource(FakeAPI):
        def request(self, method, path, *, body=None):
            if "/contents/" in path:
                return Response({"encoding": "none"})
            return super().request(method, path, body=body)

    api = NoSource(files=[{"filename": "app.py", "patch": patch_for("def f(x=[]): pass\n")}])
    report = review_pull_request(api, REPOSITORY, 12)
    assert report.incomplete_files == ["app.py"]
    assert not report.findings


def test_real_git_repository_and_actual_regression(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-C", str(tmp_path), "-c", "user.name=test",
             "-c", "user.email=test@example.invalid", *args],
            check=True, capture_output=True,
        )

    git("init", "-q")
    source = tmp_path / "cache.py"
    source.write_text(
        "def append(value, items=None):\n    if items is None:\n"
        "        items = []\n    items.append(value)\n    return items\n",
        encoding="utf-8",
    )
    git("add", ".")
    git("commit", "-qm", "base")
    probe = "import cache; cache.append(1); assert cache.append(2) == [2]"
    import sys

    assert subprocess.run([sys.executable, "-B", "-c", probe], cwd=tmp_path).returncode == 0
    source.write_text(
        "def append(value, items=[]):\n    items.append(value)\n    return items\n",
        encoding="utf-8",
    )
    # This code is a trusted, synthetic test fixture created above; the
    # reviewer itself only parses source and does not execute repository code.
    assert subprocess.run([sys.executable, "-B", "-c", probe], cwd=tmp_path).returncode != 0
    report = review_local_diff(tmp_path)
    assert [(f.rule_id, f.line) for f in report.findings] == [
        ("python-mutable-default", 1),
    ]
    assert not report.incomplete_files


def test_invalid_local_python_is_incomplete(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    source = tmp_path / "bad.py"
    source.write_text("pass\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "-c", "user.name=test",
         "-c", "user.email=test@example.invalid", "commit", "-qm", "base"], check=True,
    )
    source.write_text("def broken(\n", encoding="utf-8")
    report = review_local_diff(tmp_path)
    assert report.incomplete_files == ["bad.py"]
    assert not report.findings
