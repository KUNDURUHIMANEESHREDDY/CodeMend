"""
codrabitt-sdk client module.

Provides CodrabittClient for interacting with the CodeRabbit API Clone.
"""

from typing import Any, Dict, List, Optional

import httpx
from pydantic import BaseModel, Field


class CodrabittClient:
    """Client for the CodeRabbit API Clone.

    Parameters
    ----------
    base_url : str
        Base URL of the API (default: "http://127.0.0.1:8000").
    api_key : Optional[str]
        X-API-Key for authentication.
    jwt_token : Optional[str]
        Bearer JWT token for authentication.
    timeout : float
        Request timeout in seconds.
    """

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        api_key: Optional[str] = None,
        jwt_token: Optional[str] = None,
        timeout: float = 30.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.jwt_token = jwt_token
        self.timeout = timeout
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout)

    def _headers(self) -> Dict[str, str]:
        headers: Dict[str, str] = {}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        if self.jwt_token:
            headers["Authorization"] = f"Bearer {self.jwt_token}"
        return headers

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._client.close()

    def __enter__(self) -> "CodrabittClient":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Health
    # ------------------------------------------------------------------
    def health(self) -> Dict[str, Any]:
        """Check API health."""
        resp = self._client.get("/health")
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------
    def login(self, api_key: str) -> Dict[str, Any]:
        """Authenticate with an X-API-Key and receive a JWT token."""
        resp = self._client.post(
            "/api/v1/auth/login",
            headers={"X-API-Key": api_key},
        )
        resp.raise_for_status()
        data = resp.json()
        self.jwt_token = data.get("access_token")
        return data

    def refresh_token(self) -> Dict[str, Any]:
        """Refresh the current JWT token."""
        if not self.jwt_token:
            raise ValueError("No JWT token to refresh")
        resp = self._client.post(
            "/api/v1/auth/refresh",
            headers={"Authorization": f"Bearer {self.jwt_token}"},
        )
        resp.raise_for_status()
        data = resp.json()
        self.jwt_token = data.get("access_token")
        return data

    def list_api_keys(self) -> Dict[str, Any]:
        """List all API keys (requires admin/write:keys scope)."""
        resp = self._client.get("/api/v1/auth/api-keys", headers=self._headers())
        resp.raise_for_status()
        return resp.json()

    def create_api_key(
        self, key_id: str, scopes: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """Create a new API key (requires admin/write:keys scope)."""
        resp = self._client.post(
            "/api/v1/auth/api-keys",
            json={"key_id": key_id, "scopes": scopes or ["read:findings"]},
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    def delete_api_key(self, key_id: str) -> Dict[str, Any]:
        """Delete an API key (requires admin/write:keys scope)."""
        resp = self._client.delete(
            f"/api/v1/auth/api-keys/{key_id}",
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # Repositories
    # ------------------------------------------------------------------
    def list_repos(self) -> List[Dict[str, Any]]:
        """List all repositories."""
        resp = self._client.get("/api/v1/repos", headers=self._headers())
        resp.raise_for_status()
        return resp.json()

    def create_repo(
        self,
        repo_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        default_severity: str = "medium",
        auto_triage: bool = False,
    ) -> Dict[str, Any]:
        """Create a new repository."""
        resp = self._client.post(
            "/api/v1/repos",
            json={
                "repo_id": repo_id,
                "name": name,
                "description": description,
                "default_severity": default_severity,
                "auto_triage": auto_triage,
            },
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # Findings
    # ------------------------------------------------------------------
    def list_findings(
        self,
        repo_id: Optional[str] = None,
        severity: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List findings with optional filtering."""
        params: Dict[str, Any] = {}
        if repo_id:
            params["repoId"] = repo_id
        if severity:
            params["severity"] = severity
        if status:
            params["status"] = status
        resp = self._client.get(
            "/api/v1/findings", params=params, headers=self._headers()
        )
        resp.raise_for_status()
        return resp.json()

    def create_finding(self, finding_data: Dict[str, Any]) -> Dict[str, Any]:
        """Create a new finding."""
        resp = self._client.post(
            "/api/v1/findings", json=finding_data, headers=self._headers()
        )
        resp.raise_for_status()
        return resp.json()

    def get_finding(self, finding_id: int) -> Dict[str, Any]:
        """Get a single finding by ID."""
        resp = self._client.get(
            f"/api/v1/findings/{finding_id}", headers=self._headers()
        )
        resp.raise_for_status()
        return resp.json()

    def update_finding(
        self, finding_id: int, finding_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Update a finding."""
        resp = self._client.patch(
            f"/api/v1/findings/{finding_id}",
            json=finding_data,
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    def delete_finding(self, finding_id: int) -> Dict[str, Any]:
        """Delete a finding."""
        resp = self._client.delete(
            f"/api/v1/findings/{finding_id}", headers=self._headers()
        )
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # Verification Runs
    # ------------------------------------------------------------------
    def list_verification_runs(
        self, repo_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """List verification runs."""
        params: Dict[str, Any] = {}
        if repo_id:
            params["repoId"] = repo_id
        resp = self._client.get(
            "/api/v1/verify/runs", params=params, headers=self._headers()
        )
        resp.raise_for_status()
        return resp.json()

    def start_verification_run(
        self, run_id: str, pr_id: str, repo_id: str, scenario_count: int = 0
    ) -> Dict[str, Any]:
        """Start a new verification run."""
        resp = self._client.post(
            "/api/v1/verify/runs",
            json={
                "run_id": run_id,
                "pr_id": pr_id,
                "repo_id": repo_id,
                "scenario_count": scenario_count,
            },
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    def get_verification_run(self, run_id: str) -> Dict[str, Any]:
        """Get verification run status."""
        resp = self._client.get(
            f"/api/v1/verify/runs/{run_id}", headers=self._headers()
        )
        resp.raise_for_status()
        return resp.json()

    def finish_verification_run(
        self,
        run_id: str,
        status: str = "passed",
        passed_count: int = 0,
        failed_count: int = 0,
        scenario_count: Optional[int] = None,
        evidence: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Finish a verification run."""
        resp = self._client.post(
            f"/api/v1/verify/runs/{run_id}/finish",
            json={
                "status": status,
                "passed_count": passed_count,
                "failed_count": failed_count,
                "scenario_count": scenario_count,
                "evidence": evidence or [],
            },
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # Triage
    # ------------------------------------------------------------------
    def list_triage(self, pr_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List triage items."""
        params: Dict[str, Any] = {}
        if pr_id:
            params["prId"] = pr_id
        resp = self._client.get(
            "/api/v1/triage", params=params, headers=self._headers()
        )
        resp.raise_for_status()
        return resp.json()

    def update_triage(
        self, triage_item_id: str, column: str
    ) -> Dict[str, Any]:
        """Update a triage item column."""
        resp = self._client.patch(
            "/api/v1/triage",
            json={"triage_item_id": triage_item_id, "column": column},
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # Reviews
    # ------------------------------------------------------------------
    def list_reviews(self, repo_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List stored AI reviews."""
        params: Dict[str, Any] = {}
        if repo_id:
            params["repoId"] = repo_id
        resp = self._client.get(
            "/api/v1/reviews", params=params, headers=self._headers()
        )
        resp.raise_for_status()
        return resp.json()

    def get_review(self, review_id: str) -> Dict[str, Any]:
        """Get a single review by ID."""
        resp = self._client.get(
            f"/api/v1/reviews/{review_id}", headers=self._headers()
        )
        resp.raise_for_status()
        return resp.json()

    def generate_review(
        self,
        findings: List[Dict[str, Any]],
        pr_id: str,
        repo_id: str,
        system_prompt: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Generate an AI review from findings."""
        resp = self._client.post(
            "/api/v1/reviews/generate",
            json={"findings": findings, "pr_id": pr_id, "repo_id": repo_id, "system_prompt": system_prompt},
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    def batch_generate_reviews(
        self, requests: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Batch generate AI reviews."""
        resp = self._client.post(
            "/api/v1/reviews/batch",
            json={"requests": requests},
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # PR Commenting
    # ------------------------------------------------------------------
    def post_github_comment(
        self, pr_id: str, repo_id: str, comment_body: str
    ) -> Dict[str, Any]:
        """Post a comment to a GitHub PR."""
        resp = self._client.post(
            "/api/v1/gh-comments",
            json={"pr_id": pr_id, "repo_id": repo_id, "comment_body": comment_body},
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    def post_gitlab_comment(
        self, pr_id: str, repo_id: str, comment_body: str
    ) -> Dict[str, Any]:
        """Post a comment to a GitLab MR."""
        resp = self._client.post(
            "/api/v1/gl-comments",
            json={"pr_id": pr_id, "repo_id": repo_id, "comment_body": comment_body},
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # Webhooks (receiving - for server-side use)
    # ------------------------------------------------------------------
    def github_webhook(
        self, body: bytes, signature: str
    ) -> Dict[str, Any]:
        """Send a GitHub webhook event (primarily for testing)."""
        resp = self._client.post(
            "/api/v1/webhooks/github",
            content=body,
            headers={"X-Hub-Signature-256": signature, "Content-Type": "application/json"},
        )
        resp.raise_for_status()
        return resp.json()

    def gitlab_webhook(
        self, body: bytes, token: str
    ) -> Dict[str, Any]:
        """Send a GitLab webhook event (primarily for testing)."""
        resp = self._client.post(
            "/api/v1/webhooks/gitlab",
            content=body,
            headers={"X-Gitlab-Token": token, "Content-Type": "application/json"},
        )
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # Analytics
    # ------------------------------------------------------------------
    def analytics_overview(
        self, repo_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Get analytics overview."""
        params: Dict[str, Any] = {}
        if repo_id:
            params["repoId"] = repo_id
        resp = self._client.get(
            "/api/v1/analytics/overview", params=params, headers=self._headers()
        )
        resp.raise_for_status()
        return resp.json()

    def analytics_trends(
        self, repo_id: Optional[str] = None, days: int = 30
    ) -> Dict[str, Any]:
        """Get analytics trends."""
        params: Dict[str, Any] = {"days": days}
        if repo_id:
            params["repoId"] = repo_id
        resp = self._client.get(
            "/api/v1/analytics/trends", params=params, headers=self._headers()
        )
        resp.raise_for_status()
        return resp.json()


# Pydantic models for typed responses (optional, for future use)
class Finding(BaseModel):
    id: Optional[int] = None
    analysis_run_id: str
    repo_id: str
    path: Optional[str] = None
    severity: str
    title: str
    description: Optional[str] = None
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    commit_sha: Optional[str] = None
    framework: Optional[str] = None
    category: Optional[str] = None
    status: str = "open"


class ReviewResult(BaseModel):
    review_id: str
    pr_id: str
    repo_id: str
    summary: Optional[str] = None
    overall_severity: Optional[str] = None
    comments: List[Dict[str, Any]] = Field(default_factory=list)
    total_issues: int = 0
    generated_at: Optional[str] = None