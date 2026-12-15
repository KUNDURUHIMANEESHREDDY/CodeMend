from .database import Base
from sqlalchemy import Column, Integer, String, DateTime, Text, Boolean, Table, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime, timezone


# =============================================================================
# OAuthToken model - stores OAuth tokens for GitHub/GitLab per repo
# =============================================================================


class OAuthToken(Base):
    """OAuth token for GitHub/GitLab integration.

    Access and refresh tokens are encrypted at rest using Fernet symmetric
    encryption (key from ENCRYPTION_KEY env var). The plaintext ``access_token``
    and ``refresh_token`` columns are retained for backward compatibility but are
    no longer written to; use ``set_access_token`` / ``get_access_token`` and
    ``set_refresh_token`` / ``get_refresh_token`` instead.
    """
    __tablename__ = "oauth_tokens"

    id = Column(Integer, primary_key=True, index=True)
    repo_id = Column(String, ForeignKey("repos.repo_id"), nullable=False, index=True)
    provider = Column(String, nullable=False)  # "github" or "gitlab"
    access_token = Column(Text, nullable=False)  # legacy plaintext column (deprecated)
    refresh_token = Column(Text, nullable=True)  # legacy plaintext column (deprecated)
    access_token_encrypted = Column(Text, nullable=True)
    refresh_token_encrypted = Column(Text, nullable=True)
    token_type = Column(String, default="Bearer", nullable=False)
    expires_at = Column(DateTime, nullable=True)
    scope = Column(String, nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    repo = relationship("Repo")

    # ---- encrypted token accessors ----

    def set_access_token(self, plaintext: str | None) -> None:
        """Encrypt and store an access token."""
        from app.security.encryption import encrypt_token

        self.access_token_encrypted = encrypt_token(plaintext)
        # Keep legacy column in sync for any code paths that still read it
        self.access_token = plaintext or ""

    def get_access_token(self) -> str | None:
        """Decrypt and return the stored access token."""
        from app.security.encryption import decrypt_token

        if self.access_token_encrypted:
            return decrypt_token(self.access_token_encrypted)
        return self.access_token or None

    def set_refresh_token(self, plaintext: str | None) -> None:
        """Encrypt and store a refresh token."""
        from app.security.encryption import encrypt_token

        self.refresh_token_encrypted = encrypt_token(plaintext)
        self.refresh_token = plaintext

    def get_refresh_token(self) -> str | None:
        """Decrypt and return the stored refresh token."""
        from app.security.encryption import decrypt_token

        if self.refresh_token_encrypted:
            return decrypt_token(self.refresh_token_encrypted)
        return self.refresh_token


# =============================================================================
# WebhookSecret model - stores webhook secrets per repo/provider
# =============================================================================


class WebhookSecret(Base):
    """Webhook secret for GitHub/GitLab webhook verification."""
    __tablename__ = "webhook_secrets"

    id = Column(Integer, primary_key=True, index=True)
    repo_id = Column(String, ForeignKey("repos.repo_id"), nullable=False, index=True)
    provider = Column(String, nullable=False)  # "github" or "gitlab"
    secret = Column(Text, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    repo = relationship("Repo")


# =============================================================================
# APIKey model - stores API keys for programmatic access
# =============================================================================


class APIKey(Base):
    """API key for programmatic API access."""
    __tablename__ = "api_keys"

    id = Column(Integer, primary_key=True, index=True)
    key_id = Column(String, unique=True, index=True, nullable=False)
    key_value = Column(Text, nullable=False)  # In production, store a hash instead
    scopes = Column(Text, nullable=False, default="read:findings")  # comma-separated
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    expires_at = Column(DateTime, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)



class Repo(Base):
    """Repository model for multi-repo support."""
    __tablename__ = "repos"

    id = Column(Integer, primary_key=True, index=True)
    repo_id = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=True)
    description = Column(Text, nullable=True)
    default_severity = Column(String, default="medium", nullable=False)
    auto_triage = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    findings = relationship("Finding", back_populates="repo")
    verification_runs = relationship(
        "VerificationRun", back_populates="repo"
    )
    triage_items = relationship(
        "TriageItem", back_populates="repo"
    )
    reviews = relationship("Review", back_populates="repo")
    chat_messages = relationship("ChatMessage", back_populates="repo")


# =============================================================================
# Review model - for storing AI-generated reviews
# =============================================================================


class Review(Base):
    """AI-generated code review stored in database."""
    __tablename__ = "reviews"

    id = Column(Integer, primary_key=True, index=True)
    review_id = Column(String, unique=True, index=True, nullable=False)
    repo_id = Column(String, ForeignKey("repos.repo_id"), nullable=False)
    pr_id = Column(String, nullable=False)
    summary = Column(Text, nullable=True)
    overall_severity = Column(String, nullable=True)
    total_issues = Column(Integer, default=0, nullable=False)
    generated_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    # Store the full review data as JSON
    review_data = Column(Text, nullable=True)  # JSON string of comments etc.

    # Relationships
    repo = relationship("Repo", back_populates="reviews")


# =============================================================================
# Finding model - enhanced for multi-repo
# =============================================================================


class Finding(Base):
    """Code analysis finding."""
    __tablename__ = "findings"

    id = Column(Integer, primary_key=True, index=True)
    analysis_run_id = Column(String, index=True, nullable=False)
    repo_id = Column(String, ForeignKey("repos.repo_id"), nullable=False)
    path = Column(String, nullable=True)
    severity = Column(String, nullable=False)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    start_line = Column(Integer, nullable=True)
    end_line = Column(Integer, nullable=True)
    commit_sha = Column(String, nullable=True)
    framework = Column(String, nullable=True)
    category = Column(String, nullable=True)
    status = Column(String, default="open", nullable=False)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    repo = relationship("Repo", back_populates="findings")


# =============================================================================
# VerificationRun model - enhanced for multi-repo
# =============================================================================


class VerificationRun(Base):
    """Verification run record."""
    __tablename__ = "verification_runs"

    id = Column(Integer, primary_key=True, index=True)
    run_id = Column(String, unique=True, index=True, nullable=False)
    pr_id = Column(String, nullable=False)
    repo_id = Column(String, ForeignKey("repos.repo_id"), nullable=False)
    status = Column(String, nullable=False)
    passed_count = Column(Integer, default=0, nullable=False)
    failed_count = Column(Integer, default=0, nullable=False)
    scenario_count = Column(Integer, default=0, nullable=False)
    evidence = Column(Text, nullable=True)  # JSON
    started_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    finished_at = Column(DateTime, nullable=True)

    # Relationships
    repo = relationship("Repo", back_populates="verification_runs")


# =============================================================================
# TriageItem model - enhanced for multi-repo
# =============================================================================


class TriageItem(Base):
    """Triage item for review management."""
    __tablename__ = "triage_items"

    id = Column(Integer, primary_key=True, index=True)
    triage_item_id = Column(String, unique=True, index=True, nullable=False)
    repo_id = Column(String, ForeignKey("repos.repo_id"), nullable=False)
    pr_id = Column(String, nullable=False)
    column = Column(String, nullable=False)  # e.g., "in_review", "approved", "safe_to_close"
    previous_column = Column(String, nullable=True, default=None)
    resolved_at = Column(DateTime, nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    repo = relationship("Repo", back_populates="triage_items")


# =============================================================================
# ChatMessage model - for PR/MR chat interface
# =============================================================================


class ChatMessage(Base):
    """Chat message for PR/MR chat interface."""
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, index=True)
    message_id = Column(String, unique=True, index=True, nullable=False)
    pr_id = Column(String, nullable=False, index=True)
    repo_id = Column(String, ForeignKey("repos.repo_id"), nullable=False, index=True)
    role = Column(String, nullable=False)  # "user" or "assistant"
    content = Column(Text, nullable=False)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    repo = relationship("Repo", back_populates="chat_messages")


