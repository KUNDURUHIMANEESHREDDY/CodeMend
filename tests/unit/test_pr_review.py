"""Offline contract tests for conservative GitHub diff reviews."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any

import pytest

from autofix_os.github.api import GitHubAPIError
from autofix_os.github.pr_review import _added_lines, inspect_patch, review_pull_request

REPOSITORY = "example/demo"
PR_PATH = "repos/example/demo/pulls/12"
SHA = "a" * 40
PATCH = """@@ -3,5 +3,7 @@ def handler():
 context
-old()
+eval(user_input)
+subprocess.run(cmd, shell=True)
 context
@@ -21,1 +23,2 @@
-old2()
+safe()
+other()
"""


@dataclass
class Response:
    body: dict[str, Any]
    status: int = 200


class FakeAPI:
    def __init__(
        self,
        *,
        files: list[dict[str, Any]] | None = None,
        comments: list[dict[str, Any]] | None = None,
    ) -> None:
        self.files = files if files is not None else [
            {"filename": "app.py", "status": "modified", "patch": PATCH}
        ]
        self.comments = comments if comments is not None else []
        self.calls: list[tuple[str, str, Any]] = []
        self.head = SHA
        self.change_head_after: int | None = None
        self.pr_gets = 0
        self.check_runs: list[dict[str, Any]] = []

    def request(
        self, method: str, path: str, *, body: dict[str, Any] | None = None
    ) -> Response:
        self.calls.append((method, path, body))
        if path == PR_PATH:
            self.pr_gets += 1
            if self.change_head_after is not None and self.pr_gets > self.change_head_after:
                self.head = "b" * 40
            return Response({"state": "open", "head": {"sha": self.head}, "changed_files": len(self.files)})
        if path.startswith(PR_PATH + "/files?"):
            page = int(path.split("&page=")[1])
            return Response({"data": self.files[(page - 1) * 100 : page * 100]})
        if path.startswith(PR_PATH + "/comments?"):
            page = int(path.split("&page=")[1])
            return Response({"data": self.comments[(page - 1) * 100 : page * 100]})
        if path.startswith("repos/example/demo/contents/"):
            requested = path.split("/contents/", 1)[1].split("?ref=", 1)[0]
            file = next(file for file in self.files if file.get("filename") == requested)
            added = _added_lines(file["patch"])
            source_lines = ["pass"] * max(line for line, _ in added)
            for line, text in added:
                source_lines[line - 1] = text
            source = "\n".join(source_lines) + "\n"
            return Response({
                "encoding": "base64",
                "content": base64.b64encode(source.encode("utf-8")).decode("ascii"),
            })
        if method == "POST" and path == PR_PATH + "/comments":
            raise AssertionError("inline comments must be batched into one review")
        if method == "POST" and path == PR_PATH + "/reviews":
            assert body is not None
            for comment in body["comments"]:
                self.comments.append({
                    "id": len(self.comments) + 1,
                    "path": comment["path"],
                    "body": comment["body"],
                })
            return Response({"id": 4242}, status=201)
        if method == "PATCH" and path.startswith("repos/example/demo/pulls/comments/"):
            assert body is not None
            cid = int(path.rsplit("/", 1)[1])
            comment = next(c for c in self.comments if c.get("id") == cid)
            comment["body"] = body["body"]
            return Response({"id": cid})
        if method == "POST" and path == "repos/example/demo/check-runs":
            assert body is not None
            self.check_runs.append(body)
            return Response({"id": 99}, status=201)
        raise AssertionError(f"unexpected {method} {path}")


def test_right_side_positions_across_multiple_hunks_and_deletions() -> None:
    assert _added_lines(PATCH) == [
        (4, "eval(user_input)"),
        (5, "subprocess.run(cmd, shell=True)"),
        (23, "safe()"),
        (24, "other()"),
    ]


def test_patch_review_flags_only_added_heuristics_and_never_calls_eval() -> None:
    matches = inspect_patch("app.py", PATCH)
    assert [(m.rule_id, m.line) for m in matches] == [
        ("python-eval", 4),
        ("python-shell", 5),
    ]
    assert all("potential" in m.comment_body.lower() for m in matches)
    assert "user_input" not in matches[0].comment_body


def test_a_context_line_or_removed_code_is_not_falsely_anchored() -> None:
    text = "@@ -1,3 +1,3 @@\n-eval(secret)\n context\n+safe()\n"
    assert inspect_patch("app.py", text) == []


def test_comments_and_unsupported_file_types_are_not_reviewed() -> None:
    patch = "@@ -0,0 +1,2 @@\n+# eval(untrusted)\n+print('ok')\n"
    assert inspect_patch("app.py", patch) == []
    assert inspect_patch("data.json", PATCH) == []


def test_preview_only_makes_no_writes() -> None:
    api = FakeAPI()
    report = review_pull_request(api, REPOSITORY, 12)
    assert len(report.findings) == 2
    assert report.posted == 0
    assert not any(method == "POST" for method, _, _ in api.calls)
    assert report.as_dict()["status"] == "limited_review"


def test_publish_posts_one_batched_review_and_neutral_check_run() -> None:
    api = FakeAPI()
    report = review_pull_request(api, REPOSITORY, 12, publish=True)
    assert report.posted == 2
    assert report.review_posted is True
    assert report.check_run_posted is True
    posts = [(method, path, body) for method, path, body in api.calls if method == "POST"]
    # Exactly one batched review and one check run — never per-comment POSTs.
    assert [path for _, path, _ in posts] == [
        PR_PATH + "/reviews",
        "repos/example/demo/check-runs",
    ]
    review_body = posts[0][2]
    assert review_body["event"] == "COMMENT"
    assert review_body["commit_id"] == SHA
    assert "<!-- repofix-review:v1:walkthrough -->" in review_body["body"]
    assert [c["path"] for c in review_body["comments"]] == ["app.py", "app.py"]
    assert [(c["path"], c["line"], c["side"]) for c in review_body["comments"]] == [
        ("app.py", 4, "RIGHT"),
        ("app.py", 5, "RIGHT"),
    ]
    assert all("<!-- repofix-review:v1:" in c["body"] for c in review_body["comments"])
    check_body = posts[1][2]
    assert check_body["name"] == "codemend/review"
    assert check_body["conclusion"] == "neutral"
    assert check_body["head_sha"] == SHA


def test_severity_floor_filters_findings() -> None:
    api = FakeAPI()
    report = review_pull_request(api, REPOSITORY, 12, severity_floor="high")
    assert report.findings == []
    assert report.as_dict()["potential_findings"] == []


def test_block_on_marks_check_run_failure_only_when_configured() -> None:
    api = FakeAPI()
    review_pull_request(api, REPOSITORY, 12, publish=True, block_on="medium")
    posts = [(method, path, body) for method, path, body in api.calls if method == "POST"]
    check_body = posts[1][2]
    assert check_body["conclusion"] == "failure"


def test_walkthrough_disabled_posts_compact_body() -> None:
    api = FakeAPI()
    report = review_pull_request(api, REPOSITORY, 12, publish=True, walkthrough=False)
    assert "| File |" not in report.walkthrough
    assert "potential finding(s)" in report.walkthrough
    posts = [(method, path, body) for method, path, body in api.calls if method == "POST"]
    assert "| File |" not in posts[0][2]["body"]
    assert "<!-- repofix-review:v1:walkthrough -->" in posts[0][2]["body"]


def test_walkthrough_lists_changed_files_and_discloses_coverage() -> None:
    api = FakeAPI(files=[
        {"filename": "app.py", "status": "modified", "patch": PATCH,
         "additions": 4, "deletions": 1, "changes": 5},
        {"filename": "image.png", "status": "modified"},
    ])
    report = review_pull_request(api, REPOSITORY, 12)
    assert "`app.py`" in report.walkthrough
    assert "1 file(s) could not be reviewed" in report.walkthrough
    assert "advisory" in report.walkthrough.lower()
    assert report.as_dict()["walkthrough"] == report.walkthrough


def test_duplicate_comments_are_skipped_on_repeated_run() -> None:
    api = FakeAPI()
    review_pull_request(api, REPOSITORY, 12, publish=True)
    second = review_pull_request(api, REPOSITORY, 12, publish=True)
    assert second.posted == 0
    assert second.review_posted is False
    assert second.previously_posted == 2
    # First run: one batched review + one check run. Re-run posts nothing at all.
    assert len([x for x in api.calls if x[0] == "POST"]) == 2


def test_new_head_resolves_findings_that_no_longer_apply() -> None:
    api = FakeAPI()
    review_pull_request(api, REPOSITORY, 12, publish=True)
    # A new commit fixes both findings, so the old inline comments are stale.
    api.head = "b" * 40
    api.files = [{
        "filename": "app.py",
        "status": "modified",
        "patch": "@@ -3,2 +3,2 @@\n context\n-safe()\n+pass\n",
    }]
    second = review_pull_request(api, REPOSITORY, 12, publish=True)
    assert second.posted == 0
    assert second.review_posted is False
    assert second.resolved == 2
    patches = [(method, path, body) for method, path, body in api.calls if method == "PATCH"]
    assert len(patches) == 2
    for _, path, body in patches:
        assert path.startswith("repos/example/demo/pulls/comments/")
        assert "Resolved" in body["body"]
        assert "<!-- repofix-review:v1:" in body["body"]
    assert all("Resolved" in c["body"] for c in api.comments)
    assert all("<!-- repofix-review:v1:" in c["body"] for c in api.comments)


def test_incomplete_file_never_resolves_existing_findings() -> None:
    api = FakeAPI()
    review_pull_request(api, REPOSITORY, 12, publish=True)
    api.head = "b" * 40
    api.files = [{"filename": "app.py", "status": "modified"}]
    second = review_pull_request(api, REPOSITORY, 12, publish=True)
    assert second.resolved == 0
    assert not any(method == "PATCH" for method, _, _ in api.calls)


def test_severity_floor_does_not_resolve_filtered_findings() -> None:
    api = FakeAPI()
    review_pull_request(api, REPOSITORY, 12, publish=True)
    second = review_pull_request(api, REPOSITORY, 12, publish=True, severity_floor="high")
    assert second.findings == []
    assert second.resolved == 0
    assert not any(method == "PATCH" for method, _, _ in api.calls)


def test_stale_head_refuses_to_publish_any_comments() -> None:
    api = FakeAPI()
    api.change_head_after = 1
    with pytest.raises(GitHubAPIError, match="head changed"):
        review_pull_request(api, REPOSITORY, 12, publish=True)
    assert all(m != "POST" for m, _, _ in api.calls)


def test_missing_patch_is_reported_as_partial_not_a_clean_review() -> None:
    api = FakeAPI(files=[{"filename": "binary.dat", "status": "modified"}])
    result = review_pull_request(api, REPOSITORY, 12)
    assert result.as_dict()["status"] == "partial_review"
    assert result.incomplete_files == ["binary.dat"]
    assert not result.findings


def test_invalid_repo_and_number_fail_before_request() -> None:
    api = FakeAPI()
    with pytest.raises(ValueError):
        review_pull_request(api, "../../other", 12)
    with pytest.raises(ValueError):
        review_pull_request(api, REPOSITORY, 0)
    assert not api.calls


def test_github_pagination_limit_fails_closed() -> None:
    api = FakeAPI(comments=[{"body": "old review"} for _ in range(1000)])
    with pytest.raises(GitHubAPIError, match="pagination limit"):
        review_pull_request(api, REPOSITORY, 12, publish=True)
    assert not any(m == "POST" for m, _, _ in api.calls)


def test_partial_coverage_does_not_prevent_supported_line_review() -> None:
    api = FakeAPI(files=[
        {"filename": "app.py", "status": "modified", "patch": PATCH},
        {"filename": "image.png", "status": "modified"},
    ])
    result = review_pull_request(api, REPOSITORY, 12)
    assert len(result.findings) == 2
    assert result.incomplete_files == ["image.png"]


def test_duplicate_rules_on_same_text_are_collapsed() -> None:
    api = FakeAPI(files=[{"filename": "app.py", "status": "modified", "patch": (
        "@@ -0,0 +1,2 @@\n+eval(user_input)\n+eval(user_input)\n"
    )}])
    result = review_pull_request(api, REPOSITORY, 12)
    assert len(result.findings) == 1


def test_comment_does_not_leak_newly_added_source_text() -> None:
    secret_placeholder = "private_value_that_should_not_be_in_review_output"
    patch = "@@ -0,0 +1 @@\n+eval(" + secret_placeholder + ")\n"
    finding = inspect_patch("app.py", patch)[0]
    assert secret_placeholder not in finding.comment_body
    assert secret_placeholder not in finding.title


def test_renamed_file_uses_new_filename_and_right_line() -> None:
    api = FakeAPI(files=[{"filename": "new.py", "status": "renamed", "patch": PATCH}])
    report = review_pull_request(api, REPOSITORY, 12, publish=True)
    assert report.posted == 2
    assert all(f.path == "new.py" for f in report.findings)



def test_python_quoted_fixtures_and_rule_descriptions_are_not_findings() -> None:
    patch = (
        "@@ -0,0 +1,4 @@\n"
        '+sample = "eval(user_input)"\n'
        '+description = "A line that contains shell=True is suspicious"\n'
        '+print("eval(x) is only a string")\n'
        "+eval(untrusted_input)\n"
    )
    matches = inspect_patch("app.py", patch)
    assert [(m.rule_id, m.line) for m in matches] == [("python-eval", 4)]


def test_js_direct_eval_is_detected_without_flagging_quoted_text() -> None:
    patch = (
        "@@ -0,0 +1,3 @@\n"
        '+const note = "eval(data)";\n'
        "+const result = eval(data);\n"
        "+eval(userInput);\n"
    )
    matches = inspect_patch("app.js", patch)
    assert [(m.rule_id, m.line) for m in matches] == [
        ("javascript-eval", 2),
        ("javascript-eval", 3),
    ]



def test_exact_head_python_ast_excludes_multiline_quoted_test_fixture() -> None:
    source = 'PATCH = """\neval(untrusted)\nsubprocess.run(cmd, shell=True)\n"""\n'
    patch = (
        "@@ -0,0 +1,4 @@\n"
        '+PATCH = """\n'
        "+eval(untrusted)\n"
        "+subprocess.run(cmd, shell=True)\n"
        '+"""\n'
    )
    assert inspect_patch("fixture.py", patch, file_source=source) == []


def test_utf8_bom_source_is_parsed_and_flags_calls() -> None:
    source = '\ufeff"""fixture module"""\nresult = eval(user_input)\n'
    patch = "@@ -0,0 +1,2 @@\n+\ufeff\"\"\"fixture module\"\"\"\n+result = eval(user_input)\n"
    findings = inspect_patch("bom.py", patch, file_source=source)
    assert [(f.rule_id, f.line) for f in findings] == [("python-eval", 2)]


def test_exact_head_python_source_and_patch_lines_must_match() -> None:
    patch = "@@ -0,0 +1 @@\n+eval(untrusted)\n"
    with pytest.raises(ValueError, match="does not match"):
        inspect_patch("app.py", patch, file_source="eval(safe_constant)\n")


def test_check_run_failure_after_review_is_recorded_not_raised() -> None:
    class CheckFailingAPI(FakeAPI):
        def request(self, method, path, *, body=None):
            if method == "POST" and path == "repos/example/demo/check-runs":
                from autofix_os.github.api import GitHubAPIError as _Err

                raise _Err("You must authenticate via a GitHub App.")
            return super().request(method, path, body=body)

    api = CheckFailingAPI()
    report = review_pull_request(api, REPOSITORY, 12, publish=True)
    # The review was posted; the check run could not be (e.g. personal OAuth
    # tokens cannot create check runs) and is reported, not hidden or raised.
    assert report.review_posted is True
    assert report.check_run_posted is False
    assert report.check_run_error is not None
    assert "GitHub App" in report.check_run_error
    assert any(path == PR_PATH + "/reviews" for method, path, _ in api.calls)
    assert report.as_dict()["check_run_error"]



def test_sarif_rendering_of_report() -> None:
    from autofix_os.github.review_sarif import review_report_to_sarif

    api = FakeAPI()
    report = review_pull_request(api, REPOSITORY, 12)
    sarif = review_report_to_sarif(report)
    assert sarif["version"] == "2.1.0"
    run = sarif["runs"][0]
    assert run["tool"]["driver"]["name"] == "CodeMend advisory review"
    assert {rule["id"] for rule in run["tool"]["driver"]["rules"]} >= {
        "python-eval",
        "python-shell",
        "javascript-eval",
    }
    assert len(run["results"]) == len(report.findings)
    assert run["results"][0]["ruleId"] in {"python-eval", "python-shell", "javascript-eval"}
    assert run["results"][0]["locations"][0]["physicalLocation"]["region"]["startLine"] == 4
    assert run["properties"]["headSha"] == SHA


def test_python_ast_flags_broader_security_and_bug_patterns() -> None:
    patch = (
        "@@ -0,0 +1,10 @@\n"
        "+exec(code)\n"
        "+data = pickle.loads(payload)\n"
        "+settings = yaml.load(blob)\n"
        "+session.get(url, verify=False)\n"
        "+name = tempfile.mktemp()\n"
        "+def handler(items=[]):\n"
        "+    os.system(cmd)\n"
        "+import yaml\n"
        "+safe = yaml.load(blob, Loader=yaml.SafeLoader)\n"
        "+relaxed = yaml.unsafe_load(blob)\n"
    )
    matches = inspect_patch("app.py", patch)
    assert [(m.rule_id, m.line) for m in matches] == [
        ("python-exec", 1),
        ("python-pickle", 2),
        ("python-yaml-load", 3),
        ("python-tls-verify", 4),
        ("python-temp-mktemp", 5),
        ("python-mutable-default", 6),
        ("python-shell", 7),
        ("python-yaml-load", 10),
    ]


def test_python_alias_resolution_uses_exact_head_ast() -> None:
    source = (
        "import subprocess as sp\n"
        "from pickle import loads as unpickle\n"
        "\n"
        "def handler(cmd, payload):\n"
        "    data = unpickle(payload)\n"
        "    return sp.run(cmd, shell=True)\n"
    )
    patch = (
        "@@ -1,6 +1,6 @@\n"
        " import subprocess as sp\n"
        " from pickle import loads as unpickle\n"
        " \n"
        " def handler(cmd, payload):\n"
        "+    data = unpickle(payload)\n"
        "+    return sp.run(cmd, shell=True)\n"
    )
    findings = inspect_patch("app.py", patch, file_source=source)
    assert [(f.rule_id, f.line) for f in findings] == [
        ("python-pickle", 5),
        ("python-shell", 6),
    ]


def test_python_rule_severities_are_distinct_and_filterable() -> None:
    patch = (
        "@@ -0,0 +1,4 @@\n"
        "+data = pickle.loads(payload)\n"
        "+exec(code)\n"
        "+def handler(items=[]):\n"
        "+    return items\n"
    )
    findings = inspect_patch("app.py", patch)
    assert {f.rule_id: f.severity for f in findings} == {
        "python-pickle": "high",
        "python-exec": "medium",
        "python-mutable-default": "low",
    }
    from autofix_os.github.pr_review import apply_severity_floor

    assert [f.rule_id for f in apply_severity_floor(findings, "medium")] == [
        "python-pickle",
        "python-exec",
    ]


def test_quoted_new_python_rule_text_is_not_flagged() -> None:
    patch = (
        "@@ -0,0 +1,5 @@\n"
        '+note = "exec(code) pickle.loads(x) yaml.load(x)"\n'
        '+text = "os.system(cmd) verify=False"\n'
        "+print('tempfile.mktemp() is unsafe')\n"
        "+def safe_handler(items=None):\n"
        "+    return items\n"
    )
    assert inspect_patch("app.py", patch) == []


def test_js_broader_direct_heuristics_flag_only_added_code() -> None:
    patch = (
        "@@ -0,0 +1,9 @@\n"
        "+const make = new Function('return ' + code);\n"
        "+execSync(userCommand);\n"
        "+child_process.exec(cmd);\n"
        "+const opts = { rejectUnauthorized: false };\n"
        "+process.env.NODE_TLS_REJECT_UNAUTHORIZED = '0';\n"
        "+element.innerHTML = userHtml;\n"
        "+document.write(data);\n"
        "+// new Function('ignored')\n"
        "+const note = '.innerHTML = value';\n"
    )
    matches = inspect_patch("web/app.ts", patch)
    assert [(m.rule_id, m.line) for m in matches] == [
        ("javascript-new-function", 1),
        ("javascript-child-process", 2),
        ("javascript-child-process", 3),
        ("javascript-tls-verify", 4),
        ("javascript-tls-verify", 5),
        ("javascript-innerhtml", 6),
        ("javascript-innerhtml", 7),
    ]


def test_review_fetches_source_for_python_pickle_rule() -> None:
    api = FakeAPI(files=[{
        "filename": "app.py",
        "status": "modified",
        "patch": (
            "@@ -0,0 +1,2 @@\n"
            "+import pickle\n"
            "+data = pickle.loads(payload)\n"
        ),
    }])
    report = review_pull_request(api, REPOSITORY, 12)
    assert [(f.rule_id, f.line) for f in report.findings] == [
        ("python-pickle", 2),
    ]
    assert any("/contents/app.py" in path for _, path, _ in api.calls)
