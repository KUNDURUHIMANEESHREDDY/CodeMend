"""CLI command definitions and registration connecting CLI to application services."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

import typer
from rich.table import Table

from autofix_os.application.apply_service import ApplyService
from autofix_os.application.export_service import (
    ExportService,
    finding_document,
)
from autofix_os.application.github_service import GitHubService
from autofix_os.application.lifecycle_service import LifecycleService
from autofix_os.application.query_service import QueryService
from autofix_os.application.repair_service import RepairService
from autofix_os.application.scan_service import ScanService
from autofix_os.cli.render import render_diff, render_json, render_scan_result
from autofix_os.cli.spec_commands import resolve_config
from autofix_os.config.loader import load_toml_file, sanitize_repo_policy
from autofix_os.domain.errors import AutoFixError, PolicyViolationError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.persistence.database import get_session
from autofix_os.policy.policy import eligible_for_autorepair
from autofix_os.sandbox.prefetch import PrefetchError, prefetch_dependencies
from autofix_os.sandbox.prove import (
    SUITE_COULD_NOT_RUN,
    build_derived_image,
    build_sandbox_image,
    manifest_image,
    prove_sandbox,
)
from autofix_os.security.redaction import redact_text
from autofix_os.telemetry.logging import sanitize_terminal_string
from autofix_os.verification.engine import VerificationEngine


def report_command_error(ctx: Any, exc: AutoFixError) -> NoReturn:
    """Render a domain error the way the CLI promises: a document and a code.

    In JSON mode stdout carries the error document; the process exits with
    the domain code (9 for a sandbox refusal, 8 for a missing approval)
    instead of a generic 1. A refusal must never be an empty stdout and an
    opaque traceback.
    """
    if ctx.json_mode:
        render_json(
            {
                "status": "error",
                "error": str(exc),
                "exit_code": int(exc.exit_code),
            },
            ctx.console,
        )
    else:
        ctx.console.print(f"[bold red]Error:[/bold red] {exc}")
    raise typer.Exit(code=int(exc.exit_code))


def register_application_commands(
    app: typer.Typer,
    export_app: typer.Typer,
    github_app: typer.Typer,
    github_auth_app: typer.Typer,
    sandbox_app: typer.Typer,
    get_ctx: Callable[[], Any],
) -> None:

    # -----------------------------------------------------------------------
    # scan
    # -----------------------------------------------------------------------
    @app.command(name="scan")
    def scan_cmd(
        path: Path | None = typer.Argument(Path("."), help="Path to local repository to scan."),
        mode: str = typer.Option("audit", "--mode", "-m", help="Operating mode: audit | assist | safe-auto | security."),
        ref: str | None = typer.Option(None, "--ref", help="Git ref/commit to analyze."),
    ) -> None:
        """Scan a codebase for defects, vulnerabilities, and secrets without modifying files."""
        ctx = get_ctx()
        config, paths, spec_mode, internal_mode = resolve_config(get_ctx(), path, mode=mode)
        scan_svc = ScanService(config=config, artifacts_dir=paths.artifacts_dir)
        # Resolve the optional CLI argument to a concrete path before handing it to the service.
        target_path = path if path is not None else Path(".")

        with get_session(paths.db_path) as db:
            result = scan_svc.execute_scan(db, target_path=target_path, mode=internal_mode, ref=ref)

        if ctx.json_mode:
            # The machine document is ScanResult.to_dict(): structured status,
            # run_id, summary (a dict), findings with evidence, and errors.
            render_json(result.to_dict(), ctx.console)
        else:
            render_scan_result(result, ctx.console)

        if result.exit_code != ExitCode.SUCCESS:
            raise typer.Exit(code=result.exit_code)

    # -----------------------------------------------------------------------
    # run
    # -----------------------------------------------------------------------
    @app.command(name="run")
    def run_cmd(
        path: Path | None = typer.Argument(Path("."), help="Path to local repository."),
        mode: str = typer.Option("audit", "--mode", "-m", help="Operating mode: audit | assist | safe-auto | security."),
        policy: str | None = typer.Option(None, "--policy", help="Path to an operator-supplied policy TOML file."),
    ) -> None:
        """Execute the end-to-end scan and repair workflow under active policy.

        Repair work is bounded: only policy-eligible findings are attempted, at
        most ``resources.total_findings_cap`` per run, and each attempt must pass
        the independent verification gate. ``--policy`` is an explicit operator
        override loaded from a TOML file; repository-controlled policy cannot
        grant itself any of these privileges.
        """
        ctx = get_ctx()
        overrides: dict[str, Any] | None = None
        if policy:
            policy_path = Path(policy)
            if not policy_path.is_file():
                raise AutoFixError(
                    f"Policy file not found: {policy_path}",
                    ExitCode.INVALID_ARGUMENTS_OR_CONFIG,
                )
            overrides = sanitize_repo_policy(load_toml_file(policy_path))
        config, paths, spec_mode, internal_mode = resolve_config(
            get_ctx(), path, mode=mode, overrides=overrides
        )

        if spec_mode == "safe-auto" and not config.policy.allowed_repair_categories:
            raise PolicyViolationError("Autofix mode requested, but active policy has no allowed repair categories.")

        scan_svc = ScanService(config=config, artifacts_dir=paths.artifacts_dir)
        repair_svc = RepairService(config=config, artifacts_dir=paths.artifacts_dir, worktrees_dir=paths.worktrees_dir)
        # Resolve the optional CLI argument to a concrete path before handing it to the service.
        target_path = path if path is not None else Path(".")

        with get_session(paths.db_path) as db:
            scan_res = scan_svc.execute_scan(db, target_path=target_path, mode=internal_mode)
            repairs_attempted = 0
            repairs_verified = 0
            repairs_skipped = 0
            repair_errors: list[str] = []

            if internal_mode in ("propose", "autofix"):
                allowed_cats = config.policy.allowed_repair_categories
                cap = max(0, int(config.resources.total_findings_cap))
                candidates = [
                    finding
                    for finding in scan_res.findings
                    if eligible_for_autorepair(
                        str(finding.get("category") or ""),
                        str(finding.get("confidence") or ""),
                        str(finding.get("severity") or ""),
                        allowed_cats,
                    )
                ][:cap]
                repairs_skipped = len(scan_res.findings) - len(candidates)

                for finding in candidates:
                    finding_id = str(finding["id"])
                    title = str(finding.get("title") or finding_id)
                    try:
                        rep_res = repair_svc.execute_repair_for_finding(
                            db, run_id=scan_res.run_id, finding_id=finding_id
                        )
                        repairs_attempted += 1
                        if rep_res.status == "verified":
                            repairs_verified += 1
                    except PolicyViolationError:
                        repairs_skipped += 1
                    except Exception as exc:  # noqa: BLE001 - one finding must not abort the queue
                        repairs_skipped += 1
                        repair_errors.append(
                            f"{sanitize_terminal_string(title)}: {sanitize_terminal_string(str(exc))}"
                        )

        if ctx.json_mode:
            document = scan_res.to_dict()
            document["mode"] = spec_mode
            document["repairs_attempted"] = repairs_attempted
            document["repairs_verified"] = repairs_verified
            document["repairs_skipped"] = repairs_skipped
            document["repair_errors"] = repair_errors
            render_json(document, ctx.console)
        else:
            render_scan_result(scan_res, ctx.console)
            ctx.console.print(
                f"Repairs: {repairs_attempted} attempted, {repairs_verified} verified, "
                f"{repairs_skipped} skipped by policy/budget."
            )
            for error in repair_errors:
                ctx.console.print(f"[yellow]Repair error:[/yellow] {error}", markup=False)

        # A scan threshold or scanner failure is still the primary blocking
        # result. If repair work was attempted and none verified, exit 5.
        if scan_res.exit_code == ExitCode.SCANNER_OR_CHECK_FAILURE:
            raise typer.Exit(code=scan_res.exit_code)
        if scan_res.exit_code == ExitCode.POLICY_VIOLATION:
            raise typer.Exit(code=scan_res.exit_code)
        if repairs_attempted and repairs_verified == 0:
            raise typer.Exit(code=ExitCode.REPAIR_UNVERIFIED_OR_REJECTED)

    # -----------------------------------------------------------------------
    # status & runs
    # -----------------------------------------------------------------------
    @app.command(name="status")
    def status_cmd(
        run_id: str = typer.Argument(..., help="Analysis Run ID."),
    ) -> None:
        """Inspect the current status and summary of an analysis or repair run."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        query_svc = QueryService()

        with get_session(paths.db_path) as db:
            run = query_svc.get_run(db, run_id)
            findings = query_svc.list_findings(db, run_id)

            data = {
                "run_id": run.id,
                "status": run.status,
                "base_commit_sha": run.base_commit_sha,
                "mode": run.run_type or "report",
                "started_at": run.started_at.isoformat() if run.started_at else None,
                "finished_at": run.finished_at.isoformat() if run.finished_at else None,
                "findings_count": len(findings),
            }

        if ctx.json_mode:
            render_json(data, ctx.console)
        else:
            ctx.console.print(f"[bold cyan]Run Status:[/bold cyan] {run.id}")
            ctx.console.print(f"Status:      [bold]{run.status.upper()}[/bold]")
            ctx.console.print(f"Mode:        {run.run_type or 'report'}")
            ctx.console.print(f"Base commit: {run.base_commit_sha[:12]}")
            ctx.console.print(f"Findings:    {len(findings)}")

    @app.command(name="runs")
    def runs_cmd(
        limit: int = typer.Option(20, "--limit", "-n", help="Max number of runs to display."),
    ) -> None:
        """List prior analysis and repair runs."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        query_svc = QueryService()

        with get_session(paths.db_path) as db:
            runs = query_svc.list_runs(db, limit=limit)

        if ctx.json_mode:
            render_json(
                [
                    {
                        "id": r.id,
                        "repository_path": r.repository_path,
                        "base_commit_sha": r.base_commit_sha,
                        "status": r.status,
                        "mode": r.mode,
                        "findings_count": r.findings_count,
                        "started_at": r.started_at,
                    }
                    for r in runs
                ],
                ctx.console,
            )
        else:
            table = Table(title="CodeMend Prior Runs", show_header=True, header_style="bold cyan")
            table.add_column("Run ID", style="bold", width=36)
            table.add_column("Status", width=12)
            table.add_column("Mode", width=10)
            table.add_column("Base SHA", width=12)
            table.add_column("Findings", justify="right", width=10)
            table.add_column("Started At")

            for r in runs:
                table.add_row(
                    r.id,
                    r.status,
                    r.mode,
                    r.base_commit_sha,
                    str(r.findings_count),
                    r.started_at[:19],
                )
            ctx.console.print(table)

    # -----------------------------------------------------------------------
    # findings
    # -----------------------------------------------------------------------
    @app.command(name="findings")
    def findings_cmd(
        run_id: str = typer.Argument(..., help="Analysis Run ID."),
        severity: str | None = typer.Option(None, "--severity", "-s", help="Filter by severity (critical, high, medium, low, info)."),
        status: str | None = typer.Option(None, "--status", help="Filter by lifecycle status (discovered, repaired, etc.)."),
        category: str | None = typer.Option(None, "--category", help="Filter by category (security, lint, dependency, ...)."),
        scanner: str | None = typer.Option(None, "--scanner", help="Filter by source scanner id."),
        sort: str = typer.Option("severity", "--sort", help="Sort order: severity | file | rule."),
        limit: int | None = typer.Option(None, "--limit", "-n", help="Maximum number of findings to show."),
        evidence: bool = typer.Option(False, "--evidence", help="Print stored evidence and its verification for each finding."),
    ) -> None:
        """List normalized findings for a run, with optional stored evidence."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        query_svc = QueryService()

        sort_key = sort.strip().lower()
        if sort_key not in ("severity", "file", "rule"):
            raise AutoFixError(
                f"Unknown --sort value: {sort!r}. Expected one of: severity, file, rule.",
                ExitCode.INVALID_ARGUMENTS_OR_CONFIG,
            )

        with get_session(paths.db_path) as db:
            findings = query_svc.list_findings(
                db,
                run_id,
                severity=severity,
                status=status,
                category=category,
                scanner=scanner,
                sort=sort_key,
                limit=limit,
            )
            documents = [
                finding_document(db, finding, paths.artifacts_dir) for finding in findings
            ]

        if ctx.json_mode:
            render_json(documents, ctx.console)
            return

        table = Table(title=f"Findings for Run {run_id[:8]}", show_header=True, header_style="bold magenta")
        table.add_column("Severity", width=10)
        table.add_column("Rule ID", width=18)
        table.add_column("Category", width=14)
        table.add_column("Title")
        table.add_column("Location")
        table.add_column("Sources", justify="right", width=8)
        table.add_column("Status", width=12)

        for document in documents:
            table.add_row(
                str(document.get("severity") or "").upper(),
                str(document.get("rule_id") or ""),
                str(document.get("category") or ""),
                sanitize_terminal_string(str(document.get("title") or "")),
                f"{document.get('file_path') or 'unknown'}:{document.get('start_line') or '?'}",
                str(document.get("sources_count") or 1),
                str(document.get("status") or ""),
            )
        ctx.console.print(table)

        if evidence:
            for document in documents:
                ctx.console.print(
                    f"\n[bold]Evidence for finding {document.get('id')} "
                    f"({sanitize_terminal_string(str(document.get('title') or ''))})[/bold]"
                )
                rows = document.get("evidence") or []
                if not rows:
                    ctx.console.print("  (no stored evidence rows)")
                    continue
                for row in rows:
                    verification = row.get("verification") or {}
                    verified = "yes" if verification.get("verified") else "no"
                    ctx.console.print(
                        f"  - scanner={row.get('scanner')} rule={row.get('rule_id')} "
                        f"artifact={row.get('artifact_id') or 'none'} "
                        f"checksum={row.get('artifact_checksum') or 'none'} verified={verified}",
                        markup=False,
                    )
                    excerpt = row.get("excerpt")
                    if excerpt:
                        ctx.console.print(
                            f"    excerpt: {sanitize_terminal_string(str(excerpt))}",
                            markup=False,
                        )

    # -----------------------------------------------------------------------
    # repair, resume, cancel, diff, verify
    # -----------------------------------------------------------------------
    @app.command(name="repair")
    def repair_cmd(
        run_id: str = typer.Argument(..., help="Analysis Run ID."),
        finding_id: str = typer.Option(..., "--finding", "-f", help="Finding ID to repair."),
    ) -> None:
        """Target a specific finding for autonomous repair and verification in an isolated worktree."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        repair_svc = RepairService(config=config, artifacts_dir=paths.artifacts_dir, worktrees_dir=paths.worktrees_dir)

        with get_session(paths.db_path) as db:
            res = repair_svc.execute_repair_for_finding(db, run_id=run_id, finding_id=finding_id)

        if ctx.json_mode:
            render_json(
                {
                    "task_id": res.task_id,
                    "attempt_id": res.attempt_id,
                    "finding_id": res.finding_id,
                    "status": res.status,
                    "summary": res.summary,
                    "checks": res.verification_checks,
                    "exit_code": res.exit_code.value,
                    "plan_version": res.plan_version,
                    "state_history": res.state_history,
                    "replan_count": res.replan_count,
                },
                ctx.console,
            )
        else:
            status_style = "bold green" if res.status == "verified" else "bold yellow"
            ctx.console.print(f"[{status_style}]Repair outcome: {res.status.upper()}[/{status_style}]")
            ctx.console.print(f"Summary: {res.summary}")
            for c in res.verification_checks:
                check_icon = "[PASS]" if c["status"] == "passed" else "[FAIL]"
                ctx.console.print(f"  {check_icon} {c['check_type']}: {c['status']}")

        if res.exit_code != ExitCode.SUCCESS:
            raise typer.Exit(code=res.exit_code)

    @app.command(name="resume")
    def resume_cmd(
        run_id: str = typer.Argument(..., help="Run ID to resume."),
    ) -> None:
        """Resume an interrupted or recoverable run from durable state."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        lifecycle_svc = LifecycleService(paths.worktrees_dir, paths.artifacts_dir)

        with get_session(paths.db_path) as db:
            msg = lifecycle_svc.resume_run(db, run_id)

        if ctx.json_mode:
            render_json({"status": "resumed", "run_id": run_id, "message": msg}, ctx.console)
        else:
            ctx.console.print(f"[bold green][OK][/bold green] {msg}")

    @app.command(name="cancel")
    def cancel_cmd(
        run_id: str = typer.Argument(..., help="Run ID to cancel."),
    ) -> None:
        """Cancel an in-progress run and release active worktrees."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        lifecycle_svc = LifecycleService(paths.worktrees_dir, paths.artifacts_dir)

        with get_session(paths.db_path) as db:
            lifecycle_svc.cancel_run(db, run_id)

        if ctx.json_mode:
            render_json({"status": "cancelled", "run_id": run_id}, ctx.console)
        else:
            ctx.console.print(f"[bold yellow]Run {run_id} cancelled.[/bold yellow]")

    @app.command(name="diff")
    def diff_cmd(
        run_id: str = typer.Argument(..., help="Run ID."),
        finding_id: str | None = typer.Option(None, "--finding", "-f", help="Specific finding ID."),
    ) -> None:
        """Print the candidate repair patch with safe terminal syntax highlighting."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        query_svc = QueryService()

        with get_session(paths.db_path) as db:
            run_id = query_svc.resolve_run_id(db, run_id)
            diff_text = query_svc.get_diff(db, run_id, finding_id=finding_id)

        if ctx.json_mode:
            render_json(
                {"run_id": run_id, "diff": redact_text(diff_text)}, ctx.console
            )
        else:
            render_diff(diff_text, ctx.console, title=f"Patch Diff for Run {run_id[:8]}")

    @app.command(name="verify")
    def verify_cmd(
        run_id: str = typer.Argument(..., help="Run ID to verify."),
        finding_id: str | None = typer.Option(
            None, "--finding", "-f", help="Verify only the latest attempt for this finding."
        ),
    ) -> None:
        """Independently rebuild and verify candidate repairs from persisted state.

        The verifier creates a fresh worktree at the recorded base commit,
        applies the stored patch, and runs syntax, tests, origin-scanner rescan,
        secret rescan and newly-introduced-finding checks. It never trusts the
        repair process's own claim of success.
        """
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        engine = VerificationEngine(
            config=config,
            artifacts_dir=paths.artifacts_dir,
            worktrees_dir=paths.worktrees_dir,
        )

        with get_session(paths.db_path) as db:
            run_id = QueryService().resolve_run_id(db, run_id)
            outcome = engine.verify_run(db, run_id, finding_id=finding_id)

        if ctx.json_mode:
            render_json(outcome.to_dict(), ctx.console)
        else:
            style = "bold green" if outcome.overall == "verified" else "bold red"
            ctx.console.print(
                f"[{style}]Independent verification: {outcome.overall.upper()}[/{style}]"
            )
            ctx.console.print(f"Summary: {outcome.summary}")
            for attempt in outcome.attempts:
                ctx.console.print(
                    f"\nAttempt [bold]{attempt.attempt_id[:8]}[/bold] "
                    f"(finding {attempt.finding_id[:8]}): {attempt.overall}"
                )
                table = Table(show_header=True, header_style="bold cyan")
                table.add_column("Check", width=26)
                table.add_column("Required", width=9)
                table.add_column("Status", width=14)
                table.add_column("Detail")
                for check in attempt.checks:
                    status_style = (
                        "green" if check.status in ("passed", "not_applicable")
                        else "red" if check.status == "failed"
                        else "yellow"
                    )
                    table.add_row(
                        check.check_type,
                        "yes" if check.required else "no",
                        f"[{status_style}]{check.status}[/{status_style}]",
                        sanitize_terminal_string(check.output.splitlines()[0] if check.output else ""),
                    )
                ctx.console.print(table)

        if outcome.exit_code != ExitCode.SUCCESS:
            raise typer.Exit(code=outcome.exit_code)

    # -----------------------------------------------------------------------
    # report, export patch, apply, logs
    # -----------------------------------------------------------------------
    @app.command(name="report")
    def report_cmd(
        run_id: str = typer.Argument(..., help="Run ID to report."),
        format: str = typer.Option("text", "--format", "-f", help="Format: text | markdown | json | sarif."),
        output: Path | None = typer.Option(None, "--output", "-o", help="File path to save the report."),
    ) -> None:
        """Generate and export a run report in text, Markdown, JSON, or standard SARIF v2.1.0."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        export_svc = ExportService(artifacts_dir=paths.artifacts_dir)
        query_svc = QueryService()

        with get_session(paths.db_path) as db:
            run_id = query_svc.resolve_run_id(db, run_id)
            rep_text = export_svc.generate_report(db, run_id=run_id, fmt=format, output_path=output)

        if output:
            ctx.console.print(f"[bold green]Report saved to:[/bold green] {output}")
        else:
            # Report bodies contain bracketed severity labels such as [HIGH];
            # disable Rich markup so they are printed literally.
            ctx.console.print(rep_text, markup=False, highlight=False, soft_wrap=True)

    @export_app.command(name="patch")
    def export_patch_cmd(
        run_id: str = typer.Argument(..., help="Run ID."),
        output: Path = typer.Option(..., "--output", "-o", help="File to write the unified diff patch."),
    ) -> None:
        """Export the verified patch to a file."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        export_svc = ExportService()

        with get_session(paths.db_path) as db:
            export_svc.export_patch(db, run_id, output)

        ctx.console.print(f"[bold green]Patch exported to:[/bold green] {output}")

    @app.command(name="apply")
    def apply_cmd(
        run_id: str = typer.Argument(..., help="Run ID."),
        branch: str = typer.Option(..., "--branch", "-b", help="New Git branch to export the verified patch to."),
        approver: str | None = typer.Option(
            None, "--approver", help="Identity recorded on the approval (defaults to $AUTOFIX_APPROVER)."
        ),
    ) -> None:
        """Export a verified patch to a new Git branch without touching active working tree."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        # The acceptance is the explicit human approval path, so it runs with
        # assist semantics and crosses the guarded transition (CodeMend 3.2).
        apply_svc = ApplyService(config, mode="assist")

        with get_session(paths.db_path) as db:
            commit_sha = apply_svc.apply_verified_patch(
                db, run_id, new_branch=branch, approver=approver or os.environ.get("AUTOFIX_APPROVER")
            )

        if ctx.json_mode:
            render_json({"status": "applied", "branch": branch, "commit_sha": commit_sha}, ctx.console)
        else:
            ctx.console.print(f"[bold green][OK] Verified patch applied to new branch:[/bold green] [bold cyan]{branch}[/bold cyan]")
            ctx.console.print(f"Commit SHA: [dim]{commit_sha}[/dim]")

    @app.command(name="logs")
    def logs_cmd(
        run_id: str = typer.Argument(..., help="Run ID."),
        follow: bool = typer.Option(False, "--follow", help="Stream new audit events continuously."),
    ) -> None:
        """View durable execution logs and audit events for a run."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        query_svc = QueryService()

        if not follow:
            # One-shot behaviour is unchanged: print the stored events once and exit.
            with get_session(paths.db_path) as db:
                log_lines = query_svc.get_logs(db, run_id)
            for line in log_lines:
                ctx.console.print(sanitize_terminal_string(line))
            return

        # --follow streams durable AuditEvent rows by polling the database. No
        # in-memory queue exists, so events appended by another process are visible
        # on the next poll. The run is resolved once so an unknown ID fails fast.
        import json as _json
        import sys as _sys
        import time as _time

        from autofix_os.db.models import AuditEvent as _AuditEvent

        with get_session(paths.db_path) as db:
            query_svc.get_run(db, run_id)

        seen_ids: set[str] = set()
        poll_seconds = 0.5
        try:
            while True:
                with get_session(paths.db_path) as db:
                    events = (
                        db.query(_AuditEvent)
                        .filter(_AuditEvent.analysis_run_id == run_id)
                        .order_by(_AuditEvent.timestamp.asc(), _AuditEvent.id.asc())
                        .all()
                    )
                    batch = [
                        (
                            event.id,
                            event.timestamp.isoformat() if event.timestamp else "",
                            event.event_type,
                            event.actor,
                            event.details,
                        )
                        for event in events
                        if event.id not in seen_ids
                    ]
                for event_id, timestamp, event_type, actor, details in batch:
                    seen_ids.add(event_id)
                    if ctx.json_mode:
                        # One JSON object per line, written directly so a long
                        # event can never be wrapped by Rich into several lines.
                        _sys.stdout.write(
                            _json.dumps(
                                {
                                    "run_id": run_id,
                                    "event_id": event_id,
                                    "timestamp": timestamp,
                                    "event_type": event_type,
                                    "actor": actor,
                                    "details": details,
                                }
                            )
                            + "\n"
                        )
                    else:
                        line = f"[{timestamp}] [{event_type}] actor={actor}"
                        if details:
                            line += f" - {details}"
                        ctx.console.print(
                            sanitize_terminal_string(line), markup=False, highlight=False
                        )
                if batch:
                    _sys.stdout.flush()
                _time.sleep(poll_seconds)
        except (KeyboardInterrupt, BrokenPipeError):
            # Ctrl-C (or a closed pipe) is a clean stop for a follow stream.
            return

    # -----------------------------------------------------------------------
    # github commands
    # -----------------------------------------------------------------------
    @github_auth_app.command(name="status")
    def github_auth_status_cmd() -> None:
        """Check GitHub CLI authentication status."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        gh_svc = GitHubService(config, paths.data_dir)
        st = gh_svc.get_auth_status()

        if ctx.json_mode:
            render_json(
                {
                    "authenticated": st.is_authenticated,
                    "account": st.account,
                    "protocol": st.protocol,
                    "scopes": st.scopes,
                },
                ctx.console,
            )
        else:
            if st.is_authenticated:
                ctx.console.print(f"[bold green][PASS] GitHub authenticated[/bold green] (account: {st.account}, protocol: {st.protocol})")
                ctx.console.print(f"Scopes: {', '.join(st.scopes)}")
            else:
                ctx.console.print("[bold red][FAIL] GitHub CLI not authenticated.[/bold red]")
                raise typer.Exit(code=ExitCode.AUTH_OR_PROVIDER_FAILURE)

    @github_app.command(name="repos")
    def github_repos_cmd() -> None:
        """List accessible GitHub repositories for the authenticated user."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        gh_svc = GitHubService(config, paths.data_dir)
        repos = gh_svc.list_repositories()

        if ctx.json_mode:
            render_json({"repositories": repos}, ctx.console)
        else:
            table = Table(title="Accessible GitHub Repositories", show_header=True)
            table.add_column("Repository")
            for r in repos:
                table.add_row(r)
            ctx.console.print(table)

    @github_app.command(name="scan")
    def github_scan_cmd(
        owner_repo: str = typer.Argument(..., help="GitHub repository in OWNER/REPO format."),
        ref: str | None = typer.Option(None, "--ref", help="Branch or commit ref to scan."),
        mode: str = typer.Option("report", "--mode", "-m", help="Mode: report | propose | autofix."),
    ) -> None:
        """Clone/fetch a GitHub repository and run analysis from the terminal."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        gh_svc = GitHubService(config, paths.data_dir)
        target_dir = gh_svc.clone_or_fetch(owner_repo, ref=ref)

        scan_svc = ScanService(config=config, artifacts_dir=paths.artifacts_dir)
        with get_session(paths.db_path) as db:
            result = scan_svc.execute_scan(db, target_path=target_dir, mode=mode, ref=ref)

        if ctx.json_mode:
            document = result.to_dict()
            document["repository"] = owner_repo
            render_json(document, ctx.console)
        else:
            ctx.console.print(
                f"[bold green]GitHub scan completed for "
                f"{sanitize_terminal_string(owner_repo)}.[/bold green]"
            )
            render_scan_result(result, ctx.console)

        if result.exit_code != ExitCode.SUCCESS:
            raise typer.Exit(code=result.exit_code)

    @github_app.command(name="publish")
    def github_publish_cmd(
        run_id: str = typer.Argument(..., help="Run ID of the verified repair."),
        draft_pr: bool = typer.Option(True, "--draft-pr", help="Publish pull request as draft."),
    ) -> None:
        """Publish verified repair branch and open a pull request on GitHub."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        gh_svc = GitHubService(config, paths.data_dir)

        with get_session(paths.db_path) as db:
            res = gh_svc.publish_pull_request(db, run_id, draft=draft_pr)

        if ctx.json_mode:
            render_json(res, ctx.console)
        else:
            state = "existing" if res.get("existing") else "published"
            ctx.console.print(
                f"[bold green][OK] GitHub pull request {state}:[/bold green] "
                f"{sanitize_terminal_string(str(res.get('title') or ''))}"
            )
            ctx.console.print(
                f"Branch: {sanitize_terminal_string(str(res.get('branch') or ''))} | "
                f"Base: {sanitize_terminal_string(str(res.get('base_branch') or ''))} | "
                f"Base SHA: {str(res.get('base_sha') or '')[:12]}"
            )
            if res.get("pr_url"):
                ctx.console.print(f"PR: {sanitize_terminal_string(str(res['pr_url']))}")
            not_run = res.get("checks_not_run") or []
            if not_run:
                ctx.console.print(
                    "Checks not run: " + ", ".join(sanitize_terminal_string(str(item)) for item in not_run)
                )
            ctx.console.print("Auto-merge/deploy: disabled. Human review required.")

    # -----------------------------------------------------------------------
    # clean
    # -----------------------------------------------------------------------
    @app.command(name="clean")
    def clean_cmd(
        dry_run: bool = typer.Option(True, "--dry-run/--no-dry-run", help="Report resources without deleting (default: dry-run)."),
    ) -> None:
        """Clean AutoFix-owned temporary worktrees and expired artifacts."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        lifecycle_svc = LifecycleService(paths.worktrees_dir, paths.artifacts_dir)

        with get_session(paths.db_path) as db:
            summary = lifecycle_svc.clean_resources(db, dry_run=dry_run)

        mode_str = "DRY RUN" if summary.dry_run else "EXECUTED"
        if ctx.json_mode:
            render_json(
                {
                    "dry_run": summary.dry_run,
                    "worktrees_removed": summary.worktrees_removed,
                    "artifacts_removed": summary.artifacts_removed,
                    "bytes_freed": summary.bytes_freed,
                },
                ctx.console,
            )
        else:
            ctx.console.print(f"[bold cyan]CodeMend Clean ({mode_str}):[/bold cyan]")
            ctx.console.print(f"Worktrees cleaned: {len(summary.worktrees_removed)}")
            ctx.console.print(f"Artifacts cleaned: {len(summary.artifacts_removed)}")
            ctx.console.print(f"Bytes freed:       {summary.bytes_freed:,} bytes")

    # -----------------------------------------------------------------------
    # sandbox: build the image, prove the container path
    # -----------------------------------------------------------------------
    @sandbox_app.command(name="build")
    def sandbox_build_cmd(
        image: str = typer.Option(
            None,
            "--image",
            help="Tag of the sandbox image to build (default: the configured one).",
        ),
    ) -> None:
        """Build the sandbox image the repair path runs in.

        A missing docker CLI or an unreachable daemon is a named failure with
        exit code 9. There is no host-side fallback build: the image exists
        so that the container path can be exercised for real.
        """
        ctx = get_ctx()
        config, _paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        target = image or config.sandbox.docker_image
        try:
            built = build_sandbox_image(image=target)
        except AutoFixError as exc:
            report_command_error(ctx, exc)

        if ctx.json_mode:
            render_json({"status": "ok", "image": built}, ctx.console)
        else:
            ctx.console.print(f"[bold green]Built sandbox image:[/bold green] {built}")

    @sandbox_app.command(name="prove")
    def sandbox_prove_cmd(
        repo: Path = typer.Option(
            None,
            "--repo",
            help="Repository whose own test suite is run inside the container "
            "(default: the current directory).",
        ),
        image: str = typer.Option(
            None,
            "--image",
            help="Sandbox image to use (default: the configured one).",
        ),
    ) -> None:
        """Prove the real container path on this host.

        The repository's own test suite runs inside the container, through the
        same preflight and the same executor the repair uses, so a successful
        proof is evidence about the production path. Exit code 0 means the
        suite really ran inside the container and passed; a suite that fails
        there is reported as a failing suite, not as a tooling error.
        """
        ctx = get_ctx()
        config, _paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        target = Path(repo) if repo is not None else Path.cwd()
        try:
            proof = prove_sandbox(config, target, image=image)
        except AutoFixError as exc:
            report_command_error(ctx, exc)

        if ctx.json_mode:
            render_json(
                {"status": "ok" if proof.proven else "failed", **proof.to_dict()},
                ctx.console,
            )
        else:
            table = Table(title="CodeMend Sandbox Proof", show_header=False)
            table.add_column("Field", style="bold")
            table.add_column("Value")
            table.add_row("Image", proof.image)
            table.add_row("Runtime", proof.runtime)
            table.add_row("Command", " ".join(proof.command))
            table.add_row("Suite exit code", str(proof.exit_code))
            table.add_row(
                "Verdict",
                "[bold green]PROVEN[/bold green]"
                if proof.proven
                else (
                    "[bold yellow]SUITE COULD NOT RUN[/bold yellow]"
                    if proof.verdict == SUITE_COULD_NOT_RUN
                    else "[bold red]SUITE FAILED[/bold red]"
                ),
            )
            table.add_row("Detail", proof.detail)
            ctx.console.print(table)

        if not proof.proven:
            # A suite that ran and failed is a failed verification (5); a suite
            # that never ran (a collection error, usually the image missing the
            # repository's dependencies) is a check that could not complete (4).
            raise typer.Exit(
                code=(
                    ExitCode.SCANNER_OR_CHECK_FAILURE
                    if proof.verdict == SUITE_COULD_NOT_RUN
                    else ExitCode.REPAIR_UNVERIFIED_OR_REJECTED
                )
            )

    @sandbox_app.command(name="build-image")
    def sandbox_build_image_cmd(
        repo: Path = typer.Argument(
            ...,
            help="The repository whose dependencies the image carries.",
        ),
        image: str = typer.Option(
            None,
            "--image",
            help="Image name to build (default: one derived from the repository).",
        ),
    ) -> None:
        """Build the derived sandbox image that carries the repository's dependencies.

        The image is built FROM the configured base sandbox image and installs
        the prefetched wheelhouse with --no-index --find-links --require-hashes,
        so the build needs no network. The image carries the scanner tools AND
        this repository's dependencies, so the judging run needs no virtualenv,
        no bind mount and no writable environment area. Exit code 9 when the
        runtime or the build fails.
        """
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        target = Path(repo)
        wheelhouse = paths.artifacts_dir / config.sandbox.prefetch_wheelhouse
        base = config.sandbox.docker_image
        try:
            plan = build_derived_image(target, wheelhouse, base_image=base, image=image)
        except AutoFixError as exc:
            report_command_error(ctx, exc)
            return

        if ctx.json_mode:
            render_json({"status": "ok", **plan.to_dict()}, ctx.console)
        else:
            ctx.console.print(f"[bold green]Built derived image:[/bold green] {plan.image}")
            ctx.console.print(f"Base image: {plan.base_image}")
            ctx.console.print(
                f"Wheelhouse: {plan.wheelhouse} (lock sha256 {plan.lock_sha256})"
            )
            ctx.console.print(
                f'Set sandbox.derived_image = "{plan.image}" to judge in it.'
            )

    @sandbox_app.command(name="prefetch")
    def sandbox_prefetch_cmd(
        repo: Path = typer.Option(
            None,
            "--repo",
            help="Repository whose dependencies are resolved "
            "(default: the current directory).",
        ),
        wheelhouse: Path = typer.Option(
            None,
            "--wheelhouse",
            help="Directory the resolved wheels are written to "
            "(default: the configured wheelhouse).",
        ),
    ) -> None:
        """Resolve a repository's dependencies into a wheelhouse.

        The judging container denies network egress, so a repository whose test
        dependencies are not in the image cannot be judged there. This command
        resolves them in a DISPOSABLE CONTAINER -- the host only orchestrates
        and never fetches a dependency -- into a wheelhouse the container
        installs from with --no-index --require-hashes. Nothing is downloaded
        unless this command asks for it.
        """
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(get_ctx(), None)
        target = Path(repo) if repo is not None else Path.cwd()
        destination = (
            Path(wheelhouse)
            if wheelhouse is not None
            else paths.artifacts_dir / config.sandbox.prefetch_wheelhouse
        )
        try:
            # The manifest is the single source of truth for the image's
            # interpreter, and the wheels must match it. A configured target
            # that differs would resolve wheels the image cannot install, so it
            # is refused here rather than failing later inside the container.
            image = manifest_image()
        except Exception:  # noqa: BLE001 - the manifest is optional here
            image = {}
        manifest_python = str(image.get("python") or "").strip()
        if manifest_python and manifest_python != config.sandbox.prefetch_python_version:
            report_command_error(
                ctx,
                PrefetchError(
                    "the configured prefetch target does not match the image: "
                    f"scanner-versions.toml pins the image to Python "
                    f"{manifest_python}, but the prefetch is configured for "
                    f"{config.sandbox.prefetch_python_version}. Rebuild the "
                    "image or point the prefetch at the interpreter it runs."
                ),
            )
        try:
            result = prefetch_dependencies(
                target,
                destination,
                platform=config.sandbox.prefetch_platform,
                python_version=config.sandbox.prefetch_python_version,
                implementation=config.sandbox.prefetch_implementation,
                abi=config.sandbox.prefetch_abi,
                image=config.sandbox.docker_image,
                network=config.sandbox.network,
                index_url=config.sandbox.prefetch_index_url,
                allow_host=config.sandbox.prefetch_on_host,
            )
        except PrefetchError as exc:
            report_command_error(ctx, exc)
            return

        if ctx.json_mode:
            render_json({"status": "ok", **result.to_dict()}, ctx.console)
        elif result.status == "nothing-to-prefetch":
            ctx.console.print(
                f"[bold yellow]Nothing to prefetch:[/bold yellow] {result.detail}"
            )
        else:
            where = (
                "in a disposable container"
                if result.resolved_on == "container"
                else "on the HOST - the operator's explicit opt-in"
            )
            ctx.console.print(
                f"[bold green]Prefetched[/bold green] {len(result.files)} file(s) "
                f"from {result.source} into {result.wheelhouse} (resolved {where})"
            )
