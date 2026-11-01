"""Authenticated workspace APIs for the browser control center.

The browser never receives an arbitrary command-execution endpoint. File writes are
bounded to registered local repositories, and terminal actions are a fixed allowlist.
"""
from __future__ import annotations

import errno
import os
import stat
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from autofix_os.audit.audit import record_event
from autofix_os.auth.auth import check_repository_access, require_role
from autofix_os.db import get_session
from autofix_os.db.models import Repository
from autofix_os.repository.git_adapter import GitError, run_workspace_git_action

router = APIRouter(prefix="/workspace", tags=["workspace"])
IGNORED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache"}
SENSITIVE_NAMES = {".env", ".env.local", ".env.production", "id_rsa", "id_ed25519"}
MAX_FILE_BYTES = 512_000


def _fsync_directory(directory: Path) -> bool:
    """Sync a renamed directory entry where the platform/filesystem supports it.

    The file contents are fsynced before replacement. Directory fsync adds the
    durability barrier for the rename on POSIX filesystems. Unsupported directory
    fsync is reported to the caller instead of being silently claimed as durable.
    """
    if os.name != "posix":
        return False

    unsupported = {errno.EINVAL, getattr(errno, "ENOTSUP", errno.EINVAL)}
    unsupported.add(getattr(errno, "EOPNOTSUPP", errno.EINVAL))
    descriptor: int | None = None
    try:
        descriptor = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        os.fsync(descriptor)
        return True
    except OSError as exc:
        if exc.errno in unsupported:
            return False
        return False
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass


def _repository(repository_id: str, db: Session, user: dict[str, Any]) -> tuple[Repository, Path]:
    repo = db.query(Repository).filter(Repository.id == repository_id).first()
    if repo is None:
        raise HTTPException(status_code=404, detail="repository not found")
    check_repository_access(repo, user)
    if repo.provider != "local":
        raise HTTPException(status_code=400, detail="workspace file operations currently require a registered local repository")
    root = Path(repo.canonical_location).resolve()
    if not root.is_dir() or not (root / ".git").exists():
        raise HTTPException(status_code=400, detail="registered repository is no longer a valid Git checkout")
    return repo, root


def _safe_file(root: Path, relative_path: str, *, must_exist: bool = True) -> Path:
    candidate = Path(relative_path)
    if candidate.is_absolute() or not relative_path or any(part in {"..", ""} for part in candidate.parts):
        raise HTTPException(status_code=400, detail="invalid repository-relative path")
    if any(part in IGNORED_DIRS for part in candidate.parts) or candidate.name in SENSITIVE_NAMES:
        raise HTTPException(status_code=403, detail="path is excluded from the workspace")
    target = root / candidate
    try:
        resolved = target.resolve(strict=must_exist)
        resolved.relative_to(root)
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="path escapes repository or does not exist") from exc
    if must_exist and (not resolved.is_file() or resolved.stat().st_size > MAX_FILE_BYTES):
        raise HTTPException(status_code=400, detail="only regular text files up to 500 KB are supported")
    if not must_exist:
        parent = target.parent.resolve()
        try:
            parent.relative_to(root)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="path escapes repository") from exc
    return resolved


@router.get("/{repository_id}/tree")
def workspace_tree(
    repository_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> dict[str, Any]:
    repo, root = _repository(repository_id, db, user)
    entries: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part in IGNORED_DIRS for part in rel.parts) or path.name in SENSITIVE_NAMES:
            continue
        if path.is_symlink():
            continue
        if path.is_dir():
            continue
        if path.is_file() and path.stat().st_size <= MAX_FILE_BYTES:
            entries.append({"path": rel.as_posix(), "size": path.stat().st_size, "kind": path.suffix.lstrip(".") or "text"})
        if len(entries) >= 3000:
            break
    return {"repository_id": repo.id, "root_name": root.name, "files": entries, "truncated": len(entries) >= 3000}


@router.get("/{repository_id}/file")
def workspace_read_file(
    repository_id: str,
    path: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> dict[str, Any]:
    _, root = _repository(repository_id, db, user)
    target = _safe_file(root, path)
    try:
        content = target.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError) as exc:
        raise HTTPException(status_code=415, detail="file is not readable UTF-8 text") from exc
    return {"path": target.relative_to(root).as_posix(), "content": content, "bytes": target.stat().st_size}


class FileWriteRequest(BaseModel):
    content: str = Field(max_length=500_000)
    expected_content: str | None = Field(default=None, max_length=500_000)


@router.put("/{repository_id}/file")
def workspace_write_file(
    repository_id: str,
    path: str,
    req: FileWriteRequest,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("admin")),
) -> dict[str, Any]:
    repo, root = _repository(repository_id, db, user)
    target = _safe_file(root, path)
    try:
        current = target.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError) as exc:
        raise HTTPException(status_code=415, detail="file is not readable UTF-8 text") from exc
    if req.expected_content is not None and current != req.expected_content:
        raise HTTPException(status_code=409, detail="file changed since it was opened; reload before saving")
    # Use an unpredictable, exclusive temporary file in the same directory.
    # A fixed sibling name can be pre-created as a symlink and redirect writes
    # outside the registered repository before the later atomic replace.
    fd = -1
    temporary: Path | None = None
    try:
        fd, temporary_name = tempfile.mkstemp(
            prefix=f".{target.name}.autofix-",
            suffix=".tmp",
            dir=target.parent,
        )
        temporary = Path(temporary_name)
        original_mode = stat.S_IMODE(target.stat().st_mode) & 0o777
        if hasattr(os, "fchmod"):
            os.fchmod(fd, original_mode)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            fd = -1
            stream.write(req.content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
        temporary = None
        directory_fsync_confirmed = _fsync_directory(target.parent)
    except OSError as exc:
        if fd >= 0:
            os.close(fd)
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="file could not be saved") from exc
    record_event(db, repo.id, "workspace_file_saved", actor=user.get("subject"), details={"path": target.relative_to(root).as_posix(), "bytes": len(req.content.encode("utf-8")), "directory_fsync_confirmed": directory_fsync_confirmed})
    db.commit()
    return {"saved": True, "path": target.relative_to(root).as_posix(), "bytes": len(req.content.encode("utf-8")), "directory_fsync_confirmed": directory_fsync_confirmed}


@router.get("/{repository_id}/terminal/{action}")
def workspace_terminal_action(
    repository_id: str,
    action: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("developer")),
) -> dict[str, Any]:
    """Run only fixed, read-only Git inspection commands; never accept shell text."""
    _, root = _repository(repository_id, db, user)
    try:
        stdout = run_workspace_git_action(root, action, timeout=8)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="unsupported terminal action") from exc
    except GitError as exc:
        raise HTTPException(status_code=503, detail="Git inspection command failed or timed out") from exc
    return {"action": action, "exit_code": 0, "stdout": stdout[-30_000:], "stderr": ""}


@router.get("/security/challenge-catalog")
def challenge_catalog(user: dict[str, Any] = Depends(require_role("viewer"))) -> dict[str, Any]:
    """Return controlled challenge definitions; no repository is modified by this endpoint."""
    return {
        "mode": "catalog-only",
        "note": "Challenge execution is intentionally disabled until an isolated disposable-worktree runner is configured.",
        "challenges": [
            {"id": "unsafe-hash", "label": "Weak cryptographic hash", "category": "cryptography", "severity": "high", "description": "Detect use of a weak digest for a security-sensitive purpose."},
            {"id": "hardcoded-secret", "label": "Hardcoded credential pattern", "category": "secrets", "severity": "critical", "description": "Detect a clearly fake, synthetic credential marker in a disposable fixture."},
            {"id": "unsafe-deserialization", "label": "Unsafe deserialization pattern", "category": "input-validation", "severity": "high", "description": "Detect an unsafe deserialization call in an isolated fixture."},
            {"id": "missing-input-validation", "label": "Missing input validation", "category": "validation", "severity": "medium", "description": "Exercise validation tests with controlled invalid input."},
        ],
    }
