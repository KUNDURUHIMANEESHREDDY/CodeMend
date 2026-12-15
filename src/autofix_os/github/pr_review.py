"""Conservative PR diff review with verified GitHub line anchoring.

No PR code is executed. Rules surface *potential* risks, not proven defects.
Comment publication is opt-in and bound to the exact observed PR head.
"""

from __future__ import annotations

import ast
import base64
import binascii
import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import quote

from autofix_os.github.api import GitHubAPIError

_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA = re.compile(r"^[0-9a-fA-F]{40}$")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_MARKER = re.compile(r"<!-- repofix-review:v1:([0-9a-f]{32}) -->")
_LIMIT_FILES = 300
_LIMIT_COMMENTS = 1000
_LIMIT_FINDINGS = 12
_MAX_PATCH_BYTES = 128 * 1024
_MAX_SOURCE_BYTES = 256 * 1024
_WALKTHROUGH_FILE_ROWS = 20
_CHECK_RUN_NAME = "codemend/review"
_PYTHON_PREFILTER = re.compile(
    r"\b(?:eval|exec|pickle|dill|marshal|mktemp|yaml|subprocess|tempfile)\b"
    r"|shell\s*=\s*True"
    r"|\bos\.(?:system|popen)\s*\("
    r"|create_subprocess_shell"
    r"|verify\s*=\s*False"
    r"|_create_unverified_context"
    r"|\b(?:async\s+)?def\s+\w+\s*\([^\n]*="
    r"|\b(?:load|loads|run|Popen|call|check_call|check_output|system|popen)\s*\("
)

@dataclass(frozen=True)
class ReviewRule:
    rule_id: str
    title: str
    explanation: str
    severity: str = "medium"


REVIEW_RULES: tuple[ReviewRule, ...] = (
    ReviewRule(
        "python-eval",
        "Review dynamic Python evaluation",
        "This added Python line invokes eval(). Verify that its input cannot be "
        "controlled by an untrusted source. This is a potential risk, not a confirmed vulnerability.",
    ),
    ReviewRule(
        "python-exec",
        "Review dynamic Python code execution",
        "This added Python line invokes exec(). Confirm that the executed code is "
        "trusted and cannot be influenced by user or remote input.",
    ),
    ReviewRule(
        "python-shell",
        "Review shell command execution",
        "This added Python line enables shell execution. Check how command arguments "
        "are constructed and whether any untrusted input reaches the shell.",
    ),
    ReviewRule(
        "python-pickle",
        "Review unsafe deserialization",
        "This added Python line deserializes data with pickle, dill or marshal. "
        "Such formats can execute arbitrary code when fed untrusted input.",
        "high",
    ),
    ReviewRule(
        "python-yaml-load",
        "Review YAML deserialization loader",
        "This added Python line calls yaml.load without a safe Loader (or calls "
        "unsafe_load). Use yaml.safe_load or an explicit safe Loader for untrusted documents.",
        "high",
    ),
    ReviewRule(
        "python-tls-verify",
        "Review disabled TLS verification",
        "This added Python line disables TLS certificate verification (verify=False or "
        "an unverified SSL context), which exposes connections to interception.",
    ),
    ReviewRule(
        "python-temp-mktemp",
        "Review insecure temporary file creation",
        "This added Python line uses tempfile.mktemp(), which is subject to race "
        "conditions. Prefer tempfile.NamedTemporaryFile or mkstemp.",
        "medium",
    ),
    ReviewRule(
        "python-mutable-default",
        "Review mutable default argument",
        "This added Python function defines a mutable default value (list, dict or set). "
        "Python evaluates defaults once, so mutations leak between calls.",
        "low",
    ),
    ReviewRule(
        "javascript-eval",
        "Review dynamic JavaScript evaluation",
        "This added JavaScript/TypeScript line invokes eval(). Confirm that its input "
        "is trusted; this rule has not proved an exploit.",
    ),
    ReviewRule(
        "javascript-new-function",
        "Review dynamic Function construction",
        "This added JavaScript/TypeScript line constructs code with new Function(). "
        "Confirm that its input is trusted and cannot be supplied by attackers.",
    ),
    ReviewRule(
        "javascript-child-process",
        "Review shell-capable child process call",
        "This added JavaScript/TypeScript line executes a command through a "
        "shell-capable child_process API. Check how command arguments are built.",
    ),
    ReviewRule(
        "javascript-tls-verify",
        "Review disabled TLS verification",
        "This added JavaScript/TypeScript line disables TLS certificate verification. "
        "Confirm that this is limited to a trusted development environment.",
    ),
    ReviewRule(
        "javascript-innerhtml",
        "Review HTML injection sink",
        "This added JavaScript/TypeScript line writes into an HTML sink "
        "(innerHTML, outerHTML or document.write). Confirm that the data is trusted or escaped.",
        "low",
    ),
)


class ReviewAPI(Protocol):
    def request(self, method: str, path: str, *, body: dict[str, Any] | None = None) -> Any: ...


_SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}
_BLOCK_RANK = {"never": 4, **_SEVERITY_RANK}


@dataclass(frozen=True)
class ReviewFinding:
    rule_id: str
    path: str
    line: int
    title: str
    explanation: str
    fingerprint: str
    severity: str = "medium"

    @property
    def comment_body(self) -> str:
        return (
            f"**CodeMend review · potential issue** — {self.title}\n\n"
            f"{self.explanation}\n\n"
            "Only changed lines are reported. Confirm the surrounding code before acting.\n\n"
            f"<!-- repofix-review:v1:{self.fingerprint} -->"
        )


@dataclass
class ReviewReport:
    repository: str
    number: int
    head_sha: str
    findings: list[ReviewFinding] = field(default_factory=list)
    incomplete_files: list[str] = field(default_factory=list)
    previously_posted: int = 0
    posted: int = 0
    resolved: int = 0
    publish_requested: bool = False
    file_stats: list[dict[str, Any]] = field(default_factory=list)
    walkthrough: str = ""
    review_posted: bool = False
    check_run_posted: bool = False
    check_run_error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "repository": self.repository,
            "pr_number": self.number,
            "head_sha": self.head_sha,
            "status": "partial_review" if self.incomplete_files else "limited_review",
            "scope": "changed-line heuristic checks; no code execution or AI verification",
            "potential_findings": [
                {
                    "rule": x.rule_id,
                    "path": x.path,
                    "line": x.line,
                    "title": x.title,
                    "severity": x.severity,
                }
                for x in self.findings
            ],
            "incomplete_files": self.incomplete_files,
            "files_reviewed": len(self.file_stats),
            "walkthrough": self.walkthrough,
            "previously_posted": self.previously_posted,
            "posted": self.posted,
            "resolved": self.resolved,
            "publish_requested": self.publish_requested,
            "review_posted": self.review_posted,
            "check_run_posted": self.check_run_posted,
            "check_run_error": self.check_run_error,
        }


def _slug(repository: str, number: int) -> str:
    parts = repository.split("/")
    if not _REPO.fullmatch(repository) or any(p in (".", "..") for p in parts):
        raise ValueError("repository must be a valid owner/name slug")
    if not isinstance(number, int) or not 0 < number < 1_000_000_000:
        raise ValueError("PR number must be a positive integer")
    return f"repos/{repository}/pulls/{number}"


def _items(client: ReviewAPI, path: str, *, cap: int) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    pages = cap // 100
    for page in range(1, pages + 1):
        response = client.request("GET", f"{path}?per_page=100&page={page}")
        data = response.body.get("data")
        if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
            raise GitHubAPIError("GitHub returned an invalid paginated response")
        items.extend(data)
        if len(data) < 100:
            return items
    raise GitHubAPIError("GitHub pagination limit reached; review refuses incomplete listing")


def _added_lines(patch: str) -> list[tuple[int, str]]:
    """Map only '+' diff lines to their right-hand GitHub line numbers."""
    right: int | None = None
    lines: list[tuple[int, str]] = []
    for text in patch.splitlines():
        match = _HUNK.match(text)
        if match:
            right = int(match.group(1))
        elif right is None:
            continue
        elif text.startswith("+"):
            lines.append((right, text[1:]))
            right += 1
        elif text.startswith(" "):
            right += 1
        elif text.startswith("-") or text.startswith("\\"):
            continue
    return lines


def _finding(rule: ReviewRule, path: str, line: int, text: str) -> ReviewFinding:
    canonical = " ".join(text.strip().split())
    digest = hashlib.sha256(
        f"{rule.rule_id}\0{path}\0{canonical}".encode("utf-8", "replace")
    ).hexdigest()[:32]
    return ReviewFinding(
        rule.rule_id,
        path,
        line,
        rule.title,
        rule.explanation,
        digest,
        severity=rule.severity,
    )


def apply_severity_floor(
    findings: list[ReviewFinding], severity_floor: str
) -> list[ReviewFinding]:
    """Drop findings below ``severity_floor``; raise on an unknown floor."""
    if severity_floor not in _SEVERITY_RANK:
        raise ValueError("severity_floor must be one of: " + ", ".join(_SEVERITY_RANK))
    floor_rank = _SEVERITY_RANK[severity_floor]
    return [f for f in findings if _SEVERITY_RANK.get(f.severity, 1) >= floor_rank]


def render_review_body(
    repository: str,
    number: int,
    head_sha: str,
    file_stats: list[dict[str, Any]],
    findings: list[ReviewFinding],
    incomplete_files: list[str],
    *,
    walkthrough: bool = True,
) -> str:
    """Return the walkthrough, or a compact summary when walkthroughs are off."""
    if walkthrough:
        return build_walkthrough(
            repository, number, head_sha, file_stats, findings, incomplete_files
        )
    title = f"{repository}#{number}" if number else repository
    files = len({str(f.get("filename")) for f in file_stats})
    return (
        f"## CodeMend advisory review - `{title}` @ `{head_sha[:12]}`\n\n"
        f"**{len(findings)} potential finding(s)** across {files} file(s); "
        f"{len(incomplete_files)} file(s) could not be reviewed. "
        "Heuristic changed-line review; no code was executed and no model verified it. "
        "Human review is required.\n\n"
        "<!-- repofix-review:v1:walkthrough -->"
    )


def build_walkthrough(
    repository: str,
    number: int,
    head_sha: str,
    file_stats: list[dict[str, Any]],
    findings: list[ReviewFinding],
    incomplete_files: list[str],
) -> str:
    """Render the markdown body for the single batched review.

    Deterministic and model-free: file table, finding tally and an explicit
    coverage disclosure. Contains no source excerpts.
    """
    title = f"{repository}#{number}" if number else repository
    lines = [
        f"## CodeMend advisory review - `{title}` @ `{head_sha[:12]}`",
        "",
    ]
    if file_stats:
        total_adds = sum(int(f.get("additions") or 0) for f in file_stats)
        total_dels = sum(int(f.get("deletions") or 0) for f in file_stats)
        lines += [
            f"**{len(file_stats)} file(s) changed** (+{total_adds}/-{total_dels}).",
            "",
            "| File | + | - |",
            "| --- | ---: | ---: |",
        ]
        ranked = sorted(
            file_stats, key=lambda f: int(f.get("changes") or 0), reverse=True
        )[:_WALKTHROUGH_FILE_ROWS]
        for entry in ranked:
            name = str(entry.get("filename", "?")).replace("|", "\\|")
            adds = int(entry.get("additions") or 0)
            dels = int(entry.get("deletions") or 0)
            lines.append(f"| `{name}` | {adds} | {dels} |")
        if len(file_stats) > _WALKTHROUGH_FILE_ROWS:
            lines.append(f"| ...and {len(file_stats) - _WALKTHROUGH_FILE_ROWS} more | | |")
        lines.append("")
    if findings:
        tally: dict[str, int] = {}
        for finding in findings:
            tally[finding.rule_id] = tally.get(finding.rule_id, 0) + 1
        summary = ", ".join(f"{count}x `{rule}`" for rule, count in sorted(tally.items()))
        lines.append(f"**Potential findings (changed lines only):** {summary}.")
    else:
        lines.append("**Potential findings (changed lines only):** none matched by the heuristics.")
    if incomplete_files:
        lines.append(
            f"**Coverage:** {len(incomplete_files)} file(s) could not be reviewed "
            "(no patch or unsupported content) - this is not a clean bill of health."
        )
    lines += [
        "",
        "This is a heuristic changed-line review. No code was executed and no model",
        "verified the findings. Confirm in context before acting; human review is required.",
        "",
        "<!-- repofix-review:v1:walkthrough -->",
    ]
    return "\n".join(lines)


@dataclass(frozen=True)
class _PythonBindings:
    modules: dict[str, str]
    symbols: dict[str, str]


def _python_bindings(tree: ast.AST) -> _PythonBindings:
    """Collect import aliases so resolved call names are stable without execution."""
    modules: dict[str, str] = {}
    symbols: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    modules[alias.asname] = alias.name
                else:
                    root = alias.name.split(".")[0]
                    modules[root] = root
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            for alias in node.names:
                if alias.name != "*":
                    symbols[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return _PythonBindings(modules, symbols)


def _dotted_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted_name(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


def _resolved_call_name(func: ast.AST, bindings: _PythonBindings) -> str | None:
    if isinstance(func, ast.Name):
        return bindings.symbols.get(func.id, func.id)
    chain: list[str] = []
    node = func
    while isinstance(node, ast.Attribute):
        chain.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    base = bindings.modules.get(node.id, node.id)
    return ".".join([base, *reversed(chain)])


def _yaml_loader_is_safe(expr: ast.AST) -> bool:
    name = _dotted_name(expr)
    if name is None:
        return False
    return name.rsplit(".", 1)[-1] in {
        "SafeLoader",
        "CSafeLoader",
        "BaseLoader",
        "CBaseLoader",
    }


def _python_call_rule_hits(
    node: ast.Call, bindings: _PythonBindings
) -> list[tuple[int, str]]:
    name = _resolved_call_name(node.func, bindings)
    if name is None:
        return []
    hits: list[tuple[int, str]] = []
    if name == "eval":
        hits.append((node.lineno, "python-eval"))
    if name == "exec":
        hits.append((node.lineno, "python-exec"))
    if name in {"os.system", "os.popen", "asyncio.create_subprocess_shell"}:
        hits.append((node.lineno, "python-shell"))
    if name in {
        "subprocess.run",
        "subprocess.Popen",
        "subprocess.call",
        "subprocess.check_call",
        "subprocess.check_output",
    }:
        for keyword in node.keywords:
            if (
                keyword.arg == "shell"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value is True
            ):
                hits.append((keyword.value.lineno, "python-shell"))
    if name in {
        "pickle.load",
        "pickle.loads",
        "dill.load",
        "dill.loads",
        "marshal.load",
        "marshal.loads",
    }:
        hits.append((node.lineno, "python-pickle"))
    if name == "yaml.unsafe_load":
        hits.append((node.lineno, "python-yaml-load"))
    elif name == "yaml.load":
        loader = next(
            (keyword.value for keyword in node.keywords if keyword.arg == "Loader"),
            None,
        )
        if loader is None or not _yaml_loader_is_safe(loader):
            hits.append((node.lineno, "python-yaml-load"))
    if name == "ssl._create_unverified_context":
        hits.append((node.lineno, "python-tls-verify"))
    for keyword in node.keywords:
        if (
            keyword.arg == "verify"
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value is False
        ):
            hits.append((keyword.value.lineno, "python-tls-verify"))
    if name == "tempfile.mktemp":
        hits.append((node.lineno, "python-temp-mktemp"))
    return hits


def _is_mutable_default(expr: ast.expr, bindings: _PythonBindings) -> bool:
    if isinstance(expr, (ast.List, ast.Dict, ast.Set)):
        return True
    if isinstance(expr, ast.Call):
        return _resolved_call_name(expr.func, bindings) in {"list", "dict", "set"}
    return False


def _has_mutable_default(
    node: ast.FunctionDef | ast.AsyncFunctionDef, bindings: _PythonBindings
) -> bool:
    defaults = [
        *node.args.defaults,
        *(default for default in node.args.kw_defaults if default is not None),
    ]
    return any(_is_mutable_default(default, bindings) for default in defaults)


def _python_tree_rule_lines(tree: ast.AST) -> set[tuple[int, str]]:
    bindings = _python_bindings(tree)
    matches: set[tuple[int, str]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            matches.update(_python_call_rule_hits(node, bindings))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _has_mutable_default(
            node, bindings
        ):
            matches.add((node.lineno, "python-mutable-default"))
    return matches


def _parse_python_line(stripped: str) -> ast.AST | None:
    try:
        return ast.parse(stripped)
    except SyntaxError:
        pass
    wrapped = "def _review_context():\n    " + stripped
    if stripped.rstrip().endswith(":"):
        wrapped += "\n        pass"
    try:
        return ast.parse(wrapped)
    except SyntaxError:
        return None


def _python_rule_ids(text: str) -> set[str]:
    """Parse a single added Python line as syntax, never execute it.

    Lines that cannot be parsed alone are conservatively skipped. This
    avoids flagging quoted test fixtures and rule-description strings.
    """
    stripped = text.strip().lstrip("\ufeff")
    if not stripped:
        return set()
    tree = _parse_python_line(stripped)
    if tree is None:
        return set()
    return {rule_id for _, rule_id in _python_tree_rule_lines(tree)}


def _python_file_rule_lines(source: str) -> set[tuple[int, str]]:
    """Extract real call nodes from the exact PR-head Python file, without running it."""
    # A leading UTF-8 BOM is legal in Python source, but compile() rejects it.
    # Strip only the BOM character; it rides line 1, so line numbers are unchanged.
    if source.startswith("\ufeff"):
        source = source[1:]
    return _python_tree_rule_lines(ast.parse(source))


def _pr_head_source(client: ReviewAPI, repository: str, path: str, sha: str) -> str | None:
    """Fetch UTF-8 source by exact SHA; return None for unsupported source formats."""
    if not path or path.startswith("/") or ".." in path.split("/"):
        return None
    escaped_path = quote(path, safe="/")
    data = client.request(
        "GET", f"repos/{repository}/contents/{escaped_path}?ref={sha}"
    ).body
    content = data.get("content")
    if data.get("encoding") != "base64" or not isinstance(content, str):
        return None
    try:
        encoded = "".join(content.split()).encode("ascii")
        if len(encoded) > (_MAX_SOURCE_BYTES * 4 // 3) + 8:
            return None
        decoded = base64.b64decode(encoded, validate=True)
        if len(decoded) > _MAX_SOURCE_BYTES:
            return None
        return decoded.decode("utf-8")
    except (UnicodeError, ValueError, binascii.Error):
        return None


_DIRECT_JS_EVAL = re.compile(
    r"^(?:(?:return|await)\s+|(?:const|let|var)\s+[\w$]+\s*=\s*|[\w$]+\s*=\s*)?eval\s*\("
)
_DIRECT_JS_NEW_FUNCTION = re.compile(
    r"^(?:(?:return|await)\s+|(?:const|let|var)\s+[\w$]+\s*=\s*|[\w$]+\s*=\s*)?"
    r"new\s+Function\s*\("
)
_JS_CHILD_PROCESS = re.compile(
    r"\bchild_process\s*\.\s*exec(?:Sync)?\s*\(|\bexecSync\s*\("
)
_JS_TLS_VERIFY = re.compile(
    r"\brejectUnauthorized\s*:\s*false\b"
    r"|NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*['\"]?0['\"]?"
)
_JS_INNERHTML = re.compile(
    r"^(?:(?:return|await)\s+)?[\w$.\[\]()'\"]+\.(?:innerHTML|outerHTML)\s*\+?="
    r"|^document\s*\.\s*write\s*\("
)


def _javascript_rule_ids(text: str) -> set[str]:
    """Narrow direct-sink heuristics for added JS/TS lines; not a full parser."""
    stripped = text.strip()
    matched: set[str] = set()
    if _DIRECT_JS_EVAL.search(stripped):
        matched.add("javascript-eval")
    if _DIRECT_JS_NEW_FUNCTION.search(stripped):
        matched.add("javascript-new-function")
    if _JS_CHILD_PROCESS.search(stripped):
        matched.add("javascript-child-process")
    if _JS_TLS_VERIFY.search(stripped):
        matched.add("javascript-tls-verify")
    if _JS_INNERHTML.search(stripped):
        matched.add("javascript-innerhtml")
    return matched


def inspect_patch(
    path: str, patch: str, *, file_source: str | None = None
) -> list[ReviewFinding]:
    """Rules inspect added lines only; Python syntax is parsed without execution."""
    if not path or path.startswith("/") or ".." in path.split("/"):
        return []
    suffix = path.rsplit(".", 1)[-1].lower()
    added = _added_lines(patch)
    full_rules: set[tuple[int, str]] | None = None
    if suffix == "py" and file_source is not None:
        source_lines = file_source.splitlines()
        for line_number, text in added:
            if line_number < 1 or line_number > len(source_lines):
                raise ValueError("PR patch line is outside exact-head source")
            if source_lines[line_number - 1] != text:
                raise ValueError("PR patch does not match exact-head source")
        full_rules = _python_file_rule_lines(file_source)

    findings: list[ReviewFinding] = []
    for line_number, text in added:
        if text.lstrip().startswith(("#", "//", "*", "/*")):
            continue
        if suffix == "py":
            matched_rules = (
                {rule_id for source_line, rule_id in full_rules if source_line == line_number}
                if full_rules is not None
                else _python_rule_ids(text)
            )
        elif suffix in {"js", "jsx", "ts", "tsx", "mjs", "cjs"}:
            matched_rules = _javascript_rule_ids(text)
        else:
            continue
        for rule in REVIEW_RULES:
            if rule.rule_id in matched_rules:
                findings.append(_finding(rule, path, line_number, text))
    return findings


def review_pull_request(
    client: ReviewAPI,
    repository: str,
    number: int,
    *,
    publish: bool = False,
    max_findings: int | None = None,
    severity_floor: str = "low",
    block_on: str = "never",
    walkthrough: bool = True,
) -> ReviewReport:
    """Review GitHub PR metadata and diff, optionally publish bounded inline comments.

    No checkout, code execution, branch pushes, merges or default-branch changes.
    Existing comment markers are checked before posting. A changed head fails closed.
    """
    base_path = _slug(repository, number)
    pr = client.request("GET", base_path).body
    if pr.get("state") != "open":
        raise GitHubAPIError("PR is not open; review refused")
    head = pr.get("head")
    sha = head.get("sha") if isinstance(head, dict) else None
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise GitHubAPIError("PR did not provide an exact head SHA")
    if pr.get("changed_files", 0) > _LIMIT_FILES:
        raise GitHubAPIError("PR exceeds safe changed-file review limit")

    report = ReviewReport(repository, number, sha, publish_requested=publish)
    files = _items(client, f"{base_path}/files", cap=_LIMIT_FILES)
    for file in files:
        path = file.get("filename")
        patch = file.get("patch")
        status = file.get("status")
        if isinstance(path, str):
            report.file_stats.append(
                {
                    "filename": path,
                    "status": status if isinstance(status, str) else "modified",
                    "additions": file.get("additions") if isinstance(file.get("additions"), int) else 0,
                    "deletions": file.get("deletions") if isinstance(file.get("deletions"), int) else 0,
                    "changes": file.get("changes") if isinstance(file.get("changes"), int) else 0,
                }
            )
        if status == "removed":
            continue
        if not isinstance(path, str):
            raise GitHubAPIError("PR file is missing a path")
        if not isinstance(patch, str) or len(patch.encode("utf-8")) > _MAX_PATCH_BYTES:
            report.incomplete_files.append(path)
            continue
        if not _HUNK.search(patch):
            report.incomplete_files.append(path)
            continue
        source: str | None = None
        if path.endswith(".py") and _PYTHON_PREFILTER.search(patch):
            # A changed line could be a docstring or quoted fixture. Inspect
            # the full file AST at the pinned commit before reporting a finding.
            source = _pr_head_source(client, repository, path, sha)
            if source is None:
                report.incomplete_files.append(path)
                continue
        try:
            report.findings.extend(inspect_patch(path, patch, file_source=source))
        except (SyntaxError, ValueError):
            report.incomplete_files.append(path)

    if block_on not in _BLOCK_RANK:
        raise ValueError("block_on must be one of: " + ", ".join(_BLOCK_RANK))
    report.findings = list({finding.fingerprint: finding for finding in report.findings}.values())
    all_fingerprints = {finding.fingerprint for finding in report.findings}
    report.findings = apply_severity_floor(report.findings, severity_floor)
    limit = max_findings if max_findings is not None else _LIMIT_FINDINGS
    report.findings = report.findings[: max(0, limit)]
    comments = _items(client, f"{base_path}/comments", cap=_LIMIT_COMMENTS)
    seen: set[str] = set()
    marker_comments: dict[str, list[tuple[int, str]]] = {}
    for comment in comments:
        body = comment.get("body")
        if not isinstance(body, str):
            continue
        comment_id = comment.get("id")
        comment_path = comment.get("path")
        for marker in _MARKER.findall(body):
            seen.add(marker)
            if (
                isinstance(comment_id, int)
                and isinstance(comment_path, str)
                and "**Resolved**" not in body
            ):
                marker_comments.setdefault(marker, []).append((comment_id, comment_path))
    report.previously_posted = sum(f.fingerprint in seen for f in report.findings)
    report.walkthrough = render_review_body(
        repository,
        number,
        sha,
        report.file_stats,
        report.findings,
        report.incomplete_files,
        walkthrough=walkthrough,
    )

    if not publish:
        return report
    new_findings = [f for f in report.findings if f.fingerprint not in seen]
    incomplete = set(report.incomplete_files)
    stale_comments = [
        comment_id
        for marker, refs in marker_comments.items()
        if marker not in all_fingerprints
        for comment_id, comment_path in refs
        if comment_path not in incomplete
    ]
    if not new_findings and not stale_comments:
        # Nothing new to say: stay silent rather than post an empty review.
        return report
    # One revalidation, then one batched write: the review is atomic, so a
    # head that moved mid-run can never split old and new comments.
    live = client.request("GET", base_path).body
    live_head = live.get("head")
    if (
        live.get("state") != "open"
        or not isinstance(live_head, dict)
        or live_head.get("sha") != sha
    ):
        raise GitHubAPIError("PR head changed during review; refusing to post")
    if new_findings:
        review_body = {
            "body": report.walkthrough,
            "event": "COMMENT",
            "commit_id": sha,
            "comments": [
                {"path": f.path, "line": f.line, "side": "RIGHT", "body": f.comment_body}
                for f in new_findings
            ],
        }
        result = client.request("POST", f"{base_path}/reviews", body=review_body)
        if result.status not in (200, 201):
            raise GitHubAPIError("GitHub did not confirm the review was created")
        report.posted = len(new_findings)
        report.review_posted = True
    for comment_id in stale_comments:
        original = next(
            comment["body"]
            for comment in comments
            if comment.get("id") == comment_id and isinstance(comment.get("body"), str)
        )
        resolved = (
            f"**Resolved** — this finding no longer applies at `{sha[:12]}`.\n\n{original}"
        )
        response = client.request(
            "PATCH",
            f"repos/{repository}/pulls/comments/{comment_id}",
            body={"body": resolved},
        )
        if getattr(response, "status", 200) not in (200, 201):
            raise GitHubAPIError("GitHub did not confirm the stale comment resolution")
        report.resolved += 1
    blocking = block_on != "never" and any(
        _SEVERITY_RANK.get(f.severity, 1) >= _SEVERITY_RANK[block_on] for f in report.findings
    )
    check_body = {
        "name": _CHECK_RUN_NAME,
        "head_sha": sha,
        "status": "completed",
        "conclusion": "failure" if blocking else "neutral",
        "output": {
            "title": "CodeMend advisory review",
            "summary": (
                f"{len(report.findings)} potential finding(s) across "
                f"{len({f.path for f in report.findings})} file(s); "
                f"{len(report.incomplete_files)} file(s) could not be reviewed. "
                "Advisory only; no code was executed."
            ),
        },
    }
    try:
        check = client.request("POST", f"repos/{repository}/check-runs", body=check_body)
        if check.status not in (200, 201):
            raise GitHubAPIError(f"GitHub did not confirm the check run (HTTP {check.status})")
    except GitHubAPIError as exc:
        # The review is already public at this point; a refused check run must not
        # fail the command. Personal OAuth tokens cannot create check runs at all
        # (HTTP 403: only GitHub App credentials may) — record the miss instead.
        report.check_run_error = str(exc)
    else:
        report.check_run_posted = True
    return report
