"""GitHub package: gh-CLI integration, verified publication, webhook helpers."""

from autofix_os.github.github import GitHubAdapter, verify_webhook_signature
from autofix_os.github.publish import (
    AUTOFIX_BRANCH_PREFIX,
    GitHubPublisher,
    PublishOutcome,
    PublishRequest,
    VerificationRow,
    build_pr_body,
    build_pr_title,
    checks_not_run,
    escape_markdown_inline,
    github_slug_from_remote,
    sanitize_pr_text,
    validate_base_sha,
    validate_head_branch,
)
from autofix_os.github.runner import (
    CommandCall,
    CommandResult,
    CommandRunner,
    RecordingCommandRunner,
    SubprocessRunner,
    build_minimal_env,
)

__all__ = [
    "AUTOFIX_BRANCH_PREFIX",
    "CommandCall",
    "CommandResult",
    "CommandRunner",
    "GitHubAdapter",
    "GitHubPublisher",
    "PublishOutcome",
    "PublishRequest",
    "RecordingCommandRunner",
    "SubprocessRunner",
    "VerificationRow",
    "build_minimal_env",
    "build_pr_body",
    "build_pr_title",
    "checks_not_run",
    "escape_markdown_inline",
    "github_slug_from_remote",
    "sanitize_pr_text",
    "validate_base_sha",
    "validate_head_branch",
    "verify_webhook_signature",
]