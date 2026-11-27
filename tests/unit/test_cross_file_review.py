"""Offline evidence-contract tests for KALDRAX and opt-in cross-file review."""

from __future__ import annotations

import base64
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from autofix_os.github.api import GitHubAPIError
from autofix_os.github.cross_file_review import (
    CrossFileIssue,
    CrossFileResponse,
    _safe_lines,
    _trusted_checkout,
    load_kaldrax_context,
    model_review,
)
from autofix_os.llm.llm import DataSharingPolicy

REPO = "alice/project"
PR = "repos/alice/project/pulls/7"
HEAD = "e" * 40
PATCH = '@@ -1,2 +1,2 @@\n def fetch():\n-    return "hello"\n+    return {"value": "hello"}\n'
ROOT_PATH = "src/helper.py"
DEPENDENT = "src/caller.py"
RELATED = "    return fetch().upper()"


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True, text=True, check=True, timeout=10,
    )
    return result.stdout.strip()


@pytest.fixture
def repo_root(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "helper.py").write_text(
        'def fetch():\n    return "hello"\n', encoding="utf-8"
    )
    (root / "src" / "caller.py").write_text(
        "from src.helper import fetch\n\ndef render():\n" + RELATED + "\n",
        encoding="utf-8",
    )
    (root / "src" / "__init__.py").write_text("", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "-c", "user.name=CI", "-c", "user.email=ci@example.invalid",
         "add", ".")
    _git(
        root, "-c", "user.name=CI", "-c", "user.email=ci@example.invalid",
        "commit", "-qm", "baseline",
    )
    return root, _git(root, "rev-parse", "HEAD")


class DummyAnalyzer:
    def analyze(self, *, changed_paths: list[str]) -> Any:
        return SimpleNamespace(
            affected_components={ROOT_PATH: [ROOT_PATH, DEPENDENT]},
            relevant_tests={ROOT_PATH: []},
            dependencies=[{
                "source": DEPENDENT,
                "target": ROOT_PATH,
                "module": "src.helper",
            }],
            files=[{"path": ROOT_PATH, "exports": ["fetch"]}],
            warnings=[],
        )


class FakeAPI:
    def __init__(self, base_sha: str, *, state: str = "open", merged: bool = False) -> None:
        self.base_sha = base_sha
        self.state = state
        self.merged = merged
        self.current_head = HEAD
        self.posts: list[Any] = []
        self.fetch_count = 0

    def request(
        self, method: str, path: str, *, body: dict[str, Any] | None = None
    ) -> Any:
        if method != "GET":
            self.posts.append((method, path, body))
            raise AssertionError("cross-file review must not post comments")
        if path == PR:
            self.fetch_count += 1
            return SimpleNamespace(body={
                "state": self.state,
                "merged": self.merged,
                "head": {"sha": self.current_head},
                "base": {"sha": self.base_sha},
                "changed_files": 1,
            })
        if path.startswith(PR + "/files?"):
            return SimpleNamespace(body={"data": [{
                "filename": ROOT_PATH, "status": "modified", "patch": PATCH
            }]})
        if path.startswith("repos/alice/project/contents/src/helper.py?ref="):
            head_source = 'def fetch():\n    return {"value": "hello"}\n'
            return SimpleNamespace(body={
                "encoding": "base64",
                "content": base64.b64encode(head_source.encode("utf-8")).decode("ascii"),
            })
        raise AssertionError(f"unrecognized API call: {method} {path}")


class FakeModel:
    name = "fixture"
    model = "fake-evaluator"

    def __init__(self, issues: list[CrossFileIssue] | None = None) -> None:
        self.issues = issues or []
        self.prompts: list[str] = []

    def generate_structured(
        self, prompt: str, schema: type[Any], *, budget: Any, policy: Any
    ) -> Any:
        assert schema is CrossFileResponse
        assert budget.max_retries == 0
        assert "[section: bounded code and dependency evidence]" in prompt
        self.prompts.append(prompt)
        return SimpleNamespace(parsed=CrossFileResponse(issues=self.issues))


def _real_issue() -> CrossFileIssue:
    return CrossFileIssue(
        path=ROOT_PATH,
        line=2,
        related_path=DEPENDENT,
        related_line=4,
        reason="The changed return value may be a dict, while this caller invokes string upper().",
    )


def test_kaldrax_bridge_extracts_dependency_edges_without_model(
    repo_root: tuple[Path, str],
) -> None:
    root, sha = repo_root
    analysis = load_kaldrax_context(
        root, expected_base_sha=sha, changed_paths=[ROOT_PATH], analyzer=DummyAnalyzer()
    )
    assert analysis.affected[ROOT_PATH] == [DEPENDENT]
    assert analysis.dependency_edges == [{"source": DEPENDENT, "target": ROOT_PATH}]
    assert analysis.source_lines[DEPENDENT][4] == RELATED
    assert analysis.base_sha == sha


def test_clean_matching_base_is_required_before_analysis(
    repo_root: tuple[Path, str],
) -> None:
    root, sha = repo_root
    with pytest.raises(GitHubAPIError, match="does not equal"):
        load_kaldrax_context(root, expected_base_sha="f" * 40,
                             changed_paths=[ROOT_PATH], analyzer=DummyAnalyzer())
    (root / "untracked.py").write_text("x = 1", encoding="utf-8")
    with pytest.raises(GitHubAPIError, match="uncommitted/untracked"):
        _trusted_checkout(root, sha)


def test_cross_file_graph_only_path_never_calls_model(
    repo_root: tuple[Path, str],
) -> None:
    root, sha = repo_root
    api = FakeAPI(sha)
    result = model_review(api, REPO, 7, context_root=root, analyzer=DummyAnalyzer())
    assert result.model_status == "not_requested"
    assert result.context.affected[ROOT_PATH] == [DEPENDENT]
    assert result.candidates == []
    assert api.posts == []


def test_model_candidate_has_two_exact_evidence_anchors(
    repo_root: tuple[Path, str],
) -> None:
    root, sha = repo_root
    api = FakeAPI(sha)
    model = FakeModel([_real_issue()])
    result = model_review(
        api, REPO, 7, context_root=root, provider=model, analyzer=DummyAnalyzer()
    )
    assert result.model_status == "static_contract_evidence"
    assert len(result.candidates) == 1
    assert result.candidates[0].related_path == DEPENDENT
    assert result.candidates[0].changed_excerpt == 'return {"value": "hello"}'
    assert result.candidates[0].related_excerpt == RELATED
    assert result.as_dict()["model_comments_posted"] == 0
    assert api.posts == []
    assert model.prompts and "UNTRUSTED DATA" in model.prompts[0]
    assert "from src.helper import fetch" in model.prompts[0]


@pytest.mark.parametrize("wrong_field,value", [
    ("line", 999),
    ("related_path", "src/secret.py"),
    ("related_line", 999),
    ("path", "other_file.py"),
])
def test_hallucinated_evidence_is_rejected(
    repo_root: tuple[Path, str], wrong_field: str, value: Any
) -> None:
    root, sha = repo_root
    changed = _real_issue().model_dump()
    changed[wrong_field] = value
    result = model_review(
        FakeAPI(sha),
        REPO,
        7,
        context_root=root,
        provider=FakeModel([CrossFileIssue(**changed)]),
        analyzer=DummyAnalyzer(),
    )
    assert result.model_status == "no_independently_verified_candidates"
    assert result.rejected_candidates == 1
    assert not result.candidates


def test_duplicate_model_candidates_are_not_repeated(
    repo_root: tuple[Path, str],
) -> None:
    root, sha = repo_root
    result = model_review(
        FakeAPI(sha), REPO, 7, context_root=root,
        provider=FakeModel([_real_issue(), _real_issue()]), analyzer=DummyAnalyzer()
    )
    assert len(result.candidates) == 1
    assert result.rejected_candidates == 1


def test_data_sharing_filter_excludes_sensitive_paths(
    repo_root: tuple[Path, str],
) -> None:
    root, _ = repo_root
    (root / ".env").write_text("PRIVATE_TOKEN=not-for-provider", encoding="utf-8")
    assert _safe_lines(root, ".env", DataSharingPolicy()) is None


def test_stale_pr_head_rejected_after_model_response(
    repo_root: tuple[Path, str],
) -> None:
    root, sha = repo_root
    api = FakeAPI(sha)
    model = FakeModel([_real_issue()])
    original = api.request

    def change_head(method: str, path: str, *, body: Any = None) -> Any:
        if path == PR and api.fetch_count > 0:
            api.current_head = "a" * 40
        return original(method, path, body=body)

    api.request = change_head  # type: ignore[method-assign]
    with pytest.raises(GitHubAPIError, match="head changed"):
        model_review(api, REPO, 7, context_root=root, provider=model, analyzer=DummyAnalyzer())


def test_full_real_kaldrax_analyzer_when_available(
    repo_root: tuple[Path, str],
) -> None:
    pytest.importorskip("kaldrax.repository_intelligence")
    root, sha = repo_root
    result = load_kaldrax_context(root, expected_base_sha=sha, changed_paths=[ROOT_PATH])
    assert DEPENDENT in result.affected[ROOT_PATH]
    assert result.source_lines[DEPENDENT][4] == RELATED



def test_model_cannot_supply_unverified_quote_fields() -> None:
    from pydantic import ValidationError

    payload = _real_issue().model_dump()
    payload["changed_quote"] = "made-up source code"
    with pytest.raises(ValidationError):
        CrossFileIssue.model_validate(payload)



@pytest.mark.parametrize("unrelated_line", [1, 3])
def test_model_reference_to_import_or_declaration_is_not_a_caller_use(
    repo_root: tuple[Path, str], unrelated_line: int
) -> None:
    root, sha = repo_root
    candidate = _real_issue().model_copy(update={"related_line": unrelated_line})
    report = model_review(
        FakeAPI(sha), REPO, 7, context_root=root,
        provider=FakeModel([candidate]), analyzer=DummyAnalyzer()
    )
    assert report.model_status == "no_independently_verified_candidates"
    assert report.rejected_candidates == 1
    assert not report.candidates



def test_independent_verifier_overrides_incorrect_model_reason(
    repo_root: tuple[Path, str],
) -> None:
    root, sha = repo_root
    reversed_explanation = _real_issue().model_copy(update={
        "reason": "The caller returns a dictionary but the changed function returns a string."
    })
    result = model_review(
        FakeAPI(sha), REPO, 7, context_root=root,
        provider=FakeModel([reversed_explanation]), analyzer=DummyAnalyzer(),
    )
    assert result.model_status == "static_contract_evidence"
    assert len(result.candidates) == 1
    assert "str literal to a dict literal" in result.candidates[0].reason
    assert reversed_explanation.reason not in result.candidates[0].reason
    assert result.candidates[0].verification_kind == "literal-return-method-incompatibility"


def test_bogus_model_symbol_reference_is_rejected_even_at_real_line(
    repo_root: tuple[Path, str],
) -> None:
    root, sha = repo_root
    bogus = _real_issue().model_copy(update={"related_line": 3})
    report = model_review(
        FakeAPI(sha), REPO, 7, context_root=root,
        provider=FakeModel([bogus]), analyzer=DummyAnalyzer(),
    )
    assert report.candidates == []
    assert report.rejected_candidates == 1



def test_historical_mode_requires_explicit_opt_in_and_merged_status(
    repo_root: tuple[Path, str],
) -> None:
    root, sha = repo_root
    merged = FakeAPI(sha, state="closed", merged=True)
    with pytest.raises(GitHubAPIError, match="open PR"):
        model_review(merged, REPO, 7, context_root=root, analyzer=DummyAnalyzer())
    historical = model_review(
        merged, REPO, 7, context_root=root,
        analyzer=DummyAnalyzer(), historical_mode=True,
    )
    assert historical.model_status == "not_requested"
    assert historical.candidates == []
    assert merged.posts == []

    unmerged = FakeAPI(sha, state="closed", merged=False)
    with pytest.raises(GitHubAPIError, match="open PR"):
        model_review(
            unmerged, REPO, 7, context_root=root,
            analyzer=DummyAnalyzer(), historical_mode=True,
        )
    assert unmerged.posts == []
