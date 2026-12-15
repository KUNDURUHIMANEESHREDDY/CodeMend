"""Typed response models for the Codrabitt SDK."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ApiResponse:
    """Base response wrapper."""
    status: str
    data: Optional[dict] = None
    message: Optional[str] = None
    error: Optional[str] = None


@dataclass
class AuthToken:
    access_token: str
    token_type: str
    expires_in: int
    key_id: Optional[str] = None


@dataclass
class ApiKeyInfo:
    key_id: str
    scopes: List[str] = field(default_factory=list)
    created: Optional[str] = None
    key_prefix: Optional[str] = None


@dataclass
class RepoInfo:
    id: Optional[int] = None
    repo_id: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    default_severity: Optional[str] = None
    auto_triage: bool = False
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class RepoConfig:
    id: Optional[int] = None
    repo_id: Optional[str] = None
    default_severity: Optional[str] = None
    auto_triage: bool = False
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class FindingInfo:
    id: Optional[int] = None
    analysis_run_id: Optional[str] = None
    repo_id: Optional[str] = None
    path: Optional[str] = None
    severity: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    commit_sha: Optional[str] = None
    framework: Optional[str] = None
    category: Optional[str] = None
    status: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class TriageItemInfo:
    id: Optional[int] = None
    triage_item_id: Optional[str] = None
    pr_id: Optional[str] = None
    column: Optional[str] = None
    previous_column: Optional[str] = None
    resolved_at: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class VerificationRunInfo:
    id: Optional[int] = None
    run_id: Optional[str] = None
    pr_id: Optional[str] = None
    repo_id: Optional[str] = None
    status: Optional[str] = None
    passed_count: int = 0
    failed_count: int = 0
    scenario_count: int = 0
    evidence: List[Any] = field(default_factory=list)
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    created_at: Optional[str] = None


@dataclass
class ReviewInfo:
    id: Optional[int] = None
    review_id: Optional[str] = None
    repo_id: Optional[str] = None
    pr_id: Optional[str] = None
    summary: Optional[str] = None
    overall_severity: Optional[str] = None
    total_issues: int = 0
    generated_at: Optional[str] = None
    review_data: Optional[Any] = None


@dataclass
class CommentResult:
    status: Optional[str] = None
    pr_id: Optional[str] = None
    repo_id: Optional[str] = None
    comment_url: Optional[str] = None


@dataclass
class AnalyticsOverview:
    repo_id: Optional[str] = None
    findings_by_severity: Dict[str, int] = field(default_factory=dict)
    verification_runs_by_status: Dict[str, int] = field(default_factory=dict)
    triage_items_by_column: Dict[str, int] = field(default_factory=dict)
    total_reviews: int = 0


@dataclass
class AnalyticsTrends:
    period_days: int = 30
    repo_id: Optional[str] = None
    findings_created: int = 0
    verification_runs_started: int = 0
    ai_reviews_generated: int = 0


@dataclass
class ChatMessageInfo:
    message_id: Optional[str] = None
    pr_id: Optional[str] = None
    repo_id: Optional[str] = None
    role: Optional[str] = None
    content: Optional[str] = None
    created_at: Optional[str] = None


@dataclass
class ChatResult:
    user_message: Optional[str] = None
    ai_response: Optional[str] = None
    pr_id: Optional[str] = None
    repo_id: Optional[str] = None


@dataclass
class WebhookSecretInfo:
    id: Optional[int] = None
    repo_id: Optional[str] = None
    provider: Optional[str] = None
    is_active: bool = False
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    secret_prefix: Optional[str] = None


@dataclass
class OAuthTokenInfo:
    repo_id: Optional[str] = None
    provider: Optional[str] = None
    access_token_prefix: Optional[str] = None
    scope: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class OAuthAuthorizeResult:
    authorize_url: Optional[str] = None
    state: Optional[str] = None
    repo_id: Optional[str] = None


@dataclass
class OAuthConnectResult:
    status: Optional[str] = None
    provider: Optional[str] = None
    repo_id: Optional[str] = None
    message: Optional[str] = None


@dataclass
class WebhookResult:
    status: Optional[str] = None
    event: Optional[str] = None
    action: Optional[str] = None
    pr_id: Optional[str] = None
    repo_id: Optional[str] = None
    webhook_status: Optional[dict] = None
    message: Optional[str] = None


@dataclass
class HealthInfo:
    status: Optional[str] = None
    service: Optional[str] = None
    version: Optional[str] = None


@dataclass
class AIHealthInfo:
    status: Optional[str] = None
    message: Optional[str] = None
    model: Optional[str] = None
    api_key_configured: bool = False
