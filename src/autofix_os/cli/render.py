"""Terminal rendering using Rich for CodeMend."""

from __future__ import annotations

import json
import os
import sys
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table

from autofix_os.cli.doctor import DiagnosticResult
from autofix_os.security.redaction import redact_text
from autofix_os.telemetry.logging import sanitize_terminal_string


def get_console(no_color: bool = False, stderr: bool = False) -> Console:
    force_no_color = no_color or bool(os.environ.get("NO_COLOR"))
    return Console(
        stderr=stderr,
        no_color=force_no_color,
        highlight=not force_no_color,
        legacy_windows=False,
    )


def render_doctor_results(results: list[DiagnosticResult], console: Console) -> None:
    table = Table(title="CodeMend Environment Diagnostics (Doctor)", show_header=True, header_style="bold cyan")
    table.add_column("Category", style="dim", width=16)
    table.add_column("Component", style="bold", width=22)
    table.add_column("Status", justify="center", width=10)
    table.add_column("Details & Recommendations")

    status_badges = {
        "ok": "[green][PASS][/green]",
        "warning": "[yellow][WARN][/yellow]",
        "error": "[red][FAIL][/red]",
        "skipped": "[dim][SKIP][/dim]",
    }

    for item in results:
        badge = status_badges.get(item.status, item.status)
        details = sanitize_terminal_string(item.message)
        if item.details:
            details += f"\n[dim]{sanitize_terminal_string(item.details)}[/dim]"
        if item.remediation:
            details += f"\n[cyan]Fix:[/cyan] {sanitize_terminal_string(item.remediation)}"
        table.add_row(item.category, item.name, badge, details)

    console.print(table)


def render_scan_result(result: Any, console: Console) -> None:
    """Human-readable scan outcome: matrix, per-scanner status and GAPS.

    The word "clean" is never emitted unless the run genuinely completed every
    configured scanner with no findings (``ScanResult.clean`` is true).
    """
    console.print(
        f"[bold green]Scan finished.[/bold green] Run ID: [bold cyan]{result.run_id}[/bold cyan]",
        soft_wrap=True,
    )
    console.print(f"Repository ID: {sanitize_terminal_string(result.repository_id)}", soft_wrap=True)
    console.print(
        f"Base commit:   {sanitize_terminal_string(result.base_commit_sha[:12])} "
        f"(dirty: {result.is_dirty})",
        soft_wrap=True,
    )
    console.print(f"Matrix:        {result.matrix_id}", soft_wrap=True)
    console.print(f"Status:        {result.status}", soft_wrap=True)

    scanners = sorted(result.scanners, key=lambda item: str(item.get("scanner_id") or ""))
    if scanners:
        console.print("Scanners:", soft_wrap=True)
        for document in scanners:
            scanner_id = str(document.get("scanner_id") or "unknown")
            status = str(document.get("status") or "unknown")
            version = str(document.get("scanner_version") or "unknown")
            exit_code = document.get("exit_code")
            duration = document.get("duration_seconds")
            duration_text = f"{float(duration):.2f}s" if isinstance(duration, (int, float)) else "-"
            line = (
                f"  {scanner_id}: {status} (version={version}, exit="
                f"{exit_code if exit_code is not None else '-'}, {duration_text}, "
                f"findings={document.get('findings_count', 0)})"
            )
            reason = document.get("reason")
            if status != "completed" and reason:
                line += f" - {sanitize_terminal_string(str(reason))}"
            console.print(line, markup=False, soft_wrap=True)
    else:
        console.print("Scanners:    (none recorded)", soft_wrap=True)

    counts = result.findings_by_severity
    console.print(
        "Findings:    "
        f"{result.findings_count} total "
        f"({counts.get('critical', 0)} critical, {counts.get('high', 0)} high, "
        f"{counts.get('medium', 0)} medium, {counts.get('low', 0)} low, "
        f"{counts.get('info', 0)} info) from {len(result.scanners_run)} scanner(s) that ran",
        soft_wrap=True,
    )

    if result.gaps:
        console.print("GAPS (scanners that did not run):", soft_wrap=True)
        for gap in result.gaps:
            console.print(f"  - {sanitize_terminal_string(gap)}", markup=False, soft_wrap=True)

    if result.clean:
        console.print(
            "Result: clean - every configured scanner ran and reported no findings.",
            soft_wrap=True,
        )
    else:
        console.print(
            "[bold yellow]Result: not a pass[/bold yellow] - see findings and GAPS above "
            f"(exit code {result.exit_code.value}).",
            soft_wrap=True,
        )

    if result.errors:
        console.print("Notes:", soft_wrap=True)
        for error in result.errors:
            console.print(f"  ! {sanitize_terminal_string(error)}", markup=False, soft_wrap=True)


def render_diff(diff_text: str, console: Console, title: str = "Candidate Patch Diff") -> None:
    if not diff_text or not diff_text.strip():
        console.print("[dim]No diff content available.[/dim]")
        return
    sanitized = sanitize_terminal_string(redact_text(diff_text))
    syntax = Syntax(sanitized, "diff", theme="monokai", line_numbers=True)
    console.print(Panel(syntax, title=title, expand=False))


def render_json(data: dict[str, Any] | list[Any], console: Console) -> None:
    formatted = json.dumps(data, indent=2, default=str)
    # Output json directly to stdout
    sys.stdout.write(formatted + "\n")
    sys.stdout.flush()


def render_table(
    title: str,
    headers: list[str],
    rows: list[list[str]],
    console: Console,
    styles: list[str] | None = None,
) -> None:
    table = Table(title=title, show_header=True, header_style="bold magenta")
    for i, h in enumerate(headers):
        style = styles[i] if styles and i < len(styles) else None
        table.add_column(h, style=style)
    for row in rows:
        table.add_row(*[sanitize_terminal_string(cell) for cell in row])
    console.print(table)
