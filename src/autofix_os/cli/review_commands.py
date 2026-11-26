"""Opt-in GitHub pull-request review CLI, isolated from repair/publication workflows."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any

import typer

from autofix_os.github.api import GhApiClient
from autofix_os.github.pr_review import review_pull_request
from autofix_os.github.runner import SubprocessRunner


def register_review_commands(github_app: typer.Typer, get_ctx: Callable[[], Any]) -> None:
    @github_app.command(name="review")
    def review_cmd(
        repository: str = typer.Argument(..., help="GitHub owner/repository."),
        number: int = typer.Argument(..., min=1, help="Open pull request number."),
        publish: bool = typer.Option(
            False, "--publish", help="Post confirmed changed-line comments (default: preview only)."
        ),
    ) -> None:
        """Conservative changed-line review; never checkout or execute pull-request code."""
        ctx = get_ctx()
        # Only the trusted review command passes GitHub Actions' ephemeral token to
        # the gh subprocess. The general runner keeps its strict default allowlist.
        gh_token = os.environ.get("GH_TOKEN")
        overrides = {"GH_TOKEN": gh_token} if gh_token else None
        client = GhApiClient(SubprocessRunner(env_overrides=overrides))
        try:
            result = review_pull_request(client, repository, number, publish=publish)
        except ValueError as exc:
            raise typer.BadParameter(str(exc)) from exc
        payload = result.as_dict()
        if ctx.json_mode:
            # Raw echo avoids Rich terminal-width wrapping in machine-readable JSON.
            typer.echo(json.dumps(payload, sort_keys=True))
        else:
            ctx.console.print(
                f"PR {repository}#{number} @ {result.head_sha[:12]}: "
                f"{len(result.findings)} potential finding(s); "
                f"{result.previously_posted} previously posted, {result.posted} newly posted."
            )
            for finding in result.findings:
                ctx.console.print(f"  {finding.path}:{finding.line}: {finding.title}")
            if result.incomplete_files:
                ctx.console.print(
                    f"Partial coverage: {len(result.incomplete_files)} file(s) lacked a "
                    "reviewable GitHub patch; this is not a clean bill of health."
                )
            if not publish:
                ctx.console.print("Preview only. To post comments explicitly, pass --publish.")
