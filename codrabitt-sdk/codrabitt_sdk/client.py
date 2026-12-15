"""CodrabittClient — async Python client SDK for the CodeRabbit API Clone.

Covers all 33 REST endpoints across 12 router modules:

  Auth:      POST /api/v1/auth/login, /refresh, GET/POST/DELETE /api-keys
  Repos:     GET/PATCH /api/v1/repo-config, GET/POST /api/v1/repos
  Findings:  GET/POST /api/v1/findings, GET/PATCH/DELETE /api/v1/findings/{id}
  Triage:    GET/PATCH /api/v1/triage
  Verification: GET/POST /api/v1/verify/runs, GET/POST /{run_id}/finish
  Reviews:   GET/POST /api/v1/reviews, POST /generate, GET /health,
              POST /batch, GET /{review_id}
  Comments:  POST /api/v1/gh-comments, POST /api/v1/gl-comments
  Analytics: GET /api/v1/analytics/overview, GET /trends
  Chat:      POST /api/v1/chat/pr, GET /api/v1/chat/pr/{pr_id}/history
  WebhookSecrets: GET/POST /api/v1/webhook-secrets, DELETE /{secret_id}
  Webhooks:  POST /api/v1/webhooks/github, POST /api/v1/webhooks/gitlab
  OAuth:     GET/authorize, GET/callback (github/gitlab),
              GET /api/v1/oauth/token/{repo_id}/{provider}
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import httpx

from .models import (
    ApiResponse,
    AuthToken,
    ApiKeyInfo,
    RepoInfo,
    RepoConfig,
    FindingInfo,
    TriageItemInfo,
    VerificationRunInfo,
    ReviewInfo,
    CommentResult,
    AnalyticsOverview,
    AnalyticsTrends,
    ChatMessageInfo,
    ChatResult,
    WebhookSecretInfo,
    OAuthTokenInfo,
    OAuthAuthorizeResult,
    OAuthConnectResult,
    WebhookResult,
    HealthInfo,
    AIHealthInfo,
)


class CodrabittError(Exception):
    """Raised when the API returns an error response."""


class CodrabittClient:
    """Async client for the CodeRabbit API Clone.

    Usage::

        async with CodrabittClient(base_url="http://127.0.0.1:8000") as client:
            token = await client.login(api_key="sk-...")
            repos = await client.list_repos()
    """

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        api_key: Optional[str] = None,
        access_token: Optional[str] = None,
        timeout: float = 30.0,
        verify_ssl: bool = True,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.access_token = access_token
        self._timeout = httpx.Timeout(timeout)
        self._client: Optional[httpx.AsyncClient] = None
        self._verify_ssl = verify_ssl

    # ------------------------------------------------------------------ #
    # Context manager / lifecycle
    # ------------------------------------------------------------------ #
    async def __aenter__(self) -> "CodrabittClient":
        self._client = httpx.AsyncClient(
            timeout=self._timeout, verify=self._verify_ssl
        )
        if self.api_key:
            self._client.headers["X-API-Key"] = self.api_key
        if self.access_token:
            self._client.headers["Authorization"] = f"Bearer {self.access_token}"
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    @property
    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            raise CodrabittError(
                "Client not initialized — use 'async with CodrabittClient(...)'"
            )
        return self._client

    # ------------------------------------------------------------------ #
    # Low-level request helper
    # ------------------------------------------------------------------ #
    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Optional[dict] = None,
        params: Optional[dict] = None,
        headers: Optional[dict] = None,
    ) -> Any:
        url = f"{self.base_url}{path}"
        resp = await self._http.request(
            method, url, json=json, params=params, headers=headers
        )
        if resp.status_code >= 400:
            detail = resp.text
            try:
                detail = resp.json().get("detail", resp.text)
            except Exception:
                pass
            raise CodrabittError(f"API error {resp.status_code}: {detail}")
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    # ------------------------------------------------------------------ #
    # Auth
    # ------------------------------------------------------------------ #
    async def login(self, api_key: str) -> AuthToken:
        """Login with X-API-Key, returns a JWT token."""
        data = await self._request(
            "POST", "/api/v1/auth/login",
            headers={"X-API-Key": api_key},
        )
        self.api_key = api_key
        self.access_token = data["access_token"]
        self._http.headers["Authorization"] = f"Bearer {self.access_token}"
        self._http.headers["X-API-Key"] = api_key
        return AuthToken(
            access_token=data["access_token"],
            token_type=data.get("token_type", "bearer"),
            expires_in=data.get("expires_in", 86400),
            key_id=data.get("key_id"),
        )

    async def refresh(self) -> AuthToken:
        """Refresh a JWT token using the current Bearer token."""
        if not self.access_token:
            raise CodrabittError("No access token to refresh")
        data = await self._request(
            "POST", "/api/v1/auth/refresh",
            headers={"Authorization": f"Bearer {self.access_token}"},
        )
        self.access_token = data["access_token"]
        self._http.headers["Authorization"] = f"Bearer {self.access_token}"
        return AuthToken(
            access_token=data["access_token"],
            token_type=data.get("token_type", "bearer"),
            expires_in=data.get("expires_in", 86400),
        )

    async def list_api_keys(self) -> List[ApiKeyInfo]:
        """List all API keys (admin only)."""
        data = await self._request("GET", "/api/v1/auth/api-keys")
        return [
            ApiKeyInfo(
                key_id=k["key_id"],
                scopes=k.get("scopes", []),
                created=k.get("created"),
                key_prefix=k.get("key_prefix"),
            )
            for k in data.get("api_keys", [])
        ]

    async def create_api_key(
        self, key_id: str, scopes: Optional[List[str]] = None
    ) -> dict:
        """Create a new API key (admin only)."""
        payload: Dict[str, Any] = {"key_id": key_id}
        if scopes is not None:
            payload["scopes"] = scopes
        return await self._request("POST", "/api/v1/auth/api-keys", json=payload)

    async def delete_api_key(self, key_id: str) -> dict:
        """Delete an API key (admin only)."""
        return await self._request(
            "DELETE", f"/api/v1/auth/api-keys/{key_id}"
        )

    # ------------------------------------------------------------------ #
    # Repos
    # ------------------------------------------------------------------ #
    async def list_repos(self) -> List[RepoInfo]:
        """List all repositories."""
        data = await self._request("GET", "/api/v1/repos")
        return [RepoInfo(**r) for r in data]

    async def get_repo_config(
        self, repo_id: Optional[str] = None
    ) -> RepoConfig:
        """Get repository configuration."""
        params = {"repo_id": repo_id} if repo_id else None
        data = await self._request("GET", "/api/v1/repo-config", params=params)
        return RepoConfig(**data)

    async def update_repo_config(
        self,
        repo_id: str,
        default_severity: Optional[str] = None,
        auto_triage: Optional[bool] = None,
    ) -> RepoConfig:
        """Update repository configuration."""
        payload: Dict[str, Any] = {"repo_id": repo_id}
        if default_severity is not None:
            payload["default_severity"] = default_severity
        if auto_triage is not None:
            payload["auto_triage"] = auto_triage
        data = await self._request("PATCH", "/api/v1/repo-config", json=payload)
        return RepoConfig(**data)

    async def create_repo(
        self,
        repo_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        default_severity: str = "medium",
        auto_triage: bool = False,
    ) -> RepoInfo:
        """Create a new repository configuration."""
        payload: Dict[str, Any] = {
            "repo_id": repo_id,
            "default_severity": default_severity,
            "auto_triage": auto_triage,
        }
        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        data = await self._request("POST", "/api/v1/repos", json=payload)
        return RepoInfo(**data)

    # ------------------------------------------------------------------ #
    # Findings
    # ------------------------------------------------------------------ #
    async def list_findings(
        self,
        repo_id: Optional[str] = None,
        severity: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[FindingInfo]:
        """List findings with optional filtering."""
        params: Dict[str, Any] = {}
        if repo_id:
            params["repo_id"] = repo_id
        if severity:
            params["severity"] = severity
        if status:
            params["status"] = status
        data = await self._request("GET", "/api/v1/findings", params=params)
        return [FindingInfo(**f) for f in data]

    async def create_finding(
        self,
        analysis_run_id: str,
        repo_id: str,
        title: str,
        severity: str,
        path: Optional[str] = None,
        description: Optional[str] = None,
        start_line: Optional[int] = None,
        end_line: Optional[int] = None,
        commit_sha: Optional[str] = None,
        framework: Optional[str] = None,
        category: Optional[str] = None,
        status: str = "open",
    ) -> FindingInfo:
        """Create a new finding."""
        payload: Dict[str, Any] = {
            "analysis_run_id": analysis_run_id,
            "repo_id": repo_id,
            "title": title,
            "severity": severity,
            "status": status,
        }
        for key, val in (
            ("path", path),
            ("description", description),
            ("start_line", start_line),
            ("end_line", end_line),
            ("commit_sha", commit_sha),
            ("framework", framework),
            ("category", category),
        ):
            if val is not None:
                payload[key] = val
        data = await self._request("POST", "/api/v1/findings", json=payload)
        return FindingInfo(**data)

    async def get_finding(self, finding_id: int) -> FindingInfo:
        """Get a single finding."""
        data = await self._request("GET", f"/api/v1/findings/{finding_id}")
        return FindingInfo(**data)

    async def update_finding(
        self,
        finding_id: int,
        *,
        severity: Optional[str] = None,
        title: Optional[str] = None,
        description: Optional[str] = None,
        status: Optional[str] = None,
        path: Optional[str] = None,
    ) -> FindingInfo:
        """Update a finding."""
        payload: Dict[str, Any] = {}
        if severity is not None:
            payload["severity"] = severity
        if title is not None:
            payload["title"] = title
        if description is not None:
            payload["description"] = description
        if status is not None:
            payload["status"] = status
        if path is not None:
            payload["path"] = path
        data = await self._request(
            "PATCH", f"/api/v1/findings/{finding_id}", json=payload
        )
        return FindingInfo(**data)

    async def delete_finding(self, finding_id: int) -> dict:
        """Delete a finding."""
        return await self._request("DELETE", f"/api/v1/findings/{finding_id}")

    # ------------------------------------------------------------------ #
    # Triage
    # ------------------------------------------------------------------ #
    async def list_triage(
        self, pr_id: Optional[str] = None
    ) -> List[TriageItemInfo]:
        """List triage items."""
        params = {"pr_id": pr_id} if pr_id else None
        data = await self._request("GET", "/api/v1/triage", params=params)
        return [TriageItemInfo(**t) for t in data]

    async def update_triage(
        self, triage_item_id: str, column: str
    ) -> TriageItemInfo:
        """Update triage item column."""
        data = await self._request(
            "PATCH",
            "/api/v1/triage",
            json={"triage_item_id": triage_item_id, "column": column},
        )
        return TriageItemInfo(**data)

    # ------------------------------------------------------------------ #
    # Verification runs
    # ------------------------------------------------------------------ #
    async def list_verification_runs(
        self, repo_id: Optional[str] = None
    ) -> List[VerificationRunInfo]:
        """List verification runs."""
        params = {"repo_id": repo_id} if repo_id else None
        data = await self._request("GET", "/api/v1/verify/runs", params=params)
        return [VerificationRunInfo(**r) for r in data]

    async def start_verification_run(
        self,
        run_id: str,
        pr_id: str,
        repo_id: str,
        scenario_count: int = 0,
    ) -> VerificationRunInfo:
        """Start a new verification run."""
        data = await self._request(
            "POST",
            "/api/v1/verify/runs",
            json={
                "run_id": run_id,
                "pr_id": pr_id,
                "repo_id": repo_id,
                "scenario_count": scenario_count,
            },
        )
        return VerificationRunInfo(**data)

    async def get_verification_run(self, run_id: str) -> VerificationRunInfo:
        """Get verification run status."""
        data = await self._request("GET", f"/api/v1/verify/runs/{run_id}")
        return VerificationRunInfo(**data)

    async def finish_verification_run(
        self,
        run_id: str,
        status: str = "passed",
        passed_count: int = 0,
        failed_count: int = 0,
        scenario_count: Optional[int] = None,
        evidence: Optional[List[Any]] = None,
    ) -> VerificationRunInfo:
        """Finish a verification run."""
        payload: Dict[str, Any] = {
            "status": status,
            "passed_count": passed_count,
            "failed_count": failed_count,
        }
        if scenario_count is not None:
            payload["scenario_count"] = scenario_count
        if evidence is not None:
            payload["evidence"] = evidence
        data = await self._request(
            "POST", f"/api/v1/verify/runs/{run_id}/finish", json=payload
        )
        return VerificationRunInfo(**data)

    # ------------------------------------------------------------------ #
    # Reviews
    # ------------------------------------------------------------------ #
    async def list_reviews(
        self, repo_id: Optional[str] = None
    ) -> List[ReviewInfo]:
        """List stored AI reviews."""
        params = {"repo_id": repo_id} if repo_id else None
        data = await self._request("GET", "/api/v1/reviews", params=params)
        return [ReviewInfo(**r) for r in data]

    async def generate_review(
        self,
        findings: List[dict],
        pr_id: str,
        repo_id: str,
        system_prompt: Optional[str] = None,
    ) -> dict:
        """Generate an AI-powered code review from findings."""
        payload: Dict[str, Any] = {
            "findings": findings,
            "pr_id": pr_id,
            "repo_id": repo_id,
        }
        if system_prompt is not None:
            payload["system_prompt"] = system_prompt
        return await self._request(
            "POST", "/api/v1/reviews/generate", json=payload
        )

    async def ai_health(self) -> AIHealthInfo:
        """Check if the AI review service is operational."""
        data = await self._request("GET", "/api/v1/reviews/health")
        return AIHealthInfo(**data)

    async def batch_generate_reviews(
        self, requests: List[dict]
    ) -> List[dict]:
        """Batch generate AI reviews for multiple pull requests."""
        return await self._request(
            "POST", "/api/v1/reviews/batch", json=requests
        )

    async def get_review(self, review_id: str) -> ReviewInfo:
        """Get a single stored review."""
        data = await self._request("GET", f"/api/v1/reviews/{review_id}")
        return ReviewInfo(**data)

    # ------------------------------------------------------------------ #
    # Comments
    # ------------------------------------------------------------------ #
    async def post_github_comment(
        self, pr_id: str, repo_id: str, comment_body: str
    ) -> CommentResult:
        """Post a comment to a GitHub PR."""
        data = await self._request(
            "POST",
            "/api/v1/gh-comments",
            json={
                "pr_id": pr_id,
                "repo_id": repo_id,
                "comment_body": comment_body,
            },
        )
        return CommentResult(**data)

    async def post_gitlab_comment(
        self, pr_id: str, repo_id: str, comment_body: str
    ) -> CommentResult:
        """Post a comment to a GitLab MR."""
        data = await self._request(
            "POST",
            "/api/v1/gl-comments",
            json={
                "pr_id": pr_id,
                "repo_id": repo_id,
                "comment_body": comment_body,
            },
        )
        return CommentResult(**data)

    # ------------------------------------------------------------------ #
    # Analytics
    # ------------------------------------------------------------------ #
    async def analytics_overview(
        self, repo_id: Optional[str] = None
    ) -> AnalyticsOverview:
        """Get analytics overview for a repository."""
        params = {"repo_id": repo_id} if repo_id else None
        data = await self._request(
            "GET", "/api/v1/analytics/overview", params=params
        )
        return AnalyticsOverview(**data)

    async def analytics_trends(
        self, repo_id: Optional[str] = None, days: int = 30
    ) -> AnalyticsTrends:
        """Get analytics trends for a repository over specified days."""
        params: Dict[str, Any] = {"days": days}
        if repo_id:
            params["repo_id"] = repo_id
        data = await self._request("GET", "/api/v1/analytics/trends", params=params)
        return AnalyticsTrends(**data)

    # ------------------------------------------------------------------ #
    # Chat
    # ------------------------------------------------------------------ #
    async def chat_about_pr(
        self, pr_id: str, repo_id: str, message: str
    ) -> ChatResult:
        """Send a chat message about a PR/MR and get an AI response."""
        data = await self._request(
            "POST",
            "/api/v1/chat/pr",
            json={"pr_id": pr_id, "repo_id": repo_id, "message": message},
        )
        return ChatResult(**data)

    async def get_chat_history(
        self, pr_id: str, repo_id: Optional[str] = None
    ) -> List[ChatMessageInfo]:
        """Get chat history for a PR/MR."""
        params: Dict[str, Any] = {}
        if repo_id:
            params["repo_id"] = repo_id
        data = await self._request(
            "GET", f"/api/v1/chat/pr/{pr_id}/history", params=params
        )
        return [ChatMessageInfo(**m) for m in data]

    # ------------------------------------------------------------------ #
    # Webhook secrets
    # ------------------------------------------------------------------ #
    async def list_webhook_secrets(
        self,
        repo_id: Optional[str] = None,
        provider: Optional[str] = None,
    ) -> List[WebhookSecretInfo]:
        """List webhook secrets."""
        params: Dict[str, Any] = {}
        if repo_id:
            params["repo_id"] = repo_id
        if provider:
            params["provider"] = provider
        data = await self._request(
            "GET", "/api/v1/webhook-secrets", params=params
        )
        return [WebhookSecretInfo(**s) for s in data]

    async def create_webhook_secret(
        self, repo_id: str, provider: str, secret: str
    ) -> WebhookSecretInfo:
        """Create a webhook secret for a repository."""
        if provider not in ("github", "gitlab"):
            raise CodrabittError("Provider must be 'github' or 'gitlab'")
        data = await self._request(
            "POST",
            "/api/v1/webhook-secrets",
            json={"repo_id": repo_id, "provider": provider, "secret": secret},
        )
        return WebhookSecretInfo(**data)

    async def delete_webhook_secret(self, secret_id: int) -> dict:
        """Delete a webhook secret."""
        return await self._request(
            "DELETE", f"/api/v1/webhook-secrets/{secret_id}"
        )

    # ------------------------------------------------------------------ #
    # Webhooks (ingestion)
    # ------------------------------------------------------------------ #
    async def post_github_webhook(
        self,
        body: bytes,
        signature: str,
        event_type: Optional[str] = None,
    ) -> WebhookResult:
        """Send a GitHub webhook event to the server."""
        headers: Dict[str, Any] = {
            "X-Hub-Signature-256": signature,
            "Content-Type": "application/json",
        }
        if event_type:
            headers["X-GitHub-Event"] = event_type
        data = await self._request(
            "POST", "/api/v1/webhooks/github", headers=headers
        )
        # httpx can't easily send raw bytes with json; the SDK caller should
        # already have serialized the body. This method is for testing the
        # webhook endpoint directly.
        return WebhookResult(
            status=data.get("status") if data else None,
            event=data.get("event"),
            action=data.get("action"),
            pr_id=data.get("pr_id"),
            repo_id=data.get("repo_id"),
            webhook_status=data.get("webhook_status"),
        )

    async def post_gitlab_webhook(
        self,
        body: dict,
        token: str,
    ) -> WebhookResult:
        """Send a GitLab webhook event to the server."""
        headers: Dict[str, Any] = {
            "X-Gitlab-Token": token,
            "Content-Type": "application/json",
        }
        data = await self._request(
            "POST", "/api/v1/webhooks/gitlab", json=body, headers=headers
        )
        return WebhookResult(
            status=data.get("status") if data else None,
            event=data.get("event"),
            action=data.get("action"),
            pr_id=data.get("pr_id"),
            repo_id=data.get("repo_id"),
            webhook_status=data.get("webhook_status"),
            message=data.get("message"),
        )

    # ------------------------------------------------------------------ #
    # OAuth
    # ------------------------------------------------------------------ #
    async def oauth_github_authorize(self, repo_id: str) -> OAuthAuthorizeResult:
        """Get GitHub OAuth authorization URL."""
        data = await self._request(
            "GET", "/api/v1/oauth/github/authorize", params={"repo_id": repo_id}
        )
        return OAuthAuthorizeResult(
            authorize_url=data.get("authorize_url"),
            state=data.get("state"),
            repo_id=data.get("repo_id"),
        )

    async def oauth_gitlab_authorize(self, repo_id: str) -> OAuthAuthorizeResult:
        """Get GitLab OAuth authorization URL."""
        data = await self._request(
            "GET", "/api/v1/oauth/gitlab/authorize", params={"repo_id": repo_id}
        )
        return OAuthAuthorizeResult(
            authorize_url=data.get("authorize_url"),
            state=data.get("state"),
            repo_id=data.get("repo_id"),
        )

    async def oauth_github_callback(
        self, code: str, state: str, repo_id: str
    ) -> OAuthConnectResult:
        """Handle GitHub OAuth callback."""
        data = await self._request(
            "GET",
            "/api/v1/oauth/github/callback",
            params={"code": code, "state": state, "repo_id": repo_id},
        )
        return OAuthConnectResult(
            status=data.get("status"),
            provider=data.get("provider"),
            repo_id=data.get("repo_id"),
            message=data.get("message"),
        )

    async def oauth_gitlab_callback(
        self, code: str, state: str, repo_id: str
    ) -> OAuthConnectResult:
        """Handle GitLab OAuth callback."""
        data = await self._request(
            "GET",
            "/api/v1/oauth/gitlab/callback",
            params={"code": code, "state": state, "repo_id": repo_id},
        )
        return OAuthConnectResult(
            status=data.get("status"),
            provider=data.get("provider"),
            repo_id=data.get("repo_id"),
            message=data.get("message"),
        )

    async def get_oauth_token(
        self, repo_id: str, provider: str
    ) -> OAuthTokenInfo:
        """Get stored OAuth token for a repo/provider (returns masked value)."""
        data = await self._request(
            "GET", f"/api/v1/oauth/token/{repo_id}/{provider}"
        )
        return OAuthTokenInfo(
            repo_id=data.get("repo_id"),
            provider=data.get("provider"),
            access_token_prefix=data.get("access_token_prefix"),
            scope=data.get("scope"),
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
        )

    # ------------------------------------------------------------------ #
    # Health
    # ------------------------------------------------------------------ #
    async def health(self) -> HealthInfo:
        """Health check."""
        data = await self._request("GET", "/health")
        return HealthInfo(**data)
