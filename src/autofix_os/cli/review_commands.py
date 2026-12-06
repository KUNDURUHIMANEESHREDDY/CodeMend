"""Opt-in GitHub pull-request review CLI, isolated from repair/publication workflows."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import typer

from autofix_os.cli.spec_commands import resolve_config
from autofix_os.github.api import GhApiClient
from autofix_os.github.cross_file_review import model_review as cross_file_review
from autofix_os.github.pr_review import review_pull_request
from autofix_os.github.review_sarif import review_report_to_sarif
from autofix_os.github.runner import SubprocessRunner
from autofix_os.llm.openai_compat import build_llm_provider


def register_review_commands(
    github_app: typer.Typer,
    get_ctx: Callable[[], Any],
    main_app: typer.Typer | None = None,
) -> None:
    @github_app.command(name="review")
    def review_cmd(
        repository: str = typer.Argument(..., help="GitHub owner/repository."),
        number: int = typer.Argument(..., min=1, help="Open pull request number."),
        publish: bool = typer.Option(
            False, "--publish", help="Post one batched advisory review and a neutral check run (default: preview only)."
        ),
        output_format: str = typer.Option(
            "text", "--format", help="Output format for the result: text, json or sarif."
        ),
        context_root: Path | None = typer.Option(
            None, "--context-root", help="Clean local Git checkout at the PR base SHA for KALDRAX analysis."
        ),
        model_review: bool = typer.Option(
            False, "--model-review", help="Opt in to model-backed cross-file candidates (never auto-posted)."
        ),
    ) -> None:
        """Review changed lines; optionally analyze trusted base context without executing PR code."""
        ctx = get_ctx()
        # Only the trusted review command passes GitHub Actions' ephemeral token to
        # the gh subprocess. The general runner keeps its strict default allowlist.
        gh_token = os.environ.get("GH_TOKEN")
        overrides = {"GH_TOKEN": gh_token} if gh_token else None
        client = GhApiClient(SubprocessRunner(env_overrides=overrides))
        if model_review and context_root is None:
            raise typer.BadParameter("--model-review requires --context-root")
        extra = None
        if context_root is not None:
            model = None
            if model_review:
                config, _, _, _ = resolve_config(ctx, context_root)
                if config.llm.provider.lower() in {"none", "mock"}:
                    raise typer.BadParameter(
                        "--model-review requires an explicitly configured real LLM; "
                        "none/mock cannot establish live model review"
                    )
                if not config.llm.data_sharing_consent:
                    raise typer.BadParameter(
                        "--model-review requires explicit llm.data_sharing_consent=true"
                    )
                model = build_llm_provider(config)
            extra = cross_file_review(
                client, repository, number, context_root=context_root, provider=model
            )
        try:
            result = review_pull_request(client, repository, number, publish=publish)
        except ValueError as exc:
            raise typer.BadParameter(str(exc)) from exc
        payload = result.as_dict()
        if extra is not None:
            payload["cross_file"] = extra.as_dict()
        fmt = output_format.lower()
        if ctx.json_mode:
            fmt = "json"
        if fmt == "json":
            # Raw echo avoids Rich terminal-width wrapping in machine-readable JSON.
            typer.echo(json.dumps(payload, sort_keys=True))
            return
        if fmt == "sarif":
            typer.echo(json.dumps(review_report_to_sarif(result), sort_keys=True))
            return
        if fmt != "text":
            raise typer.BadParameter("--format must be one of: text, json, sarif")
        if result.walkthrough:
            ctx.console.print(result.walkthrough)
            ctx.console.print()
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
        if extra is not None:
            ctx.console.print(
                "KALDRAX dependency context: "
                f"{sum(len(v) for v in extra.context.affected.values())} impacted file(s); "
                f"model status: {extra.model_status}."
            )
            for candidate in extra.candidates:
                ctx.console.print(
                    f"  Possible cross-file issue at {candidate.path}:{candidate.line}, "
                    f"related to {candidate.related_path}:{candidate.related_line}: "
                    f"{candidate.reason}"
                )
            if extra.candidates:
                ctx.console.print(
                    "Model candidates are evidence-anchored suggestions only; "
                    "they are never auto-posted or automatically considered defects."
                )
        if not publish:
            ctx.console.print("Preview only. Nothing was posted. Pass --publish to post one batched advisory review and a neutral check run.")
    if main_app is not None:
        main_app.command(name="review")(review_cmd)
