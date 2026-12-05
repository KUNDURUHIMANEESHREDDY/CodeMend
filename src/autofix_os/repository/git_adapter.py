"""Local Git repository adapter (read-only operations for Phase 1)."""

from __future__ import annotations

import contextlib
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from autofix_os.security.redaction import safe_subprocess_message


class GitError(Exception):
    """Raised when a git command fails."""


#: A hunk header: ``@@ -12,7 +12,9 @@`` plus whatever context follows.
_HUNK_HEADER = re.compile(r"^@@ -(?P<old_start>\d+)(?:,\d+)? \+(?P<new_start>\d+)(?:,\d+)? @@")


def _is_context_line(line: str) -> bool:
    """True for a context line, including the empty line some tools write."""
    return line.startswith(" ") or line == ""


def _recount_hunk_headers(lines: list[str]) -> list[str]:
    """Rewrite every hunk header's line counts from the hunk body."""
    out: list[str] = []
    index = 0
    while index < len(lines):
        header = _HUNK_HEADER.match(lines[index])
        if header is None:
            out.append(lines[index])
            index += 1
            continue
        end = index + 1
        while end < len(lines) and _HUNK_HEADER.match(lines[end]) is None:
            end += 1
        body = lines[index + 1 : end]
        old = sum(1 for line in body if _is_context_line(line) or line.startswith("-"))
        new = sum(1 for line in body if _is_context_line(line) or line.startswith("+"))
        tail = lines[index][header.end() :]
        out.append(
            f"@@ -{header.group('old_start')},{old} "
            f"+{header.group('new_start')},{new} @@{tail}"
        )
        out.extend(body)
        index = end
    return out


def normalize_patch_diff(diff_text: str) -> str:
    """Return *diff_text* with every hunk header's counts matching its body.

    A diff that a model wrote rarely has the right line counts in its hunk
    headers, and git rejects such a hunk as "corrupt" even when every
    context line matches the file exactly. The counts are therefore fixed
    here, from the hunk body, before git sees the patch.

    The counting is done PER FILE. Git's own ``--recount`` decides where a
    hunk ends by the line prefixes, so the ``---`` header of the next file
    reads as a removed line and the hunk swallows the file boundary: a diff
    with several files and no context lines -- what a model writes -- then
    does not apply at all.

    Nothing about which lines a patch touches changes: the context lines
    still have to match, so a patch that does not belong where it claims
    still fails to apply.
    """
    lines = diff_text.splitlines(keepends=True)
    starts = [
        index
        for index in range(len(lines) - 1)
        if lines[index].startswith("--- ") and lines[index + 1].startswith("+++ ")
    ]
    if not starts:
        return diff_text
    sections: list[list[str]] = []
    if starts[0] > 0:
        sections.append(lines[: starts[0]])
    for number, start in enumerate(starts):
        end = starts[number + 1] if number + 1 < len(starts) else len(lines)
        sections.append(lines[start:end])
    counted: list[str] = []
    for section in sections:
        counted.extend(_recount_hunk_headers(section))
    return "".join(counted)


def _run(args: list[str], cwd: Path, timeout: int = 30, text: bool = True) -> str:
    """Run a git command in *cwd* and return its stdout as text.

    Text mode is the default on purpose. A bytes result once reached the run
    record and broke JSON serialisation, and made the verification engine
    compare a bytes SHA against a str base commit -- so every candidate was
    judged stale. Every caller either wants text or ignores the output.

    In text mode the decoding is explicit: the locale encoding (cp1252 on
    some Windows hosts) cannot decode every byte a child may write, and a
    strict decode kills the reader thread -- the exception never reaches the
    caller, the captured output is silently truncated, and the caller acts on
    half the truth. ``errors="replace"`` costs the undecodable byte and
    nothing else.
    """
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=text,
            encoding="utf-8" if text else None,
            errors="replace" if text else None,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitError("git executable not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"git command timed out: {' '.join(args)}") from exc
    stderr = proc.stderr
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise GitError(
            safe_subprocess_message(stderr)
            or f"git failed: {' '.join(safe_subprocess_message(arg) for arg in args)}"
        )
    stdout: str | bytes = proc.stdout
    if isinstance(stdout, bytes):
        return stdout.decode("utf-8", errors="replace")
    return stdout


@dataclass
class RepoStatus:
    is_git_repo: bool
    head_sha: str | None
    branch: str | None
    is_dirty: bool
    changed_files: list[str]


#: Config entries through which git runs a program named by the repository.
#: Matching is on the parsed key, not on the file text: git spells a filter
#: driver as ``[filter "x"] clean = ...``, so substring search on the raw file
#: both misses entries and invents them.
_EXEC_KEY_PREFIXES = (
    "filter.",
    "hook.",
    "mergetool.",
    "difftool.",
    "alias.",
    "include.",
    "includeif.",
    "uploadpack.",
    "receivepack.",
    "credential.",
    "pager.",
)
_EXEC_KEY_EXACT = frozenset(
    {
        "diff.external",
        "core.hookspath",
        "core.fsmonitor",
        "core.pager",
        "core.sshcommand",
        "core.gitproxy",
        "core.editor",
        "core.askpass",
        "sequence.editor",
    }
)
_EXEC_KEY_SUFFIXES = (".command", ".driver", ".cmd", ".clean", ".smudge", ".process")

_config_checked: set[tuple[str, int, int]] = set()


def _git_config_path(work_dir: Path) -> Path | None:
    """The config git honours in ``work_dir``, which may be a secondary worktree.

    In a worktree ``.git`` is a file holding ``gitdir: <path>`` rather than a
    directory, so the real config lives under the pointed-at admin dir.
    """
    entry = work_dir / ".git"
    if entry.is_dir():
        return entry / "config"
    if entry.is_file():
        try:
            text = entry.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return None
        if text.startswith("gitdir:"):
            admin = Path(text.split(":", 1)[1].strip())
            # A linked worktree carries a ``commondir`` file pointing at the
            # main admin dir, which is where the one config really lives.
            marker = admin / "commondir"
            if marker.is_file():
                with contextlib.suppress(OSError):
                    return (admin / marker.read_text(encoding="utf-8").strip()) / "config"
            return admin / "config"
    return None


def _config_keys(config: Path) -> list[str]:
    """Parsed ``key=value`` names from a git config file, lower-cased.

    ``git config --list`` does the parsing, so a filter section, a quoted
    subsection and a multi-valued key are all read the way git reads them.
    """
    try:
        proc = subprocess.run(
            ["git", "config", "--file", str(config), "--list", "-z"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise GitError(f"git config could not be read from {config}: {exc}") from exc
    if proc.returncode != 0:
        # Fail closed. An unreadable or unparsable config is indistinguishable
        # from a hostile one, and answering "safe" here is exactly how this
        # guard gets bypassed under load or on a corrupt file.
        raise GitError(
            f"git config could not be read from {config}: "
            + (safe_subprocess_message(proc.stderr) or f"git exited {proc.returncode}")
        )
    return [item.split("\n", 1)[0].lower() for item in proc.stdout.split("\0") if item]


def _runs_a_program(entry: str) -> bool:
    return (
        entry in _EXEC_KEY_EXACT
        or entry.startswith(_EXEC_KEY_PREFIXES)
        or entry.endswith(_EXEC_KEY_SUFFIXES)
    )


def assert_safe_git_config(work_dir: Path) -> None:
    """Refuse a repository whose own config can execute a program on this host.

    The repository under repair is untrusted, but git trusts its config:
    ``filter.*`` drivers run on checkout and add, ``diff.external`` replaces
    diff, ``core.hooksPath`` redirects hooks, and ``uploadpack``/``receivepack``
    name programs run on the other side of a transfer. That is code execution
    chosen by the thing being repaired, so it is refused instead of honoured.
    """
    config = _git_config_path(work_dir)
    if config is None:
        return
    try:
        stat = config.stat()
    except OSError:
        return
    key = (str(config), stat.st_mtime_ns, stat.st_size)
    if key in _config_checked:
        return
    for entry in _config_keys(config):
        if _runs_a_program(entry):
            raise GitError(
                f"Refusing to operate on {work_dir}: its .git/config sets '{entry}', "
                "which lets the repository run a program on this host. Remove that "
                "section, or scan a fresh clone."
            )
    # Only a clean config is remembered; a refused one must keep refusing.
    _config_checked.add(key)


def is_git_repo(path: Path) -> bool:
    if not path.exists() or not path.is_dir():
        return False
    try:
        out = _run(["rev-parse", "--is-inside-work-tree"], cwd=path, timeout=10, text=True)
    except GitError:
        return False
    return out.strip() == "true"


def get_head_sha(path: Path) -> str | None:
    if not is_git_repo(path):
        return None
    try:
        # text=True: the SHA is returned to callers as a string and is later
        # persisted as JSON. Reading it as bytes made every scan fail when it
        # serialised the run record.
        return _run(["rev-parse", "HEAD"], cwd=path, timeout=10, text=True).strip()
    except GitError:
        return None


def get_branch(path: Path) -> str | None:
    if not is_git_repo(path):
        return None
    try:
        out = _run(["rev-parse", "--abbrev-ref", "HEAD"], cwd=path, timeout=10, text=True).strip()
    except GitError:
        return None
    if out == "HEAD":
        return None  # detached
    return out


def get_status(path: Path) -> RepoStatus:
    assert_safe_git_config(path)
    if not is_git_repo(path):
        return RepoStatus(is_git_repo=False, head_sha=None, branch=None, is_dirty=False, changed_files=[])
    head = get_head_sha(path)
    branch = get_branch(path)
    try:
        out = _run(["status", "--porcelain"], cwd=path, timeout=10, text=True)
    except GitError:
        return RepoStatus(is_git_repo=False, head_sha=None, branch=None, is_dirty=False, changed_files=[])
    changed: list[str] = []
    for line in out.splitlines():
        if not line.strip():
            continue
        # porcelain format: XY path (or XY orig -> new)
        parts = line.strip().split(maxsplit=1)
        if len(parts) == 2:
            changed.append(parts[1].split(" -> ")[-1])
    return RepoStatus(
        is_git_repo=True,
        head_sha=head,
        branch=branch,
        is_dirty=bool(changed),
        changed_files=changed,
    )


def list_tracked_files(path: Path, timeout: int = 30) -> list[str]:
    assert_safe_git_config(path)
    if not is_git_repo(path):
        return []
    try:
        out = _run(["ls-files"], cwd=path, timeout=timeout, text=True)
    except GitError:
        return []
    return [line for line in out.splitlines() if line.strip()]

#: Fixed, read-only inspection commands exposed by the authenticated workspace API.
#: Keeping this allowlist in the repository adapter ensures Git is the only host
#: process boundary used for repository inspection; callers cannot supply argv.
_READ_ONLY_INSPECTION_COMMANDS: dict[str, tuple[str, ...]] = {
    "status": ("status", "--short", "--branch"),
    "diff-stat": ("diff", "--stat"),
    "diff": ("diff", "--no-ext-diff", "--", "."),
    "head": ("log", "-1", "--oneline", "--decorate"),
}


def inspect_repository(path: Path, action: str, timeout: int = 8) -> tuple[int, str, str]:
    """Run one fixed, read-only Git inspection command in a validated checkout.

    The repository's own Git config is checked before Git is invoked, preventing
    repository-selected helpers, pagers, filters, or external diff programs from
    becoming a host execution path. Output is bounded before it reaches the API.
    """
    args = _READ_ONLY_INSPECTION_COMMANDS.get(action)
    if args is None:
        raise GitError(f"unsupported read-only inspection action: {action}")
    if not 1 <= timeout <= 30:
        raise GitError("Git inspection timeout must be between 1 and 30 seconds")
    assert_safe_git_config(path)
    if not is_git_repo(path):
        raise GitError("registered workspace is not a valid Git checkout")
    try:
        proc = subprocess.run(
            ["git", "--no-pager", *args],
            cwd=str(path),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            shell=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise GitError(f"Git inspection command failed or timed out: {exc}") from exc
    return proc.returncode, proc.stdout[-30_000:], proc.stderr[-5_000:]

def _branch_tip(repo_path: Path, branch: str) -> str | None:
    try:
        return _run(
            ["rev-parse", "--verify", f"refs/heads/{branch}"], cwd=repo_path, timeout=10, text=True
        ).strip()
    except GitError:
        return None


def _branch_is_checked_out(repo_path: Path, branch: str) -> bool:
    try:
        out = _run(["worktree", "list", "--porcelain"], cwd=repo_path, timeout=10, text=True)
    except GitError:
        return True  # cannot prove it is unused: fail closed
    return any(line.strip() == f"branch refs/heads/{branch}" for line in out.splitlines())


def create_worktree(repo_path: Path, branch: str, target_dir: Path, base_sha: str | None = None) -> Path:
    assert_safe_git_config(repo_path)
    """Create a Git worktree for isolated repair. Returns target_dir."""
    base = base_sha or get_head_sha(repo_path)
    if base is None:
        raise GitError("cannot determine base commit")
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    # A branch may be left behind by an aborted prior attempt. Reclaim only a
    # branch this tool could have created (autofix/* name) that still points at
    # the requested base and is not checked out anywhere. Anything else is user
    # state: fail closed instead of destroying it.
    existing = _branch_tip(repo_path, branch)
    if existing is not None:
        if not branch.startswith("autofix/") or existing != base:
            raise GitError(
                f"Branch '{branch}' already exists at {existing[:12]} and was not "
                "created by CodeMend; refusing to delete it"
            )
        if _branch_is_checked_out(repo_path, branch):
            raise GitError(
                f"Branch '{branch}' is checked out in another worktree; refusing to delete it"
            )
        _run(["branch", "-D", branch], cwd=repo_path, timeout=10)
    # worktree add performs the initial checkout. Apply the LF overrides to
    # that command itself: setting them only on the later checkout is too late
    # on Windows, where the first checkout can write CRLF and leave the index
    # believing the worktree is clean, so the second checkout does not rewrite
    # those bytes. The command-scoped config keeps the user's repository config
    # untouched.
    _run(
        [
            "-c",
            "core.autocrlf=false",
            "-c",
            "core.eol=lf",
            "worktree",
            "add",
            "-b",
            branch,
            str(target_dir),
            base,
        ],
        cwd=repo_path,
        timeout=60,
    )
    # Check out with LF regardless of the user's core.autocrlf. A patch created
    # in this worktree must apply byte-for-byte in verification and publication
    # clones; on Windows autocrlf otherwise writes CRLF here while git diff
    # records LF, so `git apply` rejects the context. `-c` keeps the user's repo
    # config untouched.
    _run(
        ["-c", "core.autocrlf=false", "-c", "core.eol=lf", "checkout", "-f", "--", "."],
        cwd=target_dir,
        timeout=60,
    )
    return target_dir


def remove_worktree(repo_path: Path, target_dir: Path) -> None:
    # Validate worktree directory ownership before cleanup
    if not target_dir.name.startswith("repair-") and "autofix" not in target_dir.name.lower():
        raise GitError(f"Refusing to remove worktree not owned by CodeMend: {target_dir}")
    with contextlib.suppress(GitError):
        _run(["worktree", "remove", "--force", str(target_dir)], cwd=repo_path, timeout=60)
    # prune
    with contextlib.suppress(GitError):
        _run(["worktree", "prune"], cwd=repo_path, timeout=30)


def apply_patch_to_new_branch(repo_path: Path, patch_diff: str, new_branch: str, base_sha: str) -> str:
    assert_safe_git_config(repo_path)
    """Safely apply verified patch to a newly created branch without touching the user's working tree."""
    status = get_status(repo_path)
    if not status.is_git_repo:
        raise GitError("Target directory is not a Git repository")

    # Verify branch does not already exist
    try:
        _run(["rev-parse", "--verify", f"refs/heads/{new_branch}"], cwd=repo_path, timeout=10)
        branch_exists = True
    except GitError:
        branch_exists = False

    if branch_exists:
        raise GitError(f"Branch '{new_branch}' already exists. Refusing to overwrite.")

    import tempfile
    temp_dir = Path(tempfile.mkdtemp(prefix="autofix-apply-"))
    committed = False
    try:
        # Create an isolated temporary worktree pointing to base_sha on the new branch
        create_worktree(repo_path, new_branch, temp_dir, base_sha)

        # Apply the patch diff in the temporary worktree. Pass bytes: text-mode
        # stdin translates "\n" to "\r\n" on Windows, so git apply would see CR
        # in every context line and reject the patch against the LF worktree.
        # surrogateescape preserves non-UTF-8 source bytes captured by generate_diff.
        apply_proc = subprocess.run(
            ["git", "apply", "--whitespace=nowarn", "-"],
            cwd=str(temp_dir),
            input=normalize_patch_diff(patch_diff).encode("utf-8", "surrogateescape"),
            capture_output=True,
            timeout=30,
            check=False,
        )
        if apply_proc.returncode != 0:
            stderr = safe_subprocess_message(apply_proc.stderr.decode("utf-8", "replace"))
            raise GitError(f"Failed to apply patch to new branch: {stderr}")

        # Stage and commit
        subprocess.run(["git", "add", "."], cwd=str(temp_dir), check=True)
        commit_msg = f"CodeMend: verified repair patch\n\nBase commit: {base_sha}\nApplied via CodeMend."
        subprocess.run(["git", "commit", "-m", commit_msg], cwd=str(temp_dir), check=True)

        new_sha = get_head_sha(temp_dir) or ""
        committed = True
        return new_sha
    finally:
        remove_worktree(repo_path, temp_dir)
        import shutil
        if temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)
        # A failed apply must not leave the branch it created behind, or the
        # next attempt with the same name fails with 'already exists'.
        if not committed:
            _run(["branch", "-D", new_branch], cwd=repo_path, timeout=10)



_WORKSPACE_GIT_ACTIONS: dict[str, list[str]] = {
    "status": ["status", "--short", "--branch"],
    "diff-stat": ["diff", "--stat"],
    "diff": ["diff", "--no-ext-diff", "--", "."],
    "head": ["log", "-1", "--oneline", "--decorate"],
}


def run_workspace_git_action(repo_path: Path, action: str, *, timeout: int = 8) -> str:
    """Run one fixed, read-only Git inspection action for the workspace API.

    Keep process creation inside this adapter: repository-controlled code must
    never gain a new host-process call site. The selected commands are built-in
    Git read operations, use an argument array, and run only after the local
    repository config has been checked for program-executing settings.
    """
    command = _WORKSPACE_GIT_ACTIONS.get(action)
    if command is None:
        raise ValueError("unsupported workspace Git action")
    assert_safe_git_config(repo_path)
    return _run(["--no-pager", *command], cwd=repo_path, timeout=timeout, text=True)
