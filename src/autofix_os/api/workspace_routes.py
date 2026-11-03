"""Authenticated workspace APIs for the browser control center.

The browser never receives an arbitrary command-execution endpoint. File writes are
bounded to registered local repositories, and terminal actions are a fixed allowlist.
"""
from __future__ import annotations

import contextlib
import os
import secrets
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

    descriptor: int | None = None
    try:
        descriptor = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        os.fsync(descriptor)
        return True
    except OSError:
        return False
    finally:
        if descriptor is not None:
            with contextlib.suppress(OSError):
                os.close(descriptor)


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


def _supports_dirfd_file_access() -> bool:
    """Whether this platform can anchor file access to no-follow directory descriptors."""
    return (
        os.name == "posix"
        and hasattr(os, "O_NOFOLLOW")
        and hasattr(os, "O_DIRECTORY")
        and os.open in getattr(os, "supports_dir_fd", set())
        and os.stat in getattr(os, "supports_dir_fd", set())
        and os.rename in getattr(os, "supports_dir_fd", set())
        and os.unlink in getattr(os, "supports_dir_fd", set())
    )


def _open_parent_directory(root: Path, relative_path: str) -> tuple[int, str, str]:
    """Open a repository-relative parent without following any symlink component.

    The returned descriptor pins the directory inode, so replacing a checked path
    with a symlink between validation and file access cannot redirect the operation.
    The caller owns and must close the descriptor.
    """
    candidate = Path(relative_path)
    parts = candidate.parts
    if (
        candidate.is_absolute()
        or not relative_path
        or not parts
        or any(part in {"..", ""} for part in parts)
        or "\\" in relative_path
        or "\x00" in relative_path
    ):
        raise HTTPException(status_code=400, detail="invalid repository-relative path")
    if any(part in IGNORED_DIRS for part in parts) or candidate.name in SENSITIVE_NAMES:
        raise HTTPException(status_code=403, detail="path is excluded from the workspace")
    if not _supports_dirfd_file_access():
        raise HTTPException(status_code=501, detail="race-resistant workspace file access is unavailable")

    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    descriptor = -1
    try:
        descriptor = os.open(os.sep, flags)
        for part in root.parts[1:]:
            next_descriptor = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
        for part in parts[:-1]:
            next_descriptor = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
        return descriptor, parts[-1], "/".join(parts)
    except OSError as exc:
        if descriptor >= 0:
            os.close(descriptor)
        raise HTTPException(status_code=400, detail="path escapes repository or contains a symlink") from exc


def _open_regular_file_at(parent_fd: int, name: str) -> tuple[int, os.stat_result]:
    """Open a regular file relative to a pinned directory without following links."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        descriptor = os.open(name, flags, dir_fd=parent_fd)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="workspace file not found") from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail="only regular repository files are supported") from exc

    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_BYTES:
        os.close(descriptor)
        raise HTTPException(status_code=400, detail="only regular text files up to 500 KB are supported")
    return descriptor, info


def _same_file_snapshot(expected: os.stat_result, current: os.stat_result) -> bool:
    """Detect replacement or modification between the optimistic read and rename."""
    return (
        stat.S_ISREG(current.st_mode)
        and expected.st_dev == current.st_dev
        and expected.st_ino == current.st_ino
        and expected.st_size == current.st_size
        and expected.st_mtime_ns == current.st_mtime_ns
        and expected.st_ctime_ns == current.st_ctime_ns
    )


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
    if not _supports_dirfd_file_access():
        target = _safe_file(root, path)
        try:
            content = target.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as exc:
            raise HTTPException(status_code=415, detail="file is not readable UTF-8 text") from exc
        return {"path": target.relative_to(root).as_posix(), "content": content, "bytes": target.stat().st_size}

    parent_fd, name, normalized = _open_parent_directory(root, path)
    file_fd = -1
    try:
        file_fd, _ = _open_regular_file_at(parent_fd, name)
        with os.fdopen(file_fd, "rb") as stream:
            file_fd = -1
            raw = stream.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise HTTPException(status_code=400, detail="only regular text files up to 500 KB are supported")
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=415, detail="file is not readable UTF-8 text") from exc
        return {"path": normalized, "content": content, "bytes": len(raw)}
    finally:
        if file_fd >= 0:
            os.close(file_fd)
        os.close(parent_fd)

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
    encoded_content = req.content.encode("utf-8")
    if len(encoded_content) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="file content exceeds the 500 KB UTF-8 byte limit")

    if not _supports_dirfd_file_access():
        target = _safe_file(root, path)
        try:
            current = target.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as exc:
            raise HTTPException(status_code=415, detail="file is not readable UTF-8 text") from exc
        if req.expected_content is not None and current != req.expected_content:
            raise HTTPException(status_code=409, detail="file changed since it was opened; reload before saving")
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
        relative = target.relative_to(root).as_posix()
        record_event(
            db,
            repo.id,
            "workspace_file_saved",
            actor=user.get("subject"),
            details={
                "path": relative,
                "bytes": len(encoded_content),
                "directory_fsync_confirmed": directory_fsync_confirmed,
            },
        )
        db.commit()
        return {
            "saved": True,
            "path": relative,
            "bytes": len(encoded_content),
            "directory_fsync_confirmed": directory_fsync_confirmed,
        }

    parent_fd, name, normalized = _open_parent_directory(root, path)
    file_fd = -1
    temporary_fd = -1
    dirfd_temporary_name: str | None = None
    try:
        file_fd, original_info = _open_regular_file_at(parent_fd, name)
        with os.fdopen(file_fd, "rb") as stream:
            file_fd = -1
            current_bytes = stream.read(MAX_FILE_BYTES + 1)
        if len(current_bytes) > MAX_FILE_BYTES:
            raise HTTPException(status_code=400, detail="only regular text files up to 500 KB are supported")
        try:
            current = current_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=415, detail="file is not readable UTF-8 text") from exc
        if req.expected_content is not None and current != req.expected_content:
            raise HTTPException(status_code=409, detail="file changed since it was opened; reload before saving")

        try:
            current_entry = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except OSError as exc:
            raise HTTPException(status_code=409, detail="file changed since it was opened; reload before saving") from exc
        if not _same_file_snapshot(original_info, current_entry):
            raise HTTPException(status_code=409, detail="file changed since it was opened; reload before saving")

        dirfd_temporary_name = f".{name}.autofix-{secrets.token_hex(12)}.tmp"
        create_flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_CLOEXEC", 0)
        )
        temporary_fd = os.open(dirfd_temporary_name, create_flags, 0o600, dir_fd=parent_fd)
        original_mode = stat.S_IMODE(original_info.st_mode) & 0o777
        if hasattr(os, "fchmod"):
            os.fchmod(temporary_fd, original_mode)
        with os.fdopen(temporary_fd, "w", encoding="utf-8", newline="") as stream:
            temporary_fd = -1
            stream.write(req.content)
            stream.flush()
            os.fsync(stream.fileno())

        current_entry = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        if not _same_file_snapshot(original_info, current_entry):
            raise HTTPException(status_code=409, detail="file changed while it was being saved; reload before saving")
        os.rename(dirfd_temporary_name, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        dirfd_temporary_name = None
        try:
            os.fsync(parent_fd)
            directory_fsync_confirmed = True
        except OSError:
            directory_fsync_confirmed = False
    except HTTPException:
        raise
    except OSError as exc:
        raise HTTPException(status_code=500, detail="file could not be saved") from exc
    finally:
        if file_fd >= 0:
            os.close(file_fd)
        if temporary_fd >= 0:
            os.close(temporary_fd)
        if dirfd_temporary_name is not None:
            with contextlib.suppress(OSError):
                os.unlink(dirfd_temporary_name, dir_fd=parent_fd)
        os.close(parent_fd)

    record_event(
        db,
        repo.id,
        "workspace_file_saved",
        actor=user.get("subject"),
        details={
            "path": normalized,
            "bytes": len(encoded_content),
            "directory_fsync_confirmed": directory_fsync_confirmed,
        },
    )
    db.commit()
    return {
        "saved": True,
        "path": normalized,
        "bytes": len(encoded_content),
        "directory_fsync_confirmed": directory_fsync_confirmed,
    }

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
