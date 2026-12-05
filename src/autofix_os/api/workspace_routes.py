"""Authenticated workspace APIs for the browser control center.

The browser never receives an arbitrary command-execution endpoint. File writes are
bounded to registered local repositories, and terminal actions are a fixed allowlist.
"""
from __future__ import annotations

import contextlib
import os
import secrets
import stat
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

# POSIX-only flags are absent on Windows. The capability guard
# (_supports_dirfd_file_access) fails closed there, so these fall back to 0 and
# are never used on an unsupported platform. Defining them once keeps the
# attribute lookups portable for static type checking.
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
IGNORED_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache",
    ".pytest_cache", ".ssh", ".aws", ".azure", ".gcloud", ".kube", ".docker",
    ".terraform.d", ".oci", ".password-store", "gcloud",
}
SENSITIVE_NAMES = {
    ".env", ".env.local", ".env.production", ".npmrc", ".pypirc", ".netrc",
    ".git-credentials", ".dockerconfigjson", "credentials.json",
    ".envrc", ".vault-token", ".pgpass", ".my.cnf", ".terraformrc", "terraform.rc",
    "application_default_credentials.json", "azureprofile.json", "accesstokens.json",
    "service-account.json", "service_account.json", "client_secret.json",
    "secrets.json", "id_rsa", "id_ed25519",
    "id_ecdsa", "id_dsa", "id_ed25519_sk", "id_rsa_sk", ".yarnrc.yml",
    "credentials.toml",
}
SENSITIVE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".ppk", ".jks", ".keystore", ".tfstate", ".tfstate.backup", "-service-account.json", "_service_account.json", "_client_secret.json")
SENSITIVE_DIRECTORY_PATHS = {
    (".config", "gh"),
    (".config", "containers"),
    (".config", "pip"),
    (".config", "pypoetry"),
    (".config", "uv"),
    (".config", "helm"),
    (".config", "age"),
    (".config", "sops"),
    (".config", "yarn"),
    (".config", "rclone"),
    (".config", "configstore"),
    (".config", "gh-copilot"),
    # AI coding CLIs keep reusable provider credentials outside repository config.
    (".config", "opencode"),
    (".local", "share", "opencode"),
    (".codex", "auth.json"),
    (".cargo", "credentials"),
    (".gem", "credentials"),
    (".bundle", "config"),
    (".gradle", "gradle.properties"),
    (".m2", "settings.xml"),
}
MAX_FILE_BYTES = 512_000


def _is_sensitive_name(name: str) -> bool:
    """Fail closed for common environment, registry, cloud and private-key files."""
    normalized = name.casefold()
    return (
        normalized in SENSITIVE_NAMES
        or normalized.startswith(".env.")
        or normalized.endswith(SENSITIVE_SUFFIXES)
    )


def _is_sensitive_path(parts: list[str]) -> bool:
    """Reject credential-bearing directory trees without hiding all of .config."""
    normalized = [part.casefold() for part in parts]
    return (
        any(part in IGNORED_DIRS for part in normalized)
        or any(_is_sensitive_name(part) for part in normalized)
        or any(
            tuple(normalized[index:index + len(sensitive_path)]) == sensitive_path
            for sensitive_path in SENSITIVE_DIRECTORY_PATHS
            for index in range(len(normalized) - len(sensitive_path) + 1)
        )
    )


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
    # canonical_location was resolved and validated at registration. Do not
    # resolve it again here: an attacker able to replace an ancestor with a
    # symlink could otherwise redirect this registered repository to another
    # Git checkout before the descriptor-relative open.
    root = Path(repo.canonical_location)
    if (
        not root.is_absolute()
        or any(part == ".." for part in root.parts)
        or not root.is_dir()
        or not (root / ".git").exists()
    ):
        raise HTTPException(status_code=400, detail="registered repository is no longer a valid Git checkout")
    return repo, root


def _supports_dirfd_file_access() -> bool:
    """Return whether this runtime supports every primitive required by our POSIX design.

    Do not infer safety from os.name alone: Python builds and filesystems can expose
    different dir_fd/follow_symlinks capabilities. Unsupported platforms fail closed.
    """
    if (
        os.name != "posix"
        or not hasattr(os, "O_NOFOLLOW")
        or not hasattr(os, "O_DIRECTORY")
        or not hasattr(os, "O_NONBLOCK")
    ):
        return False
    dir_fd_functions: set[Any] = getattr(os, "supports_dir_fd", set())
    follow_symlink_functions: set[Any] = getattr(os, "supports_follow_symlinks", set())
    fd_functions: set[Any] = getattr(os, "supports_fd", set())
    required_dir_fd = (os.open, os.stat, os.rename, os.unlink)
    return (
        all(function in dir_fd_functions for function in required_dir_fd)
        and os.stat in follow_symlink_functions
        and os.scandir in fd_functions
        and hasattr(os, "fsync")
    )


def _workspace_path_parts(relative_path: str) -> list[str]:
    """Validate a portable repository-relative path without normalizing traversal."""
    if (
        not isinstance(relative_path, str)
        or not relative_path
        or "\x00" in relative_path
        or "\\" in relative_path
        or relative_path.startswith("/")
        or relative_path.endswith("/")
    ):
        raise HTTPException(status_code=400, detail="invalid repository-relative path")

    parts = relative_path.split("/")
    if any(part in {"", ".", ".."} or ":" in part for part in parts):
        raise HTTPException(status_code=400, detail="invalid repository-relative path")
    if _is_sensitive_path(parts):
        raise HTTPException(status_code=403, detail="path is excluded from the workspace")
    return parts


def _open_parent_directory(root: Path, relative_path: str) -> tuple[int, str, str]:
    """Open and pin the parent directory using no-follow, descriptor-relative traversal."""
    if not _supports_dirfd_file_access():
        raise HTTPException(
            status_code=501,
            detail="workspace file operations are unavailable on this platform",
        )

    parts = _workspace_path_parts(relative_path)
    current_fd = -1
    try:
        # The registered absolute root is opened from "/" one component at a
        # time. O_NOFOLLOW on only os.open(root, ...) would protect the final
        # component but still follow a replaced symlink in an ancestor.
        current_fd = _open_directory_path_no_follow(root)
        for component in parts[:-1]:
            directory_flags = (
                os.O_RDONLY
                | _O_DIRECTORY
                | _O_NOFOLLOW
                | getattr(os, "O_CLOEXEC", 0)
            )
            next_fd = os.open(component, directory_flags, dir_fd=current_fd)
            os.close(current_fd)
            current_fd = next_fd
        return current_fd, parts[-1], "/".join(parts)
    except OSError as exc:
        if current_fd >= 0:
            with contextlib.suppress(OSError):
                os.close(current_fd)
        raise HTTPException(
            status_code=400,
            detail="path escapes repository or parent directory is unavailable",
        ) from exc


def _open_regular_file_at(parent_fd: int, name: str) -> tuple[int, os.stat_result]:
    """Open a regular file relative to a pinned parent without following symlinks."""
    if not _supports_dirfd_file_access():
        raise HTTPException(
            status_code=501,
            detail="workspace file operations are unavailable on this platform",
        )
    flags = (
        os.O_RDONLY
        | _O_NOFOLLOW
        | _O_NONBLOCK
        | getattr(os, "O_NOCTTY", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    try:
        descriptor = os.open(name, flags, dir_fd=parent_fd)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="workspace file not found") from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail="workspace path must be a regular non-symlink file") from exc

    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise HTTPException(status_code=400, detail="workspace path must be a regular file")
        if info.st_size > MAX_FILE_BYTES:
            raise HTTPException(status_code=400, detail="only regular text files up to 500 KB are supported")
        return descriptor, info
    except Exception:
        os.close(descriptor)
        raise


def _same_file_snapshot(before: os.stat_result, after: os.stat_result) -> bool:
    """Detect replacement or in-place mutation between the read and atomic rename."""
    fields = ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
    return all(getattr(before, field, None) == getattr(after, field, None) for field in fields)


def _open_directory_path_no_follow(path: Path) -> int:
    """Open an absolute directory path one component at a time without following links."""
    if not _supports_dirfd_file_access() or not path.is_absolute():
        raise HTTPException(
            status_code=501,
            detail="workspace directory access is unavailable on this platform",
        )

    flags = (
        os.O_RDONLY
        | _O_DIRECTORY
        | _O_NOFOLLOW
        | getattr(os, "O_CLOEXEC", 0)
    )
    parts = path.parts
    if not parts or parts[0] != os.sep:
        raise HTTPException(status_code=400, detail="repository root must be absolute")

    current_fd = os.open(os.sep, flags)
    try:
        for component in parts[1:]:
            next_fd = os.open(component, flags, dir_fd=current_fd)
            os.close(current_fd)
            current_fd = next_fd
        return current_fd
    except OSError as exc:
        with contextlib.suppress(OSError):
            os.close(current_fd)
        raise HTTPException(status_code=400, detail="repository root is unavailable") from exc


def _open_directory_at(parent_fd: int, name: str) -> int | None:
    """Open a child directory without following a symlink or reparse-like link."""
    flags = (
        os.O_RDONLY
        | _O_DIRECTORY
        | _O_NOFOLLOW
        | getattr(os, "O_CLOEXEC", 0)
    )
    try:
        descriptor = os.open(name, flags, dir_fd=parent_fd)
    except OSError:
        return None
    try:
        if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
            os.close(descriptor)
            return None
        return descriptor
    except Exception:
        os.close(descriptor)
        raise


MAX_TREE_ENTRIES = 3000
MAX_TREE_DEPTH = 32


@router.get("/{repository_id}/tree")
def workspace_tree(
    repository_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> dict[str, Any]:
    """Return a bounded, no-follow repository tree snapshot."""
    repo, root = _repository(repository_id, db, user)
    root_fd = _open_directory_path_no_follow(root)
    pending: list[tuple[str, int, int]] = [("", root_fd, 0)]
    entries: list[dict[str, Any]] = []
    visited = 0
    truncated = False

    try:
        while pending and not truncated:
            relative_dir, directory_fd, depth = pending.pop()
            try:
                with os.scandir(directory_fd) as iterator:
                    for entry in iterator:
                        if visited >= MAX_TREE_ENTRIES:
                            truncated = True
                            break
                        visited += 1
                        name = entry.name
                        relative_path = f"{relative_dir}/{name}" if relative_dir else name
                        if _is_sensitive_path(relative_path.split("/")):
                            continue

                        try:
                            info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
                        except OSError:
                            continue
                        if stat.S_ISDIR(info.st_mode):
                            if depth >= MAX_TREE_DEPTH:
                                truncated = True
                                continue
                            child_fd = _open_directory_at(directory_fd, name)
                            if child_fd is not None:
                                pending.append((relative_path, child_fd, depth + 1))
                            continue

                        if stat.S_ISREG(info.st_mode) and info.st_size <= MAX_FILE_BYTES:
                            entries.append({
                                "path": relative_path,
                                "size": info.st_size,
                                "kind": Path(name).suffix.lstrip(".") or "text",
                            })
            except OSError:
                continue
            finally:
                os.close(directory_fd)
    finally:
        for _, descriptor, _ in pending:
            with contextlib.suppress(OSError):
                os.close(descriptor)

    entries.sort(key=lambda item: item["path"])
    return {
        "repository_id": repo.id,
        "root_name": root.name,
        "files": entries,
        "truncated": truncated,
    }

@router.get("/{repository_id}/file")
def workspace_read_file(
    repository_id: str,
    path: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> dict[str, Any]:
    _, root = _repository(repository_id, db, user)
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
