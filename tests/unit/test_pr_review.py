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
            assert body is not None
            self.comments.append({"body": body["body"]})
            return Response({"id": len(self.comments)}, status=201)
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


def test_publish_posts_only_verified_added_line_positions() -> None:
    api = FakeAPI()
    report = review_pull_request(api, REPOSITORY, 12, publish=True)
    assert report.posted == 2
    posts = [body for method, _, body in api.calls if method == "POST"]
    assert [(p["path"], p["line"], p["side"], p["commit_id"]) for p in posts] == [
        ("app.py", 4, "RIGHT", SHA),
        ("app.py", 5, "RIGHT", SHA),
    ]
    assert all("<!-- repofix-review:v1:" in p["body"] for p in posts)


def test_duplicate_comments_are_skipped_on_repeated_run() -> None:
    api = FakeAPI()
    review_pull_request(api, REPOSITORY, 12, publish=True)
    second = review_pull_request(api, REPOSITORY, 12, publish=True)
    assert second.posted == 0
    assert second.previously_posted == 2
    assert len([x for x in api.calls if x[0] == "POST"]) == 2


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


def test_exact_head_python_source_and_patch_lines_must_match() -> None:
    patch = "@@ -0,0 +1 @@\n+eval(untrusted)\n"
    with pytest.raises(ValueError, match="does not match"):
        inspect_patch("app.py", patch, file_source="eval(safe_constant)\n")
