"""codrabitt-sdk: Python client SDK for the CodeRabbit API Clone."""

from .client import CodrabittClient, CodrabittError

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

__all__ = [
    "CodrabittClient",
    "CodrabittError",
    "ApiResponse",
    "AuthToken",
    "ApiKeyInfo",
    "RepoInfo",
    "RepoConfig",
    "FindingInfo",
    "TriageItemInfo",
    "VerificationRunInfo",
    "ReviewInfo",
    "CommentResult",
    "AnalyticsOverview",
    "AnalyticsTrends",
    "ChatMessageInfo",
    "ChatResult",
    "WebhookSecretInfo",
    "OAuthTokenInfo",
    "OAuthAuthorizeResult",
    "OAuthConnectResult",
    "WebhookResult",
    "HealthInfo",
    "AIHealthInfo",
]

__version__ = "0.1.0"
