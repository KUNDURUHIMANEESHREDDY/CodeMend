"""AutoFix OS — Terminal-First CLI Application Entrypoint."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, NoReturn

import tomlkit
import typer
import typer.core
from rich.table import Table

from autofix_os.application.backup_service import BackupError, BackupService
from autofix_os.cli.doctor import run_all_doctor_checks
from autofix_os.cli.render import get_console, render_doctor_results, render_json
from autofix_os.config import (
    get_default_paths,
    init_default_config_file,
    load_config,
    redact_dict,
)
from autofix_os.domain.errors import AutoFixError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.telemetry.logging import setup_logging

__version__ = "0.1.0"

class _DomainErrorGroup(typer.core.TyperGroup):
    """Render a domain error the way the CLI promises, wherever it is raised.

    ``main()`` renders an ``AutoFixError`` for the real process entry point,
    but Typer can also be invoked directly -- the tests do it through
    ``CliRunner`` -- and then an uncaught error leaves stdout empty and the
    exit code at 1. Every command passes through the group, so this is the
    one place where a refusal becomes a document plus its domain code.
    """

    def invoke(self, ctx: Any) -> Any:
        try:
            return super().invoke(ctx)
        except AutoFixError as exc:
            context = ctx.obj if isinstance(ctx.obj, CLIContext) else _get_context()
            report_command_error(context, exc)


app = typer.Typer(
    cls=_DomainErrorGroup,
    name="repofix",
    help="RepoFixOS — Terminal-first autonomous repository analysis and verified code repair.",
    no_args_is_help=True,
    add_completion=False,
)

# Subcommand groups
export_app = typer.Typer(name="export", help="Export patches, reports, and run artifacts.", no_args_is_help=True)
github_app = typer.Typer(name="github", help="GitHub repository integration and PR publishing.", no_args_is_help=True)
github_auth_app = typer.Typer(name="auth", help="GitHub CLI authentication status.", no_args_is_help=True)
config_app = typer.Typer(name="config", help="Configuration inspection and validation.", no_args_is_help=True)
policy_app = typer.Typer(name="policy", help="Policy inspection and validation.", no_args_is_help=True)
backup_app = typer.Typer(name="backup", help="Create and restore a consistent state backup.", no_args_is_help=True)
db_app = typer.Typer(name="db", help="Inspect the local state database and artifacts.", no_args_is_help=True)
sandbox_app = typer.Typer(name="sandbox", help="Build the sandbox image and prove the container path.", no_args_is_help=True)

github_app.add_typer(github_auth_app, name="auth")
app.add_typer(export_app, name="export")
app.add_typer(github_app, name="github")
app.add_typer(config_app, name="config")
app.add_typer(policy_app, name="policy")
app.add_typer(backup_app, name="backup")
app.add_typer(db_app, name="db")
app.add_typer(sandbox_app, name="sandbox")


# ---------------------------------------------------------------------------
# Global State & Callbacks
# ---------------------------------------------------------------------------

class CLIContext:
    def __init__(
        self,
        no_color: bool = False,
        quiet: bool = False,
        verbose: bool = False,
        debug: bool = False,
        json_mode: bool = False,
        config_path: Path | None = None,
        provider: str | None = None,
        model: str | None = None,
        no_model: bool = False,
        offline: bool = False,
        yes: bool = False,
    ) -> None:
        self.no_color = no_color
        self.quiet = quiet
        self.verbose = verbose
        self.debug = debug
        self.json_mode = json_mode
        # Global overrides from the proposal's option set (spec section 5.2).
        self.config_path = config_path
        self.provider = provider
        self.model = model
        self.no_model = no_model
        self.offline = offline
        self.yes = yes
        self.console = get_console(no_color=no_color)

        log_level = "DEBUG" if debug else "INFO" if verbose else "WARNING" if quiet else "INFO"
        setup_logging(level=log_level, json_format=json_mode)


_ctx: CLIContext | None = None


@app.callback()
def main_callback(
    ctx: typer.Context,
    no_color: bool = typer.Option(False, "--no-color", help="Disable ANSI color and styles in terminal output."),
    quiet: bool = typer.Option(False, "-q", "--quiet", help="Suppress non-essential progress and headers."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Show verbose progress and diagnostic details."),
    debug: bool = typer.Option(False, "--debug", help="Enable debug logging."),
    json_mode: bool = typer.Option(False, "--json", help="Emit machine-readable JSON output to stdout."),
    config_path: Path | None = typer.Option(
        None, "--config", "-c", help="Path to the configuration file to use instead of the default."
    ),
    provider: str | None = typer.Option(
        None, "--provider", help="Model provider to use for this run (e.g. mock, openai, ollama, opencode)."
    ),
    model: str | None = typer.Option(None, "--model", help="Provider-specific model identifier."),
    no_model: bool = typer.Option(
        False,
        "--no-model",
        help=(
            "Run without a model: no provider is constructed (llm.provider = none) and no "
            "model output is fabricated. Repairs use deterministic fixers only; a finding "
            "with no applicable fixer ends unresolved."
        ),
    ),
    offline: bool = typer.Option(
        False, "--offline", help="Prohibit network access; scanners that need it are reported as unavailable."
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        help=(
            "Confirm a protected action the policy has already permitted. "
            "It never bypasses a protected-operation rule."
        ),
    ),
) -> None:
    global _ctx
    _ctx = CLIContext(
        no_color=no_color,
        quiet=quiet,
        verbose=verbose,
        debug=debug,
        json_mode=json_mode,
        config_path=config_path,
        provider=provider,
        model=model,
        no_model=no_model,
        offline=offline,
        yes=yes,
    )
    ctx.obj = _ctx


def _get_context() -> CLIContext:
    global _ctx
    if _ctx is None:
        _ctx = CLIContext()
    return _ctx


# ---------------------------------------------------------------------------
# Top-level Commands: version, init, doctor
# ---------------------------------------------------------------------------

@app.command(name="version")
def version_cmd() -> None:
    """Print AutoFix OS version and build metadata."""
    ctx = _get_context()
    if ctx.json_mode:
        render_json(
            {
                "status": "success",
                "version": __version__,
                "platform": sys.platform,
                "python": sys.version.split()[0],
            },
            ctx.console,
        )
    else:
        ctx.console.print(f"[bold cyan]AutoFix OS[/bold cyan] version [bold green]{__version__}[/bold green]")


@app.command(name="init")
def init_cmd(
    force: bool = typer.Option(False, "--force", "-f", help="Overwrite existing configuration file."),
) -> None:
    """Initialize local state, database, directories, and default config.toml."""
    ctx = _get_context()
    paths = get_default_paths()
    paths.ensure_directories()
    config_file = init_default_config_file(paths=paths, overwrite=force)

    # Initialize SQLite database schema
    from autofix_os.persistence.database import init_db
    init_db(paths.db_path)

    if ctx.json_mode:
        render_json(
            {
                "status": "success",
                "config_file": str(config_file),
                "data_dir": str(paths.data_dir),
                "db_path": str(paths.db_path),
            },
            ctx.console,
        )
    else:
        ctx.console.print("[bold green]AutoFix OS initialized successfully.[/bold green]")
        ctx.console.print(f"Config file: [cyan]{config_file}[/cyan]")
        ctx.console.print(f"State DB:    [cyan]{paths.db_path}[/cyan]")
        ctx.console.print(f"Artifacts:   [cyan]{paths.artifacts_dir}[/cyan]")


@app.command(name="doctor")
def doctor_cmd() -> None:
    """Check Git, container runtime, scanners, GitHub CLI, and state health."""
    ctx = _get_context()
    config, paths = load_config()
    results = run_all_doctor_checks(config, paths)

    has_error = any(r.status == "error" for r in results)

    if ctx.json_mode:
        render_json(
            {
                "status": "failed" if has_error else "ok",
                "checks": [
                    {
                        "category": r.category,
                        "name": r.name,
                        "status": r.status,
                        "message": r.message,
                        "details": r.details,
                        "remediation": r.remediation,
                    }
                    for r in results
                ],
            },
            ctx.console,
        )
    else:
        render_doctor_results(results, ctx.console)

    if has_error:
        raise typer.Exit(code=ExitCode.SCANNER_OR_CHECK_FAILURE)


# ---------------------------------------------------------------------------
# Configuration & Policy Commands
# ---------------------------------------------------------------------------

@config_app.command(name="show")
def config_show(
    show_paths: bool = typer.Option(False, "--paths", help="Show system paths for config and data storage."),
) -> None:
    """Show effective configuration with secrets safely redacted."""
    ctx = _get_context()
    config, paths = load_config()

    if show_paths:
        data = {
            "config_dir": str(paths.config_dir),
            "config_file": str(paths.config_file),
            "data_dir": str(paths.data_dir),
            "db_path": str(paths.db_path),
            "artifacts_dir": str(paths.artifacts_dir),
            "worktrees_dir": str(paths.worktrees_dir),
        }
        if ctx.json_mode:
            render_json(data, ctx.console)
        else:
            table = Table(title="AutoFix OS Storage Paths")
            table.add_column("Resource", style="bold cyan")
            table.add_column("Filesystem Path")
            for k, v in data.items():
                table.add_row(k, v)
            ctx.console.print(table)
        return

    redacted_data = redact_dict(config.model_dump(mode="json"))
    if ctx.json_mode:
        render_json(redacted_data, ctx.console)
    else:
        from autofix_os.config.redaction import strip_none_values
        formatted = tomlkit.dumps(strip_none_values(redacted_data))
        ctx.console.print(formatted)


@config_app.command(name="validate")
def config_validate(
    config_path: Path | None = typer.Option(None, "--config", "-c", help="Path to config file to validate."),
) -> None:
    """Validate user configuration file syntax and schema."""
    ctx = _get_context()
    try:
        load_config(config_file_override=config_path)
        if ctx.json_mode:
            render_json({"status": "valid", "message": "Configuration is valid."}, ctx.console)
        else:
            ctx.console.print("[bold green][PASS] Configuration is valid.[/bold green]")
    except Exception as exc:
        if ctx.json_mode:
            render_json({"status": "invalid", "error": str(exc)}, ctx.console)
        else:
            ctx.console.print(f"[bold red][FAIL] Configuration error:[/bold red] {exc}")
        raise typer.Exit(code=ExitCode.INVALID_ARGUMENTS_OR_CONFIG) from None


@policy_app.command(name="show")
def policy_show() -> None:
    """Show the active repair and safety policy settings."""
    ctx = _get_context()
    config, _ = load_config()
    policy_data = config.policy.model_dump()
    if ctx.json_mode:
        render_json(policy_data, ctx.console)
    else:
        ctx.console.print(tomlkit.dumps({"policy": policy_data}))


@policy_app.command(name="validate")
def policy_validate(
    policy_file: Path = typer.Argument(..., help="Path to repository policy file to validate."),
) -> None:
    """Validate a repository policy file (.autofix.toml)."""
    ctx = _get_context()
    if not policy_file.exists():
        ctx.console.print(f"[bold red]File not found:[/bold red] {policy_file}")
        raise typer.Exit(code=ExitCode.INVALID_ARGUMENTS_OR_CONFIG)
    from autofix_os.config.loader import load_toml_file
    try:
        data = load_toml_file(policy_file)
        if ctx.json_mode:
            render_json({"status": "valid", "policy": data}, ctx.console)
        else:
            ctx.console.print(f"[bold green][PASS] Policy file {policy_file.name} is valid.[/bold green]")
    except Exception as exc:
        if ctx.json_mode:
            render_json({"status": "invalid", "error": str(exc)}, ctx.console)
        else:
            ctx.console.print(f"[bold red][FAIL] Policy validation error:[/bold red] {exc}")
        raise typer.Exit(code=ExitCode.INVALID_ARGUMENTS_OR_CONFIG) from None


# ---------------------------------------------------------------------------
# Backup, restore, and database health commands
# ---------------------------------------------------------------------------

def _report_backup_failure(ctx: CLIContext, exc: BackupError) -> NoReturn:
    """Print a backup failure to stderr (and as JSON when requested), then exit."""
    get_console(stderr=True).print(f"Backup error: {exc}", style="bold red", markup=False)
    if ctx.json_mode:
        render_json(
            {"status": "error", "error": str(exc), "exit_code": exc.exit_code},
            ctx.console,
        )
    raise typer.Exit(code=exc.exit_code)


@backup_app.command(name="create")
def backup_create_cmd(
    destination: Path = typer.Argument(..., help="New or empty directory to write the backup bundle into."),
) -> None:
    """Create a consistent, checksummed backup of the state database and artifacts."""
    ctx = _get_context()
    _config, paths = load_config()
    try:
        manifest = BackupService(paths.db_path, paths.artifacts_dir).create_backup(destination)
    except BackupError as exc:
        _report_backup_failure(ctx, exc)

    if ctx.json_mode:
        document = manifest.to_document()
        document["status"] = "created"
        document["backup_dir"] = str(destination)
        render_json(document, ctx.console)
    else:
        ctx.console.print(
            f"[bold green][OK][/bold green] Backup written to [cyan]{destination}[/cyan]"
        )
        ctx.console.print(
            f"Database: {manifest.database_size_bytes:,} bytes | "
            f"artifacts: {len(manifest.artifacts)} | schema version: {manifest.schema_version}"
        )
        for warning in manifest.warnings:
            ctx.console.print(f"[yellow]Warning:[/yellow] {warning}", markup=False)


@backup_app.command(name="restore")
def backup_restore_cmd(
    source: Path = typer.Argument(..., help="Backup bundle directory created by 'autofix backup create'."),
    force: bool = typer.Option(
        False,
        "--force",
        help="Replace an existing non-empty live database and artifact directory.",
    ),
) -> None:
    """Verify a backup bundle and atomically replace live state with it."""
    ctx = _get_context()
    _config, paths = load_config()
    try:
        result = BackupService(paths.db_path, paths.artifacts_dir).restore_backup(
            source, force=force
        )
    except BackupError as exc:
        _report_backup_failure(ctx, exc)

    if ctx.json_mode:
        render_json(result.to_document(), ctx.console)
    else:
        ctx.console.print(
            f"[bold green][OK][/bold green] Restored state from [cyan]{result.backup_dir}[/cyan]"
        )
        ctx.console.print(f"Database: {result.database_path}")
        ctx.console.print(f"Artifacts restored: {result.artifacts_restored}")
        if result.forced:
            ctx.console.print("[yellow]Existing live state was replaced (--force).[/yellow]")
        for warning in result.warnings:
            ctx.console.print(f"[yellow]Warning:[/yellow] {warning}", markup=False)


@db_app.command(name="check")
def db_check_cmd(
    json_output: bool = typer.Option(
        False, "--json", help="Emit the health report as JSON to stdout."
    ),
) -> None:
    """Check SQLite integrity, foreign keys, WAL mode, and artifact checksums."""
    ctx = _get_context()
    _config, paths = load_config()
    report = BackupService(paths.db_path, paths.artifacts_dir).run_check()

    if json_output or ctx.json_mode:
        render_json(report.to_document(), ctx.console)
    else:
        table = Table(title="AutoFix OS Database Check", show_header=True, header_style="bold cyan")
        table.add_column("Check", style="bold")
        table.add_column("Result", width=10)
        table.add_column("Details")
        table.add_row(
            "SQLite integrity_check",
            "[PASS]" if report.integrity_ok else "[FAIL]",
            report.integrity_check,
        )
        table.add_row(
            "Foreign keys",
            "[PASS]" if not report.foreign_key_violations else "[FAIL]",
            f"{len(report.foreign_key_violations)} violation(s)",
        )
        table.add_row(
            "WAL journal mode",
            "[PASS]" if report.wal_enabled else "[FAIL]",
            report.journal_mode,
        )
        table.add_row(
            "Artifacts",
            "[PASS]" if not report.artifacts_missing and not report.artifacts_mismatched else "[FAIL]",
            f"{report.artifacts_ok}/{report.artifacts_checked} verified",
        )
        table.add_row(
            "Schema version",
            "INFO",
            f"{report.schema_version} ({report.table_count} tables)",
        )
        ctx.console.print(table)
        for missing_path in report.artifacts_missing:
            ctx.console.print(f"  missing artifact: {missing_path}", markup=False)
        for mismatch in report.artifacts_mismatched:
            ctx.console.print(f"  checksum mismatch: {mismatch['path']}", markup=False)
        for error in report.errors:
            ctx.console.print(f"  error: {error}", markup=False)
        if report.ok:
            ctx.console.print("[bold green]Result: OK[/bold green]")
        else:
            ctx.console.print("[bold red]Result: FAILED[/bold red]")

    if not report.ok:
        raise typer.Exit(code=ExitCode.SCANNER_OR_CHECK_FAILURE)


# ---------------------------------------------------------------------------
# Import core application workflows
# ---------------------------------------------------------------------------
from autofix_os.cli.commands import (  # noqa: E402
    register_application_commands,
    report_command_error,
)
from autofix_os.cli.review_commands import register_review_commands  # noqa: E402
from autofix_os.cli.spec_commands import register_spec_commands  # noqa: E402

register_application_commands(app, export_app, github_app, github_auth_app, sandbox_app, _get_context)
register_spec_commands(app, github_app, _get_context)
register_review_commands(github_app, _get_context)


# ---------------------------------------------------------------------------
# CLI Entrypoint Wrapper
# ---------------------------------------------------------------------------

def main() -> None:
    try:
        app()
    except AutoFixError as exc:
        ctx = _get_context()
        if ctx.json_mode:
            render_json({"status": "error", "error": str(exc), "exit_code": exc.exit_code}, ctx.console)
        else:
            get_console(stderr=True).print(f"[bold red]Error:[/bold red] {exc}")
        sys.exit(exc.exit_code)
    except typer.Exit:
        raise
    except Exception as exc:
        ctx = _get_context()
        if ctx.json_mode:
            render_json({"status": "internal_error", "error": str(exc), "exit_code": ExitCode.INTERNAL_ERROR}, ctx.console)
        else:
            get_console(stderr=True).print(f"[bold red]Internal error:[/bold red] {exc}")
        sys.exit(ExitCode.INTERNAL_ERROR)


if __name__ == "__main__":
    main()
