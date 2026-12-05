"""GitHub REST API access through the authenticated ``gh`` CLI.

CodeMend never holds a GitHub token: the ``gh`` CLI owns the credential
store, and this module drives it. ``gh api --include`` is used so the HTTP
status line and the response headers are visible to the caller. That matters
for one failure in particular: an exhausted rate limit is reported by GitHub
as a **403** with ``X-RateLimit-Remaining: 0``, and without the header a
caller cannot tell "you are rate limited, try later" from "your token may not
do this" - two problems with two different fixes.

Every failure therefore gets its own error type:

* :class:`GitHubAuthenticationError` - 401, or no usable credentials;
* :class:`GitHubNotFoundError` - 404, the repository or pull request does not
  exist (or is not visible to this token);
* :class:`GitHubForbiddenError` - 403, the token may not do this;
* :class:`GitHubRateLimitError` - the rate limit is exhausted (403 with an
  exhausted ``X-RateLimit-Remaining``, or 429);
* :class:`GitHubValidationError` - 422, GitHub rejected the payload;
* :class:`GitHubServerError` - 5xx, GitHub is unavailable;
* :class:`GitHubAPIError` - the base type for anything else.

The transport seam is the existing :class:`~autofix_os.github.runner.
CommandRunner`, so the deterministic tests replace the ``gh`` call and never
touch the network.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from autofix_os.domain.errors import AutoFixError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.github.runner import CommandResult, CommandRunner
from autofix_os.security.redaction import safe_subprocess_message

#: A repository slug component. GitHub allows letters, digits, ``.``, ``-``
#: and ``_``; anything else is refused before it reaches an argument vector.
_SLUG_RE = re.compile(r"^[A-Za-z0-9._-]+$")

#: Default timeout for one API call, in seconds.
DEFAULT_TIMEOUT_SECONDS = 30.0


class GitHubAPIError(AutoFixError):
    """A GitHub API call failed."""

    exit_code = ExitCode.AUTH_OR_PROVIDER_FAILURE


class GitHubAuthenticationError(GitHubAPIError):
    """The credentials were rejected, or there are none."""


class GitHubNotFoundError(GitHubAPIError):
    """The repository, pull request or file does not exist."""


class GitHubForbiddenError(GitHubAPIError):
    """The token is authenticated but not allowed to do this."""


class GitHubRateLimitError(GitHubAPIError):
    """The GitHub API rate limit is exhausted."""


class GitHubValidationError(GitHubAPIError):
    """GitHub rejected the payload (HTTP 422)."""


class GitHubServerError(GitHubAPIError):
    """GitHub is unavailable (HTTP 5xx)."""


@dataclass(frozen=True)
class GitHubResponse:
    """One API response: the status, the headers, and the decoded body."""

    status: int
    headers: dict[str, str]
    body: dict[str, Any]

    @property
    def rate_limit_remaining(self) -> str | None:
        return self.headers.get("x-ratelimit-remaining")

    @property
    def rate_limit_reset(self) -> str | None:
        return self.headers.get("x-ratelimit-reset")


def parse_include_output(text: str) -> tuple[int, dict[str, str], str]:
    """Split ``gh api --include`` output into status, headers and body.

    The output starts with the HTTP status line, then the response headers,
    then a blank line, then the body. A missing status line means the call
    never reached the API, and the status is reported as ``0``.
    """
    lines = text.splitlines()
    status = 0
    headers: dict[str, str] = {}
    body_start = len(lines)
    for index, line in enumerate(lines):
        if index == 0:
            parts = line.split(None, 2)
            if len(parts) >= 2 and parts[1].isdigit():
                status = int(parts[1])
            continue
        if not line.strip():
            body_start = index + 1
            break
        name, separator, value = line.partition(":")
        if separator:
            headers[name.strip().lower()] = value.strip()
    body = "\n".join(lines[body_start:])
    return status, headers, body


def _decode_body(body: str) -> dict[str, Any]:
    """The JSON body of a response, or an empty mapping when there is none."""
    text = body.strip()
    if not text:
        return {}
    try:
        decoded = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return decoded if isinstance(decoded, dict) else {"data": decoded}


class GhApiClient:
    """Talk to the GitHub REST API through the ``gh`` CLI.

    Args:
        runner: The command seam. A test replaces it; production uses
            :class:`~autofix_os.github.runner.SubprocessRunner`.
        gh_command: The ``gh`` executable and any leading arguments.
        timeout: Per-call timeout in seconds.
    """

    def __init__(
        self,
        runner: CommandRunner,
        *,
        gh_command: Sequence[str] = ("gh",),
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._runner = runner
        self._gh_command = [str(part) for part in gh_command]
        self._timeout = float(timeout)

    # -- transport -----------------------------------------------------------

    def request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
    ) -> GitHubResponse:
        """Perform one API call and return the decoded response.

        Raises the matching :class:`GitHubAPIError` subclass when the call
        failed; a successful call returns the response.
        """
        safe_path = _check_path(path)
        argv = [*self._gh_command, "api", "--include", "--method", method.upper(), safe_path]
        input_text: str | None = None
        if body is not None:
            argv.extend(["--input", "-"])
            input_text = json.dumps(body)
        result = self._runner.run(argv, timeout=self._timeout, input_text=input_text)
        return self._interpret(result, method=method, path=path)

    def _interpret(self, result: CommandResult, *, method: str, path: str) -> GitHubResponse:
        status, headers, raw_body = parse_include_output(result.stdout)
        body = _decode_body(raw_body)
        if status == 0:
            # No response at all: the CLI failed before the API was reached.
            raise self._cli_failure(result, method=method, path=path)
        if status >= 400:
            raise self._api_failure(status, headers, body, method=method, path=path)
        return GitHubResponse(status=status, headers=headers, body=body)

    def _cli_failure(self, result: CommandResult, *, method: str, path: str) -> GitHubAPIError:
        detail = safe_subprocess_message(result.stderr or result.stdout or "", limit=200)
        lowered = detail.lower()
        if "not logged in" in lowered or "authentication" in lowered or "bad credentials" in lowered:
            return GitHubAuthenticationError(
                f"gh could not authenticate for {method} {path}: {detail}"
            )
        return GitHubAPIError(
            f"gh failed before reaching the GitHub API for {method} {path}: {detail}"
        )

    def _api_failure(
        self,
        status: int,
        headers: dict[str, str],
        body: dict[str, Any],
        *,
        method: str,
        path: str,
    ) -> GitHubAPIError:
        message = _api_message(body)
        suffix = f": {message}" if message else ""
        if status == 401:
            return GitHubAuthenticationError(
                f"GitHub rejected the credentials for {method} {path} (HTTP 401){suffix}"
            )
        if status == 403:
            remaining = headers.get("x-ratelimit-remaining")
            if remaining == "0":
                reset = headers.get("x-ratelimit-reset")
                when = f"; it resets at epoch {reset}" if reset else ""
                return GitHubRateLimitError(
                    f"GitHub API rate limit exhausted for {method} {path} "
                    f"(HTTP 403, X-RateLimit-Remaining: 0{when}){suffix}"
                )
            return GitHubForbiddenError(
                f"GitHub refused {method} {path} (HTTP 403, not a rate limit){suffix}"
            )
        if status == 404:
            return GitHubNotFoundError(
                f"GitHub has no such resource for {method} {path} (HTTP 404){suffix}"
            )
        if status == 422:
            return GitHubValidationError(
                f"GitHub rejected the payload for {method} {path} (HTTP 422){suffix}"
            )
        if status == 429:
            return GitHubRateLimitError(
                f"GitHub API rate limit exhausted for {method} {path} (HTTP 429){suffix}"
            )
        if 500 <= status <= 599:
            return GitHubServerError(
                f"GitHub is unavailable for {method} {path} (HTTP {status}){suffix}"
            )
        return GitHubAPIError(f"GitHub refused {method} {path} (HTTP {status}){suffix}")

    # -- endpoints -----------------------------------------------------------

    def create_pull_request(
        self,
        owner: str,
        repo: str,
        *,
        title: str,
        body: str,
        head: str,
        base: str,
        draft: bool = False,
    ) -> GitHubResponse:
        """Open a pull request and return the created pull request."""
        payload = {
            "title": title,
            "body": body,
            "head": head,
            "base": base,
            "draft": bool(draft),
        }
        return self.request("POST", _pulls_path(owner, repo), body=payload)

    def get_pull_request(self, owner: str, repo: str, number: int) -> GitHubResponse:
        """Read one pull request."""
        return self.request("GET", f"{_pulls_path(owner, repo)}/{int(number)}")

    def list_pull_requests(
        self,
        owner: str,
        repo: str,
        *,
        state: str = "open",
        head: str | None = None,
        limit: int = 30,
    ) -> GitHubResponse:
        """List the pull requests of a repository."""
        path = f"{_pulls_path(owner, repo)}?state={state}&per_page={int(limit)}"
        if head:
            path = f"{path}&head={head}"
        return self.request("GET", path)


def _api_message(body: dict[str, Any]) -> str:
    """The most useful message GitHub put in the error body."""
    parts: list[str] = []
    message = body.get("message")
    if isinstance(message, str) and message.strip():
        parts.append(message.strip())
    errors = body.get("errors")
    if isinstance(errors, list) and errors:
        first = errors[0]
        if isinstance(first, dict):
            detail = first.get("message") or first.get("code")
            if detail:
                parts.append(str(detail))
    return ": ".join(parts)[:200]


def _check_path(path: str) -> str:
    """Refuse a path that could address something other than the API.

    ``gh api`` takes the path as one argument, so this is not a shell
    injection risk, but a path that escapes the API root (``..``), points at
    another host (``://``) or is absolute would ask for something the caller
    did not name.
    """
    candidate = (path or "").strip()
    if not candidate:
        raise GitHubAPIError("an API path is required")
    if candidate.startswith("/") or ".." in candidate or "://" in candidate:
        raise GitHubAPIError(f"refusing an unsafe GitHub API path: {path!r}")
    return candidate


def _pulls_path(owner: str, repo: str) -> str:
    """``repos/<owner>/<repo>/pulls``, with the slug validated."""
    for name, value in (("owner", owner), ("repo", repo)):
        if not value or not _SLUG_RE.match(value):
            raise GitHubAPIError(f"invalid GitHub {name} name: {value!r}")
    return f"repos/{owner}/{repo}/pulls"


__all__ = [
    "DEFAULT_TIMEOUT_SECONDS",
    "GhApiClient",
    "GitHubAPIError",
    "GitHubAuthenticationError",
    "GitHubForbiddenError",
    "GitHubNotFoundError",
    "GitHubRateLimitError",
    "GitHubResponse",
    "GitHubServerError",
    "GitHubValidationError",
    "parse_include_output",
]
