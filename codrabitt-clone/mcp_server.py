#!/usr/bin/env python3
"""
GitHub MCP Server - Model Context Protocol server for GitHub operations.

Authentication:
    Uses the GitHub CLI (`gh`) which is already authenticated on this machine
    via `gh auth login`. No Personal Access Token and no OAuth App registration
    required — it reuses your existing `gh auth` session.

Usage:
    python mcp_server.py                    # stdio transport (default)
"""

import asyncio
import sys
import json
import shutil
import subprocess
from typing import Any, Dict, List, Optional

from mcp.server.mcpserver import MCPServer
from mcp.server.stdio import stdio_server
from mcp_types import TextContent


def _gh_available() -> bool:
    return shutil.which("gh") is not None


def _gh_auth_status() -> Dict[str, Any]:
    """Check gh CLI authentication status."""
    try:
        result = subprocess.run(
            ["gh", "auth", "status"],
            capture_output=True, text=True, timeout=10,
        )
        return {
            "available": _gh_available(),
            "authenticated": result.returncode == 0,
            "stdout": result.stdout.strip(),
            "stderr": result.stderr.strip(),
        }
    except Exception as exc:
        return {
            "available": _gh_available(),
            "authenticated": False,
            "error": str(exc),
        }


def _gh_api(path: str, method: str = "GET", fields: Optional[Dict[str, str]] = None) -> Any:
    """Make a GitHub API call via `gh api`."""
    cmd = ["gh", "api", path]
    if method != "GET":
        cmd.extend(["-X", method])
    if fields:
        for key, value in fields.items():
            cmd.extend(["-f", f"{key}={value}"])
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise Exception(f"gh api failed ({result.returncode}): {result.stderr.strip()}")
    output = result.stdout.strip()
    if not output:
        return {}
    return json.loads(output)


def _gh_command(args: List[str]) -> str:
    """Run an arbitrary `gh` command and return stdout."""
    result = subprocess.run(["gh"] + args, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise Exception(f"gh {' '.join(args)} failed ({result.returncode}): {result.stderr.strip()}")
    return result.stdout.strip()


def _require_gh() -> None:
    if not _gh_available():
        raise Exception("GitHub CLI (`gh`) not found on this machine. Install it: https://cli.github.com/")
    auth = _gh_auth_status()
    if not auth["authenticated"]:
        raise Exception("Not authenticated with GitHub CLI. Run `gh auth login` to authenticate, then try again.")


# ── MCP Server ──────────────────────────────────────────────────────────────

server = MCPServer(
    name="github-mcp-server",
    title="GitHub MCP Server",
    description="GitHub operations via `gh` CLI authentication (no token or OAuth app needed)",
)


async def github_auth_status() -> str:
    """Check GitHub authentication status via `gh auth status`"""
    _require_gh()
    auth = _gh_auth_status()
    return json.dumps({
        "initialized": True,
        "auth_method": "gh_cli_oauth",
        "authenticated": True,
        "details": auth,
    }, indent=2)


async def github_get_repo(owner: str, repo: str) -> str:
    """Get information about a GitHub repository"""
    _require_gh()
    result = _gh_api(f"repos/{owner}/{repo}")
    return f"```json\n{json.dumps(result, indent=2)}\n```"


async def github_get_pr(owner: str, repo: str, pr_number: int) -> str:
    """Get details about a pull request"""
    _require_gh()
    result = _gh_api(f"repos/{owner}/{repo}/pulls/{pr_number}")
    return f"```json\n{json.dumps(result, indent=2)}\n```"


async def github_get_pr_files(owner: str, repo: str, pr_number: int) -> str:
    """Get the files changed in a pull request"""
    _require_gh()
    result = _gh_api(f"repos/{owner}/{repo}/pulls/{pr_number}/files")
    return f"```\nChanged files:\n{json.dumps(result, indent=2)}\n```"


async def github_post_pr_comment(owner: str, repo: str, pr_number: int, body: str) -> str:
    """Post a comment on a pull request"""
    _require_gh()
    result = _gh_command([
        "pr", "comment",
        f"{owner}/{repo}#{pr_number}",
        "-b", body,
    ])
    return result


async def github_post_pr_review(owner: str, repo: str, pr_number: int, event: str, body: Optional[str] = None) -> str:
    """Post a review on a pull request (APPROVE, REQUEST_CHANGES, or COMMENT)"""
    _require_gh()
    review_args = ["pr", "review", f"{owner}/{repo}#{pr_number}"]
    if event == "APPROVE":
        review_args.append("--approve")
    elif event == "REQUEST_CHANGES":
        review_args.append("--request-changes")
    elif event == "COMMENT":
        review_args.append("--comment")
    if body:
        review_args.extend(["-b", body])
    result = _gh_command(review_args)
    return result


async def github_create_pr_review_comment(
    owner: str,
    repo: str,
    pr_number: int,
    commit_id: str,
    path: str,
    body: str,
    line: Optional[int] = None,
    side: str = "RIGHT",
) -> str:
    """Add a comment on a specific line in a PR"""
    _require_gh()
    fields: Dict[str, str] = {
        "body": body,
        "commit_id": commit_id,
        "path": path,
        "side": side,
    }
    if line:
        fields["line"] = str(line)
    result = _gh_api(
        f"repos/{owner}/{repo}/pulls/comments",
        method="POST",
        fields=fields,
    )
    return f"```json\n{json.dumps(result, indent=2)}\n```"


async def github_get_issue(owner: str, repo: str, issue_number: int) -> str:
    """Get details about an issue"""
    _require_gh()
    result = _gh_api(f"repos/{owner}/{repo}/issues/{issue_number}")
    return f"```json\n{json.dumps(result, indent=2)}\n```"


async def github_list_prs(owner: str, repo: str, state: str = "open") -> str:
    """List pull requests for a repository"""
    _require_gh()
    result = _gh_command([
        "pr", "list",
        "--repo", f"{owner}/{repo}",
        "--state", state,
        "--json", "number,title,state,author,url,createdAt",
    ])
    return result


async def github_get_commit(owner: str, repo: str, commit_sha: str) -> str:
    """Get commit details"""
    _require_gh()
    result = _gh_api(f"repos/{owner}/{repo}/commits/{commit_sha}")
    return f"```json\n{json.dumps(result, indent=2)}\n```"


async def github_search_code(query: str, org: Optional[str] = None) -> str:
    """Search code across GitHub repositories"""
    _require_gh()
    final_query = f"org:{org} {query}" if org else query
    result = _gh_command(["search", "code", final_query, "--json"])
    return result


# Register all tools with the MCP server
server.add_tool(github_auth_status)
server.add_tool(github_get_repo)
server.add_tool(github_get_pr)
server.add_tool(github_get_pr_files)
server.add_tool(github_post_pr_comment)
server.add_tool(github_post_pr_review)
server.add_tool(github_create_pr_review_comment)
server.add_tool(github_get_issue)
server.add_tool(github_list_prs)
server.add_tool(github_get_commit)
server.add_tool(github_search_code)


async def main() -> None:
    """Main entry point for the GitHub MCP server."""
    if not _gh_available():
        print("Warning: GitHub CLI (`gh`) not found. Install it: https://cli.github.com/", file=sys.stderr)
    else:
        auth = _gh_auth_status()
        if auth["authenticated"]:
            print("GitHub MCP server: Using `gh` CLI authentication (gh auth login).", file=sys.stderr)
        else:
            print("Warning: `gh` is not authenticated. Run `gh auth login` first.", file=sys.stderr)

    async with stdio_server(server) as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


if __name__ == "__main__":
    asyncio.run(main())