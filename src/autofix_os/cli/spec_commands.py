"""CodeMend command-contract commands (spec sections 5.1, 5.2, 6.4, 11.3).

The engine already knows how to scan, repair, verify and publish. What it did
not expose is the *operator contract* the proposal specifies: the ``audit``,
``plan``, ``fix``, ``accept``, ``reject``, ``history`` and ``purge`` commands,
the ``github audit``/``fix``/``pr`` trio, and the profile / budget / offline /
no-model / scope / yes options.

Every command here is a thin wrapper over an existing application service. No
engine behaviour changes, and nothing here can mark a patch verified: the
verification engine remains the only writer of that state.

Two deliberate scope decisions are documented in the help text and in
``docs/cli-reference.md``:

* ``--include`` / ``--exclude`` filter the *findings* that are retained and
  planned. Scanners still execute repository-wide, because the underlying
  tools are repository-oriented; pretending to narrow their input would
  overstate the coverage.
* ``audit`` is read-only in its default mode, exactly as the proposal
  requires. ``--propose-fixes`` is the explicit opt-in to candidate patches.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

import typer
from rich.table import Table

from autofix_os.application.apply_service import ApplyService
from autofix_os.application.export_service import ExportService, finding_document
from autofix_os.application.github_service import GitHubService
from autofix_os.application.lifecycle_service import LifecycleService
from autofix_os.application.query_service import QueryService
from autofix_os.application.repair_service import RepairService
from autofix_os.application.scan_service import ScanService
from autofix_os.audit.audit import record_event
from autofix_os.cli.render import render_diff, render_json, render_scan_result
from autofix_os.config.loader import load_config
from autofix_os.config.profiles import (
    SPEC_MODES,
    apply_profile,
    default_profile_for_mode,
    mode_allows_repair,
    resolve_mode,
)
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import RepairAttempt, RepairTask
from autofix_os.domain.errors import AutoFixError, PolicyViolationError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.llm.llm import NO_MODEL_PROVIDER
from autofix_os.persistence.database import get_session
from autofix_os.policy.policy import eligible_for_autorepair
from autofix_os.policy.risk_tiers import (
    classify_risk,
    may_accept_unattended,
    requires_approval,
    tier_description,
)
from autofix_os.security.redaction import safe_subprocess_message
from autofix_os.telemetry.logging import sanitize_terminal_string

_DURATION_RE = re.compile(r"^(?P<value>\d+)\s*(?P<unit>[smhd])?$", re.IGNORECASE)

#: Verification checks required for a finding of a given category.
_REQUIRED_CHECKS: dict[str, tuple[str, ...]] = {
    "formatting": ("lint",),
    "lint": ("lint",),
    "code_quality": ("lint", "unit-tests"),
    "type_error": ("type-check", "unit-tests"),
    "bug": ("unit-tests",),
    "test": ("unit-tests",),
    "security": ("scanner-rescan", "secret-scan"),
    "secrets": ("secret-scan",),
    "dependency": ("dependency-audit",),
    "config": ("scanner-rescan",),
    "ci": ("scanner-rescan",),
    "infra": ("scanner-rescan",),
}


def parse_duration(text: str) -> int:
    """Parse ``30m`` / ``90s`` / ``2h`` / ``1800`` into whole seconds."""
    match = _DURATION_RE.match((text or "").strip())
    if not match:
        raise AutoFixError(
            f"Invalid duration {text!r}. Use a number with an optional s/m/h suffix, e.g. 30m.",
            ExitCode.INVALID_ARGUMENTS_OR_CONFIG,
        )
    value = int(match.group("value"))
    unit = (match.group("unit") or "s").lower()
    factor = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
    seconds = value * factor
    if seconds <= 0:
        raise AutoFixError(
            f"Invalid duration {text!r}: the budget must be positive.", ExitCode.INVALID_ARGUMENTS_OR_CONFIG
        )
    return seconds


def _matches_any(path: str, patterns: Sequence[str]) -> bool:
    normalised = path.replace("\\", "/")
    return any(fnmatch(normalised, pattern) for pattern in patterns)


def apply_scope(
    findings: list[dict[str, Any]],
    include: Sequence[str],
    exclude: Sequence[str],
) -> list[dict[str, Any]]:
    """Filter findings by path scope. ``include`` wins over ``exclude``."""
    if not include and not exclude:
        return findings
    kept: list[dict[str, Any]] = []
    for finding in findings:
        path = str(finding.get("file_path") or "")
        if include and not _matches_any(path, include):
            continue
        if exclude and _matches_any(path, exclude):
            continue
        kept.append(finding)
    return kept


def budget_overrides(
    *,
    max_attempts: int | None,
    time_budget: str | None,
    file_budget: int | None,
    diff_budget: int | None,
) -> dict[str, Any]:
    resources: dict[str, Any] = {}
    if max_attempts is not None:
        resources["max_attempts_per_finding"] = max_attempts
    if time_budget is not None:
        resources["wall_clock_timeout_seconds"] = parse_duration(time_budget)
    if file_budget is not None:
        resources["max_changed_files_per_repair"] = file_budget
    if diff_budget is not None:
        resources["max_changed_lines_per_repair"] = diff_budget
    return {"resources": resources} if resources else {}


def resolve_config(
    ctx: Any,
    repo_path: Path | None,
    *,
    mode: str | None = None,
    profile: str | None = None,
    overrides: dict[str, Any] | None = None,
) -> tuple[AutoFixConfig, Any, str, str]:
    """Resolve the effective configuration for a command.

    Returns ``(config, paths, spec_mode, internal_mode)``. Global options
    (``--provider``, ``--model``, ``--no-model``, ``--offline``, ``--config``)
    are applied here, so every command honours them the same way.
    """
    merged: dict[str, Any] = {}
    for key, value in (overrides or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key].update(value)
        else:
            merged[key] = value

    llm: dict[str, Any] = {}
    if getattr(ctx, "provider", None):
        llm["provider"] = ctx.provider
    if getattr(ctx, "model", None):
        llm["model"] = ctx.model
    if getattr(ctx, "no_model", False):
        # --no-model forces the deterministic path: no provider, no consent, no
        # repository content leaving the machine -- and, crucially, no test
        # double either. ``none`` resolves to NullLLMProvider, which refuses to
        # produce output, so a repair under --no-model can only come from a
        # deterministic fixer and never from fabricated model output.
        llm["provider"] = NO_MODEL_PROVIDER
        llm["data_sharing_consent"] = False
    if llm:
        merged.setdefault("llm", {}).update(llm)

    if getattr(ctx, "offline", False):
        merged.setdefault("sandbox", {})["deny_network"] = True

    config, paths = load_config(
        repo_path=repo_path,
        config_file_override=getattr(ctx, "config_path", None),
        cli_overrides=merged or None,
    )

    spec_mode, internal_mode = resolve_mode(mode) if mode else ("audit", "report")
    chosen_profile = profile or default_profile_for_mode(spec_mode)
    if chosen_profile:
        config = apply_profile(config, chosen_profile)
    if getattr(ctx, "offline", False):
        # A scanner that needs the network cannot run offline. It is moved to
        # the optional set so the run reports a coverage gap instead of
        # silently pretending the check happened.
        from autofix_os.scanners.matrix import NETWORK_REQUIRED_SCANNER_IDS

        blocked = [s for s in config.scanners.enabled if s in NETWORK_REQUIRED_SCANNER_IDS]
        if blocked:
            scanners = config.scanners.model_copy(
                update={
                    "enabled": [s for s in config.scanners.enabled if s not in NETWORK_REQUIRED_SCANNER_IDS],
                    "optional": [*config.scanners.optional, *blocked],
                }
            )
            config = config.model_copy(update={"scanners": scanners})
    return config, paths, spec_mode, internal_mode


def register_spec_commands(
    app: typer.Typer,
    github_app: typer.Typer,
    get_ctx: Callable[[], Any],
) -> None:
    """Register the proposal's command contract on the CLI."""

    # -----------------------------------------------------------------------
    # audit
    # -----------------------------------------------------------------------
    @app.command(name="audit")
    def audit_cmd(
        path: Path = typer.Argument(Path("."), help="Path to the repository to audit."),
        profile: str = typer.Option(
            "standard", "--profile", "-p", help="Audit profile: minimal | standard | production | security."
        ),
        mode: str = typer.Option("audit", "--mode", "-m", help=f"Mode: {' | '.join(SPEC_MODES)}."),
        propose_fixes: bool = typer.Option(
            False, "--propose-fixes", help="Generate candidate patches instead of only reporting."
        ),
        max_attempts: int | None = typer.Option(None, "--max-attempts", help="Max repair attempts per finding."),
        time_budget: str | None = typer.Option(None, "--time-budget", help="Wall-clock budget, e.g. 30m."),
        file_budget: int | None = typer.Option(None, "--file-budget", help="Max files changed in one run."),
        diff_budget: int | None = typer.Option(None, "--diff-budget", help="Max changed lines in one patch."),
        include: list[str] = typer.Option([], "--include", help="Keep findings under these path globs only."),
        exclude: list[str] = typer.Option([], "--exclude", help="Drop findings under these path globs."),
    ) -> None:
        """Run a named audit profile and produce ranked findings and a report.

        Read-only by default: the repository is never modified. ``--propose-fixes``
        is the explicit opt-in to generating candidate patches in an isolated
        worktree.
        """
        ctx = get_ctx()
        effective_mode = "assist" if propose_fixes else mode
        config, paths, spec_mode, internal_mode = resolve_config(
            ctx,
            path,
            mode=effective_mode,
            profile=profile,
            overrides=budget_overrides(
                max_attempts=max_attempts,
                time_budget=time_budget,
                file_budget=file_budget,
                diff_budget=diff_budget,
            ),
        )
        scan_svc = ScanService(config=config, artifacts_dir=paths.artifacts_dir)
        target = Path(path) if path is not None else Path(".")

        with get_session(paths.db_path) as db:
            result = scan_svc.execute_scan(db, target_path=target, mode=internal_mode)
            findings = list(result.findings)
            scoped = apply_scope(findings, include, exclude)
            dropped = len(findings) - len(scoped)

        if ctx.json_mode:
            document = result.to_dict()
            document["mode"] = spec_mode
            document["profile"] = profile
            document["findings"] = scoped
            document["findings_dropped_by_scope"] = dropped
            render_json(document, ctx.console)
        else:
            render_scan_result(result, ctx.console)
            ctx.console.print(
                f"Mode: {spec_mode} | Profile: {profile} | "
                f"Scope: {len(scoped)} finding(s) kept, {dropped} dropped by --include/--exclude"
            )
            if not mode_allows_repair(spec_mode):
                ctx.console.print("No patch was generated and no file was modified.")

        if result.exit_code != ExitCode.SUCCESS:
            raise typer.Exit(code=result.exit_code)

    # -----------------------------------------------------------------------
    # plan
    # -----------------------------------------------------------------------
    @app.command(name="plan")
    def plan_cmd(
        run_id: str = typer.Argument(..., help="Run ID to plan repairs for."),
        limit: int = typer.Option(50, "--limit", "-n", help="Maximum number of plan entries to show."),
    ) -> None:
        """Show the ordered repair plan for a run, with risk tier and approval need.

        The plan is a proposal: nothing is patched, executed or accepted. Each
        entry states the checks a candidate would have to pass.
        """
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(ctx, None)
        query_svc = QueryService()

        with get_session(paths.db_path) as db:
            run_id = query_svc.resolve_run_id(db, run_id)
            query_svc.get_run(db, run_id)
            findings = query_svc.list_findings(db, run_id, sort="severity", limit=limit)
            documents = [finding_document(db, finding, paths.artifacts_dir) for finding in findings]

        allowed = config.policy.allowed_repair_categories
        entries: list[dict[str, Any]] = []
        for order, document in enumerate(documents, start=1):
            category = str(document.get("category") or "")
            severity = str(document.get("severity") or "")
            tier = classify_risk(category, severity, [str(document.get("file_path") or "")])
            eligible = eligible_for_autorepair(
                category,
                str(document.get("confidence") or ""),
                severity,
                allowed,
            )
            entries.append(
                {
                    "order": order,
                    "finding_id": document.get("id"),
                    "severity": severity,
                    "category": category,
                    "title": document.get("title"),
                    "location": f"{document.get('file_path') or 'unknown'}:{document.get('start_line') or '?'}",
                    "risk_tier": tier.value,
                    "risk": tier_description(tier),
                    "requires_approval": requires_approval(tier),
                    "auto_acceptable": may_accept_unattended(tier),
                    "eligible_for_repair": eligible,
                    "required_checks": list(_REQUIRED_CHECKS.get(category, ("scanner-rescan",))),
                    "remediation": document.get("remediation"),
                }
            )

        if ctx.json_mode:
            render_json({"run_id": run_id, "plan": entries}, ctx.console)
            return

        table = Table(title=f"Repair Plan for Run {run_id[:8]}", show_header=True, header_style="bold cyan")
        table.add_column("#", justify="right", width=4)
        table.add_column("Severity", width=10)
        table.add_column("Tier", width=6)
        table.add_column("Finding", width=14)
        table.add_column("Location")
        table.add_column("Approval", width=10)
        for entry in entries:
            approval = "required" if entry["requires_approval"] else "not required"
            table.add_row(
                str(entry["order"]),
                str(entry["severity"]).upper(),
                str(entry["risk_tier"]),
                str(entry["finding_id"])[:12],
                str(entry["location"]),
                approval,
            )
        ctx.console.print(table)
        blocked = sum(1 for e in entries if not e["eligible_for_repair"])
        ctx.console.print(
            f"{len(entries)} finding(s) planned; {blocked} are outside the active repair policy "
            "and would not be attempted."
        )

    # -----------------------------------------------------------------------
    # fix
    # -----------------------------------------------------------------------
    @app.command(name="fix")
    def fix_cmd(
        path: Path = typer.Argument(Path("."), help="Path to the repository to repair."),
        mode: str = typer.Option("assist", "--mode", "-m", help=f"Mode: {' | '.join(SPEC_MODES)}."),
        profile: str | None = typer.Option(None, "--profile", "-p", help="Audit profile."),
        max_attempts: int | None = typer.Option(None, "--max-attempts", help="Max repair attempts per finding."),
        time_budget: str | None = typer.Option(None, "--time-budget", help="Wall-clock budget, e.g. 30m."),
        file_budget: int | None = typer.Option(None, "--file-budget", help="Max files changed in one run."),
        diff_budget: int | None = typer.Option(None, "--diff-budget", help="Max changed lines in one patch."),
        include: list[str] = typer.Option([], "--include", help="Attempt only findings under these path globs."),
        exclude: list[str] = typer.Option([], "--exclude", help="Never attempt findings under these path globs."),
    ) -> None:
        """Generate and validate candidate repairs in an isolated worktree.

        The original branch is never modified and nothing is accepted: a
        candidate must be inspected with ``diff``/``verify`` and then accepted
        explicitly with ``accept``.
        """
        ctx = get_ctx()
        config, paths, spec_mode, internal_mode = resolve_config(
            ctx,
            path,
            mode=mode,
            profile=profile,
            overrides=budget_overrides(
                max_attempts=max_attempts,
                time_budget=time_budget,
                file_budget=file_budget,
                diff_budget=diff_budget,
            ),
        )
        if not mode_allows_repair(spec_mode):
            raise AutoFixError(
                f"Mode '{spec_mode}' is read-only. Use --mode assist or --mode safe-auto to "
                "generate candidate patches.",
                ExitCode.INVALID_ARGUMENTS_OR_CONFIG,
            )

        scan_svc = ScanService(config=config, artifacts_dir=paths.artifacts_dir)
        repair_svc = RepairService(
            config=config,
            artifacts_dir=paths.artifacts_dir,
            worktrees_dir=paths.worktrees_dir,
        )
        target = Path(path) if path is not None else Path(".")
        allowed = config.policy.allowed_repair_categories
        cap = max(0, int(config.resources.total_findings_cap))

        attempted = 0
        verified = 0
        skipped = 0
        errors: list[str] = []

        with get_session(paths.db_path) as db:
            scan_res = scan_svc.execute_scan(db, target_path=target, mode=internal_mode)
            candidates = apply_scope(list(scan_res.findings), include, exclude)
            eligible = [
                finding
                for finding in candidates
                if eligible_for_autorepair(
                    str(finding.get("category") or ""),
                    str(finding.get("confidence") or ""),
                    str(finding.get("severity") or ""),
                    allowed,
                )
            ][:cap]
            skipped = len(candidates) - len(eligible)

            for finding in eligible:
                finding_id = str(finding["id"])
                title = str(finding.get("title") or finding_id)
                try:
                    rep = repair_svc.execute_repair_for_finding(
                        db, run_id=scan_res.run_id, finding_id=finding_id
                    )
                    attempted += 1
                    if rep.status == "verified":
                        verified += 1
                except PolicyViolationError:
                    skipped += 1
                except Exception as exc:  # noqa: BLE001 - one finding must not abort the queue
                    skipped += 1
                    errors.append(
                        f"{sanitize_terminal_string(title)}: {sanitize_terminal_string(str(exc))}"
                    )

        if ctx.json_mode:
            document = scan_res.to_dict()
            document["mode"] = spec_mode
            document["repairs_attempted"] = attempted
            document["repairs_verified"] = verified
            document["repairs_skipped"] = skipped
            document["repair_errors"] = errors
            render_json(document, ctx.console)
        else:
            render_scan_result(scan_res, ctx.console)
            ctx.console.print(
                f"Candidates: {attempted} attempted, {verified} verified, {skipped} skipped by policy/budget."
            )
            for error in errors:
                ctx.console.print(f"[yellow]Repair error:[/yellow] {error}", markup=False)
            ctx.console.print(
                "No change was written to the original branch. Inspect with "
                f"`repofix diff {scan_res.run_id}` and accept explicitly to transfer a patch."
            )

        if scan_res.exit_code == ExitCode.SCANNER_OR_CHECK_FAILURE:
            raise typer.Exit(code=scan_res.exit_code)
        if scan_res.exit_code == ExitCode.POLICY_VIOLATION:
            raise typer.Exit(code=scan_res.exit_code)
        if attempted and verified == 0:
            raise typer.Exit(code=ExitCode.REPAIR_UNVERIFIED_OR_REJECTED)

    # -----------------------------------------------------------------------
    # accept / reject
    # -----------------------------------------------------------------------
    @app.command(name="accept")
    def accept_cmd(
        run_id: str = typer.Argument(..., help="Run ID of the verified repair."),
        branch: str = typer.Option(..., "--branch", "-b", help="Repair branch to create."),
        approver: str | None = typer.Option(
            None, "--approver", help="Identity recorded on the approval (defaults to $AUTOFIX_APPROVER)."
        ),
    ) -> None:
        """Transfer a verified candidate patch to a dedicated repair branch.

        Only a patch with persisted verification evidence is accepted. The
        original worktree is never rewritten and the source branch is never
        committed to.
        """
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(ctx, None)
        approval = config.approval.accept_repairs
        if approval == "deny":
            raise AutoFixError(
                'Accepting repairs is denied by policy (approval.accept_repairs = "deny").',
                ExitCode.APPROVAL_REQUIRED,
            )
        if approval == "required" and not getattr(ctx, "yes", False):
            raise AutoFixError(
                "Accepting a repair needs an explicit approval. Re-run with --yes, or set "
                'approval.accept_repairs = "allow" in the configuration.',
                ExitCode.APPROVAL_REQUIRED,
            )
        # The acceptance is the explicit human approval path, so it runs with
        # assist semantics and crosses the guarded transition (CodeMend 3.2).
        apply_svc = ApplyService(config, mode="assist")
        query_svc = QueryService()

        with get_session(paths.db_path) as db:
            run_id = query_svc.resolve_run_id(db, run_id)
            commit_sha = apply_svc.apply_verified_patch(
                db, run_id, new_branch=branch, approver=approver or os.environ.get("AUTOFIX_APPROVER")
            )

        if ctx.json_mode:
            render_json(
                {"status": "accepted", "branch": branch, "commit_sha": commit_sha}, ctx.console
            )
        else:
            ctx.console.print(
                f"[bold green][OK] Verified patch accepted onto new branch:[/bold green] "
                f"[bold cyan]{branch}[/bold cyan]"
            )
            ctx.console.print(f"Commit SHA: [dim]{commit_sha}[/dim]")

    @app.command(name="reject")
    def reject_cmd(
        run_id: str = typer.Argument(..., help="Run ID of the candidate to reject."),
        finding: str | None = typer.Option(None, "--finding", "-f", help="Reject only this finding."),
        purge_worktree: bool = typer.Option(
            False, "--purge-worktree", help="Also remove the candidate worktree for this run."
        ),
    ) -> None:
        """Mark a candidate patch rejected and record why.

        Rejecting never touches the source worktree. With ``--purge-worktree``
        only the isolated candidate workspace created by this tool is removed.
        """
        ctx = get_ctx()
        _config, paths, _spec_mode, _internal_mode = resolve_config(ctx, None)
        query_svc = QueryService()
        rejected: list[str] = []

        with get_session(paths.db_path) as db:
            run_id = query_svc.resolve_run_id(db, run_id)
            run = query_svc.get_run(db, run_id)
            query = db.query(RepairAttempt).filter(RepairAttempt.analysis_run_id == run_id)
            if finding:
                query = query.filter(RepairAttempt.finding_id == finding)
            for attempt in query.all():
                if attempt.status in ("rejected", "cancelled"):
                    continue
                attempt.status = "rejected"
                attempt.result_summary = attempt.result_summary or "Rejected by operator"
                rejected.append(attempt.id)
                record_event(
                    db,
                    repository_id=run.repository_id,
                    analysis_run_id=run.id,
                    repair_attempt_id=attempt.id,
                    event_type="candidate_rejected",
                    actor="autofix_cli",
                    details={"reason": "operator rejected the candidate patch"},
                )
            db.query(RepairTask).filter(
                RepairTask.analysis_run_id == run_id, RepairTask.status.notin_(["cancelled"])
            ).update({"status": "rejected"}, synchronize_session=False)
            db.commit()

        removed: list[str] = []
        if purge_worktree:
            lifecycle = LifecycleService(paths.worktrees_dir, paths.artifacts_dir)
            with get_session(paths.db_path) as db:
                summary = lifecycle.clean_resources(db, dry_run=False)
            removed = summary.worktrees_removed

        if ctx.json_mode:
            render_json(
                {
                    "status": "rejected",
                    "run_id": run_id,
                    "rejected_attempts": rejected,
                    "worktrees_removed": removed,
                },
                ctx.console,
            )
        else:
            ctx.console.print(
                f"[bold yellow]Rejected {len(rejected)} candidate attempt(s) for run {run_id}.[/bold yellow]"
            )
            if removed:
                ctx.console.print(f"Removed candidate worktrees: {len(removed)}")

    # -----------------------------------------------------------------------
    # history / purge
    # -----------------------------------------------------------------------
    @app.command(name="history")
    def history_cmd(
        limit: int = typer.Option(20, "--limit", "-n", help="Max number of runs to display."),
    ) -> None:
        """List prior runs with their outcome."""
        ctx = get_ctx()
        _config, paths, _spec_mode, _internal_mode = resolve_config(ctx, None)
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
                        "mode": r.mode,
                        "outcome": r.status,
                        "findings_count": r.findings_count,
                        "started_at": r.started_at,
                        "finished_at": r.finished_at,
                    }
                    for r in runs
                ],
                ctx.console,
            )
            return

        table = Table(title="Run History", show_header=True, header_style="bold cyan")
        table.add_column("Run ID", style="bold", width=36)
        table.add_column("Outcome", width=12)
        table.add_column("Mode", width=12)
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

    @app.command(name="purge")
    def purge_cmd(
        dry_run: bool = typer.Option(
            True, "--dry-run/--execute", help="Preview what would be removed (default) or remove it."
        ),
    ) -> None:
        """Preview and remove expired run artifacts according to the retention policy.

        The default is a preview. Nothing is deleted without ``--execute``.
        """
        ctx = get_ctx()
        _config, paths, _spec_mode, _internal_mode = resolve_config(ctx, None)
        lifecycle = LifecycleService(paths.worktrees_dir, paths.artifacts_dir)

        with get_session(paths.db_path) as db:
            summary = lifecycle.clean_resources(db, dry_run=dry_run)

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
            label = "DRY RUN" if summary.dry_run else "EXECUTED"
            ctx.console.print(f"[bold cyan]Retention purge ({label}):[/bold cyan]")
            ctx.console.print(f"Worktrees: {len(summary.worktrees_removed)}")
            ctx.console.print(f"Artifacts: {len(summary.artifacts_removed)}")
            ctx.console.print(f"Bytes freed: {summary.bytes_freed:,}")
            if summary.dry_run:
                ctx.console.print("Nothing was deleted. Re-run with --execute to remove them.")

    # -----------------------------------------------------------------------
    # github audit / fix / pr
    # -----------------------------------------------------------------------
    @github_app.command(name="audit")
    def github_audit_cmd(
        owner_repo: str = typer.Argument(..., help="GitHub repository in OWNER/REPO format."),
        ref: str | None = typer.Option(None, "--ref", help="Branch or commit ref to audit."),
        profile: str = typer.Option(
            "standard", "--profile", "-p", help="Audit profile: minimal | standard | production | security."
        ),
    ) -> None:
        """Audit a remote repository without changing the remote or any local branch."""
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(ctx, None, profile=profile)
        gh_svc = GitHubService(config, paths.data_dir)
        target_dir = gh_svc.clone_or_fetch(owner_repo, ref=ref)

        scan_svc = ScanService(config=config, artifacts_dir=paths.artifacts_dir)
        with get_session(paths.db_path) as db:
            result = scan_svc.execute_scan(db, target_path=target_dir, mode="report", ref=ref)

        if ctx.json_mode:
            document = result.to_dict()
            document["repository"] = owner_repo
            document["profile"] = profile
            render_json(document, ctx.console)
        else:
            ctx.console.print(
                f"[bold green]GitHub audit completed for {sanitize_terminal_string(owner_repo)}.[/bold green]"
            )
            render_scan_result(result, ctx.console)

        if result.exit_code != ExitCode.SUCCESS:
            raise typer.Exit(code=result.exit_code)

    @github_app.command(name="fix")
    def github_fix_cmd(
        owner_repo: str = typer.Argument(..., help="GitHub repository in OWNER/REPO format."),
        ref: str | None = typer.Option(None, "--ref", help="Branch or commit ref to repair from."),
        mode: str = typer.Option("assist", "--mode", "-m", help=f"Mode: {' | '.join(SPEC_MODES)}."),
        branch: str | None = typer.Option(
            None, "--branch", help="Local repair branch to create. Defaults to repofix/fix-<date>."
        ),
    ) -> None:
        """Prepare a repair branch in a local workspace. Nothing is pushed.

        The repository is cloned or fetched with the operator's existing Git
        authentication and a local repair branch is created at the requested
        ref. No remote write happens in this command.
        """
        ctx = get_ctx()
        config, paths, spec_mode, _internal_mode = resolve_config(ctx, None, mode=mode)
        gh_svc = GitHubService(config, paths.data_dir)
        target_dir = gh_svc.clone_or_fetch(owner_repo, ref=ref)

        branch_name = branch or f"repofix/fix-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}"
        from autofix_os.repository.git_adapter import get_head_sha

        base_sha = get_head_sha(target_dir) or ""
        created = _create_local_branch(target_dir, branch_name, base_sha)

        if ctx.json_mode:
            render_json(
                {
                    "status": "prepared",
                    "repository": owner_repo,
                    "workspace": str(target_dir),
                    "branch": branch_name,
                    "base_commit_sha": base_sha,
                    "branch_created": created,
                    "pushed": False,
                    "mode": spec_mode,
                },
                ctx.console,
            )
        else:
            ctx.console.print(
                f"[bold green]Repair workspace ready for {sanitize_terminal_string(owner_repo)}.[/bold green]"
            )
            ctx.console.print(f"Workspace: {target_dir}")
            ctx.console.print(f"Branch:    {branch_name} (created: {created})")
            ctx.console.print(f"Base:      {base_sha[:12]}")
            ctx.console.print("Nothing was pushed. Use `repofix github pr` to preview a pull request.")

    @github_app.command(name="pr")
    def github_pr_cmd(
        run_id: str = typer.Argument(..., help="Run ID of the accepted repair."),
        base: str | None = typer.Option(None, "--base", help="Base branch for the pull request."),
        draft: bool = typer.Option(True, "--draft-pr/--no-draft-pr", help="Open the PR as a draft."),
        create: bool = typer.Option(
            False, "--create", help="Actually create the pull request. Without it, only a preview is shown."
        ),
    ) -> None:
        """Preview a pull request for an accepted repair, and create it only on request.

        The preview states the title, body, branch, base and diff summary.
        Creating the pull request requires ``--create``; nothing is written to
        the remote otherwise.
        """
        ctx = get_ctx()
        config, paths, _spec_mode, _internal_mode = resolve_config(ctx, None)
        export_svc = ExportService(artifacts_dir=paths.artifacts_dir)
        query_svc = QueryService()

        with get_session(paths.db_path) as db:
            run_id = query_svc.resolve_run_id(db, run_id)
            diff_text = query_svc.get_diff(db, run_id)
            report = export_svc.generate_report(db, run_id=run_id, fmt="text")

        preview = {
            "run_id": run_id,
            "base": base or "main",
            "diff_lines": len(diff_text.splitlines()) if diff_text else 0,
            "report_excerpt": report.splitlines()[:40],
        }

        if not create:
            if ctx.json_mode:
                render_json({"status": "preview", **preview}, ctx.console)
            else:
                ctx.console.print("[bold cyan]Pull request preview[/bold cyan] (nothing was created)")
                ctx.console.print(f"Base:  {preview['base']}")
                ctx.console.print(f"Diff:  {preview['diff_lines']} line(s)")
                render_diff(diff_text, ctx.console, title=f"Candidate Patch for Run {run_id[:8]}")
                ctx.console.print("Re-run with --create to open the pull request.")
            return

        config, _paths, _spec_mode, _internal_mode = resolve_config(ctx, None)
        if config.approval.create_pull_request != "allow":
            # A remote write needs an explicit policy permission. --yes does
            # not bypass a protected-operation rule, so the policy has to
            # allow it.
            raise AutoFixError(
                "Creating a pull request is not permitted by policy "
                '(approval.create_pull_request = "'
                + config.approval.create_pull_request
                + '"). Set it to "allow" to permit this operation.',
                ExitCode.APPROVAL_REQUIRED,
            )
        gh_svc = GitHubService(config, paths.data_dir)
        with get_session(paths.db_path) as db:
            res = gh_svc.publish_pull_request(db, run_id, draft=draft)

        if ctx.json_mode:
            render_json(res, ctx.console)
        else:
            ctx.console.print(
                f"[bold green][OK] Pull request created:[/bold green] "
                f"{sanitize_terminal_string(str(res.get('title') or ''))}"
            )
            if res.get("pr_url"):
                ctx.console.print(f"PR: {sanitize_terminal_string(str(res['pr_url']))}")
            ctx.console.print("Auto-merge/deploy: disabled. Human review required.")


def _create_local_branch(repo_path: Path, branch: str, base_sha: str) -> bool:
    """Create *branch* at *base_sha* in the local clone. Never pushes.

    Returns True when the branch was created. The branch name is validated
    first: it is operator input and must never reach a shell.
    """
    if not branch or any(ch in branch for ch in " ~^:?*[\\") or branch.startswith("-"):
        raise AutoFixError(
            f"Invalid Git branch name: '{branch}'", ExitCode.INVALID_ARGUMENTS_OR_CONFIG
        )
    from autofix_os.github.runner import SubprocessRunner

    runner = SubprocessRunner()
    existing = runner.run(["git", "rev-parse", "--verify", branch], cwd=repo_path, timeout=30)
    if existing.ok:
        return False
    argv = ["git", "branch", branch]
    if base_sha:
        argv.append(base_sha)
    result = runner.run(argv, cwd=repo_path, timeout=30)
    if not result.ok:
        raise AutoFixError(
            f"Failed to create local repair branch {branch}: {safe_subprocess_message(result.combined_output)}",
            ExitCode.INTERNAL_ERROR,
        )
    return True
