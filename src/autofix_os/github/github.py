"""GitHub integration (interface + helpers)."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any


def verify_webhook_signature(secret: str, body: bytes, signature_header: str) -> bool:
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


class GitHubAdapter:
    """Minimal GitHub adapter. Real HTTP calls are not implemented; methods are
    structured so a concrete implementation can be injected. Tests use a fake."""

    def __init__(self, token: str | None = None):
        self.token = token

    def get_repository(self, owner: str, repo: str) -> dict[str, Any]:
        raise NotImplementedError("GitHub adapter not configured")

    def get_commit(self, owner: str, repo: str, sha: str) -> dict[str, Any]:
        raise NotImplementedError("GitHub adapter not configured")

    def create_branch(self, owner: str, repo: str, branch: str, sha: str) -> None:
        raise NotImplementedError("GitHub adapter not configured")

    def create_pull_request(self, owner: str, repo: str, title: str, body: str, head: str, base: str) -> dict[str, Any]:
        raise NotImplementedError("GitHub adapter not configured")

    def list_installations(self) -> list[dict[str, Any]]:
        raise NotImplementedError("GitHub adapter not configured")