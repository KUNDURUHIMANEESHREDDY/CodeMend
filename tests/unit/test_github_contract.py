"""GitHub contract: real authentication, pull-request creation, and errors.

Every deterministic test drives the **command seam**: the ``gh`` call is
answered by a fake runner, so no network, no credential store and no real
repository are involved. The live test at the end is skipped unless
``AUTOFIX_LIVE_GITHUB_TESTS=1`` *and* a target repository are configured, and
it never opens a pull request unless a second, explicit gate is set.
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from autofix_os.application.github_service import GitHubService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.github.api import (
    GhApiClient,
    GitHubAPIError,
    GitHubAuthenticationError,
    GitHubForbiddenError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubServerError,
    GitHubValidationError,
    parse_include_output,
)
from autofix_os.github.runner import CommandResult, RecordingCommandRunner

REASONS = {
    200: "OK",
    201: "Created",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    422: "Unprocessable Entity",
    429: "Too Many Requests",
    500: "Internal Server Error",
    503: "Service Unavailable",
}


def _http_output(
    status: int,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
) -> str:
    """The output ``gh api --include`` prints for one response."""
    lines = [f"HTTP/2.0 {status} {REASONS.get(status, 'Status')}"]
    for name, value in (headers or {}).items():
        lines.append(f"{name}: {value}")
    lines.append("")
    lines.append(json.dumps(body if body is not None else {}))
    return "\n".join(lines)


def _runner(
    stdout: str,
    *,
    returncode: int = 0,
    stderr: str = "",
) -> RecordingCommandRunner:
    def responder(
        argv: Sequence[str], cwd: Path | None, timeout: float, input_text: str | None
    ) -> CommandResult:
        return CommandResult(
            argv=tuple(argv),
            returncode=returncode,
            stdout=stdout,
            stderr=stderr,
        )

    return RecordingCommandRunner(responder=responder)


def _client(runner: RecordingCommandRunner) -> GhApiClient:
    return GhApiClient(runner, gh_command=["gh"])


# ---------------------------------------------------------------------------
# the transport
# ---------------------------------------------------------------------------


def test_the_include_output_is_split_into_status_headers_and_body() -> None:
    status, headers, body = parse_include_output(
        _http_output(201, headers={"Content-Type": "application/json"}, body={"number": 7})
    )

    assert status == 201
    assert headers["content-type"] == "application/json"
    assert json.loads(body) == {"number": 7}


def test_a_response_without_a_status_line_is_reported_as_status_zero() -> None:
    status, _headers, body = parse_include_output("gh: command not found")

    assert status == 0
    assert body == ""


# ---------------------------------------------------------------------------
# pull-request creation
# ---------------------------------------------------------------------------


def test_creating_a_pull_request_posts_the_payload_and_returns_it() -> None:
    runner = _runner(
        _http_output(201, body={"number": 42, "html_url": "https://github.com/o/r/pull/42"})
    )
    client = _client(runner)

    response = client.create_pull_request(
        "o",
        "r",
        title="fix: the thing",
        body="what it does",
        head="autofix/fix-1",
        base="main",
        draft=True,
    )

    assert response.status == 201
    assert response.body["number"] == 42

    call = runner.calls[0]
    assert call.argv[:2] == ("gh", "api")
    assert "--method" in call.argv
    assert call.argv[call.argv.index("--method") + 1] == "POST"
    assert call.argv[call.argv.index("--input") + 1] == "-"
    assert "repos/o/r/pulls" in call.argv

    payload = json.loads(call.input_text or "{}")
    assert payload == {
        "title": "fix: the thing",
        "body": "what it does",
        "head": "autofix/fix-1",
        "base": "main",
        "draft": True,
    }


def test_a_repository_name_that_is_not_a_slug_is_refused() -> None:
    client = _client(_runner(_http_output(200)))

    with pytest.raises(GitHubAPIError):
        client.request("GET", "repos/o/../etc/pulls")


# ---------------------------------------------------------------------------
# the error taxonomy
# ---------------------------------------------------------------------------


def test_a_missing_resource_is_a_not_found_error() -> None:
    client = _client(_runner(_http_output(404, body={"message": "Not Found"})))

    with pytest.raises(GitHubNotFoundError) as excinfo:
        client.request("GET", "repos/o/r/pulls/1")
    assert "404" in str(excinfo.value)
    assert "Not Found" in str(excinfo.value)


def test_a_refusal_is_a_forbidden_error() -> None:
    client = _client(_runner(_http_output(403, body={"message": "Forbidden"})))

    with pytest.raises(GitHubForbiddenError) as excinfo:
        client.request("GET", "repos/o/r/pulls/1")
    assert "403" in str(excinfo.value)


def test_an_exhausted_rate_limit_is_its_own_error_not_a_forbidden_one() -> None:
    client = _client(
        _runner(
            _http_output(
                403,
                headers={
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": "1792299999",
                },
                body={"message": "API rate limit exceeded"},
            )
        )
    )

    with pytest.raises(GitHubRateLimitError) as excinfo:
        client.request("GET", "repos/o/r/pulls")
    # It is a rate limit, not a permission problem: the two need different
    # answers from the operator.
    assert not isinstance(excinfo.value, GitHubForbiddenError)
    assert "rate limit" in str(excinfo.value).lower()
    assert "X-RateLimit-Remaining: 0" in str(excinfo.value)


def test_a_rejected_payload_is_a_validation_error() -> None:
    client = _client(
        _runner(
            _http_output(
                422,
                body={
                    "message": "Validation Failed",
                    "errors": [{"message": "head branch does not exist"}],
                },
            )
        )
    )

    with pytest.raises(GitHubValidationError) as excinfo:
        client.request("POST", "repos/o/r/pulls", body={"head": "nope"})
    assert "422" in str(excinfo.value)
    assert "head branch does not exist" in str(excinfo.value)


def test_a_server_error_is_a_server_error() -> None:
    client = _client(_runner(_http_output(503, body={"message": "Service Unavailable"})))

    with pytest.raises(GitHubServerError) as excinfo:
        client.request("GET", "repos/o/r/pulls")
    assert "503" in str(excinfo.value)


def test_rejected_credentials_are_an_authentication_error() -> None:
    client = _client(_runner(_http_output(401, body={"message": "Bad credentials"})))

    with pytest.raises(GitHubAuthenticationError):
        client.request("GET", "repos/o/r/pulls")


def test_a_cli_failure_that_never_reached_the_api_is_reported_as_such() -> None:
    client = _client(_runner("", returncode=1, stderr="not logged in: run gh auth login"))

    with pytest.raises(GitHubAuthenticationError) as excinfo:
        client.request("GET", "repos/o/r/pulls")
    assert "gh auth login" in str(excinfo.value)


# ---------------------------------------------------------------------------
# the application service
# ---------------------------------------------------------------------------


def test_the_auth_status_is_read_through_the_command_seam(tmp_path: Path) -> None:
    runner = _runner(
        "github.com\n"
        "  ✓ Logged in to github.com account octocat (keyring)\n"
        "  - Git operations protocol: https\n"
        "  - Token scopes: 'gist', 'read:org', 'repo'\n"
    )
    service = GitHubService(
        AutoFixConfig(),
        tmp_path,
        runner=runner,
        gh_command=["gh"],
    )

    status = service.get_auth_status()

    assert status.is_authenticated is True
    assert status.account == "octocat"
    assert status.protocol == "https"
    assert status.scopes == ["gist", "read:org", "repo"]
    assert runner.calls[0].argv == ("gh", "auth", "status")


def test_an_unauthenticated_gh_is_reported_as_such(tmp_path: Path) -> None:
    runner = _runner("You are not logged into any GitHub hosts. To log in, run: gh auth login", returncode=1)
    service = GitHubService(AutoFixConfig(), tmp_path, runner=runner, gh_command=["gh"])

    status = service.get_auth_status()

    assert status.is_authenticated is False
    assert status.account is None
    assert "not logged into" in status.raw_message


def test_the_service_creates_a_pull_request_through_the_api(tmp_path: Path) -> None:
    runner = _runner(_http_output(201, body={"number": 9, "html_url": "https://example/9"}))
    service = GitHubService(AutoFixConfig(), tmp_path, runner=runner, gh_command=["gh"])

    result = service.create_pull_request(
        "o",
        "r",
        title="t",
        body="b",
        head="autofix/x",
        base="main",
    )

    assert result["number"] == 9
    assert "repos/o/r/pulls" in runner.calls[0].argv


def test_a_rate_limited_api_call_surfaces_as_a_rate_limit_error(tmp_path: Path) -> None:
    runner = _runner(
        _http_output(
            403,
            headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1792299999"},
            body={"message": "API rate limit exceeded"},
        )
    )
    service = GitHubService(AutoFixConfig(), tmp_path, runner=runner, gh_command=["gh"])

    with pytest.raises(GitHubRateLimitError):
        service.create_pull_request(
            "o", "r", title="t", body="b", head="autofix/x", base="main"
        )


# ---------------------------------------------------------------------------
# live GitHub (opt in)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    os.environ.get("AUTOFIX_LIVE_GITHUB_TESTS") != "1",
    reason="set AUTOFIX_LIVE_GITHUB_TESTS=1 to run the live GitHub test",
)
def test_a_live_repository_can_be_read() -> None:
    target = os.environ.get("AUTOFIX_GITHUB_TEST_REPO")
    if not target:
        pytest.skip("AUTOFIX_GITHUB_TEST_REPO is not set")
    owner, _, repo = target.partition("/")
    if not owner or not repo:
        pytest.skip("AUTOFIX_GITHUB_TEST_REPO must be owner/repo")

    client = GhApiClient(_real_runner(), gh_command=["gh"])
    response = client.request("GET", f"repos/{owner}/{repo}")

    assert response.status == 200
    assert response.body.get("full_name") == target


@pytest.mark.skipif(
    os.environ.get("AUTOFIX_LIVE_GITHUB_TESTS") != "1"
    or os.environ.get("AUTOFIX_GITHUB_LIVE_PR") != "1",
    reason="a live pull request needs AUTOFIX_LIVE_GITHUB_TESTS=1 and AUTOFIX_GITHUB_LIVE_PR=1",
)
def test_a_live_pull_request_can_be_created_against_the_named_repository() -> None:
    target = os.environ.get("AUTOFIX_GITHUB_TEST_REPO")
    if not target:
        pytest.skip("AUTOFIX_GITHUB_TEST_REPO is not set")
    owner, _, repo = target.partition("/")

    client = GhApiClient(_real_runner(), gh_command=["gh"])
    response = client.create_pull_request(
        owner,
        repo,
        title="autofix: live contract check",
        body="Opened by the AutoFix OS live contract test. Close it.",
        head=os.environ.get("AUTOFIX_GITHUB_TEST_BRANCH", "main"),
        base=os.environ.get("AUTOFIX_GITHUB_TEST_BASE", "main"),
        draft=True,
    )

    assert response.status == 201
    assert response.body.get("number")


def _real_runner() -> RecordingCommandRunner:
    """A runner that really executes ``gh`` (used by the live tests only)."""
    from autofix_os.github.runner import SubprocessRunner

    return RecordingCommandRunner(delegate=SubprocessRunner())
