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
from autofix_os.review_local import LocalReviewError, review_local_diff


def _render(ctx: Any, result: Any, extra: Any, output_format: str, *, local: bool) -> None:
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
    if local:
        ctx.console.print(
            f"Local review of {result.repository} @ {result.head_sha[:12]}: "
            f"{len(result.findings)} potential finding(s) across {len(result.file_stats)} file(s)."
        )
    else:
        ctx.console.print(
            f"PR {result.repository}#{result.number} @ {result.head_sha[:12]}: "
            f"{len(result.findings)} potential finding(s); "
            f"{result.previously_posted} previously posted, {result.posted} newly posted, "
            f"{result.resolved} resolved."
        )
    for finding in result.findings:
        ctx.console.print(f"  {finding.path}:{finding.line}: {finding.title}")
    if result.incomplete_files:
        ctx.console.print(
            f"Partial coverage: {len(result.incomplete_files)} file(s) lacked a "
            "reviewable patch; this is not a clean bill of health."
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
    if result.check_run_error:
        ctx.console.print(
            f"Note: the check run was not created ({result.check_run_error}). "
            "Only GitHub App credentials (e.g. Actions GITHUB_TOKEN with checks: write) "
            "may create check runs; the review itself was posted."
        )
    if not local and not result.publish_requested:
        ctx.console.print(
            "Preview only. Nothing was posted. "
            "Pass --publish to post one batched advisory review and a neutral check run."
        )


def register_review_commands(
    github_app: typer.Typer,
    get_ctx: Callable[[], Any],
    main_app: typer.Typer | None = None,
) -> None:
    @github_app.command(name="review")
    def review_cmd(
        repository: str | None = typer.Argument(None, help="GitHub owner/repository."),
        number: int | None = typer.Argument(None, min=1, help="Open pull request number."),
        publish: bool = typer.Option(
            False, "--publish", help="Post one batched advisory review and a neutral check run (default: preview only)."
        ),
        output_format: str = typer.Option(
            "text", "--format", help="Output format for the result: text, json or sarif."
        ),
        max_findings: int | None = typer.Option(
            None,
            "--max-findings",
            min=1,
            max=1000,
            help="Cap on findings reported (default: [review].max_comments, initially 12).",
        ),
        local: bool = typer.Option(
            False, "--local", help="Review the local working tree/index/branch instead of a GitHub PR (never posts)."
        ),
        path: Path = typer.Option(Path("."), "--path", help="Repository for --local mode (default: cwd)."),
        base: str | None = typer.Option(
            None, "--base", help="--local only: review BASE...HEAD instead of the working tree."
        ),
        staged: bool = typer.Option(False, "--staged", help="--local only: review the index (git diff --cached)."),
        context_root: Path | None = typer.Option(
            None, "--context-root", help="Clean local Git checkout at the PR base SHA for KALDRAX analysis."
        ),
        model_review: bool = typer.Option(
            False, "--model-review", help="Opt in to model-backed cross-file candidates (never auto-posted)."
        ),
    ) -> None:
        """Review changed lines; optionally analyze trusted base context without executing PR code.

        With --local, reviews a local diff (working tree by default, --staged for the
        index, or BASE...HEAD with --base) with no network access and never posts.
        """
        ctx = get_ctx()
        if local:
            if repository is not None or number is not None:
                raise typer.BadParameter("--local takes no repository/number arguments")
            if publish:
                raise typer.BadParameter("--local never posts; drop --publish")
            if context_root is not None or model_review:
                raise typer.BadParameter("--local does not support --context-root/--model-review")
            config, _, _, _ = resolve_config(ctx, path)
            if not config.review.enabled:
                ctx.console.print("Review disabled by [review].enabled = false.")
                return
            effective_max = (
                max_findings if max_findings is not None else config.review.max_comments
            )
            try:
                result = review_local_diff(
                    path,
                    base=base,
                    staged=staged,
                    max_findings=effective_max,
                    severity_floor=config.review.severity_floor,
                    walkthrough=config.review.walkthrough,
                )
            except LocalReviewError as exc:
                raise typer.BadParameter(str(exc)) from exc
            return _render(ctx, result, None, output_format, local=True)
        if repository is None or number is None:
            raise typer.BadParameter("repository and PR number are required unless --local is used")
        # The checkout is trusted main under pull_request_target; a repository
        # `.autofix.toml` may only narrow the operator's review settings.
        config, _, _, _ = resolve_config(ctx, Path.cwd())
        if not config.review.enabled:
            ctx.console.print("Review disabled by [review].enabled = false.")
            return
        effective_max = max_findings if max_findings is not None else config.review.max_comments
        effective_publish = publish or config.review.auto_submit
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
            result = review_pull_request(
                client,
                repository,
                number,
                publish=effective_publish,
                max_findings=effective_max,
                severity_floor=config.review.severity_floor,
                block_on=config.review.block_on,
                walkthrough=config.review.walkthrough,
            )
        except ValueError as exc:
            raise typer.BadParameter(str(exc)) from exc
        return _render(ctx, result, extra, output_format, local=False)
    if main_app is not None:
        main_app.command(name="review")(review_cmd)
