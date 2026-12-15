"""OpenCode CLI provider adapter (spec section 8.1).

The proposal names an "OpenCode CLI adapter as an optional provider" and
requires the provider layer to stay replaceable. This module drives a locally
installed ``opencode`` executable with an argument array -- never a shell
string -- and treats everything it returns as untrusted input that must
validate against the caller's schema.

Safety properties, mirroring the HTTP provider in ``openai_compat``:

* nothing is executed unless the operator opted in with
  ``llm.data_sharing_consent = true``;
* the prompt is redacted before it leaves this process;
* the child process is bounded by a timeout and an output cap, and is killed
  when it overruns;
* the response is parsed as JSON and admitted only through
  :mod:`autofix_os.llm.contract`: unknown fields, coerced values, and any
  payload that tries to approve itself, pick a filesystem root, or rewrite
  policy are typed rejections;
* a malformed, empty, oversized or non-JSON response raises a typed error. The
  adapter never falls back to a mock provider and never invents a result.

The adapter follows OpenCode's documented CLI contract: it writes the
redacted prompt to a temporary attachment file, invokes ``opencode run
--model <model> --format json --file <prompt-file>``, and asks the model to
follow that attached task. This avoids putting a potentially large prompt on
the process command line. The temporary file is deleted after the call, even
when the CLI fails or times out. Operators whose build differs can point
``REPOFIX_OPENCODE_BIN`` at a wrapper that normalises the flags.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from autofix_os.config.redaction import redact_string
from autofix_os.domain.errors import (
    AuthenticationError,
    ConfigurationError,
    PolicyViolationError,
)
from autofix_os.llm.budget import BudgetLedger, PriceTable, estimate_tokens
from autofix_os.llm.contract import (
    ContractViolationReason,
    OutputBudget,
    ProviderContractError,
    ProviderHealth,
    check_output_budget,
    validate_provider_output,
    validate_provider_payload,
)
from autofix_os.llm.llm import (
    BudgetConfig,
    BudgetExceededError,
    DataSharingPolicy,
    LLMMetadata,
    LLMResponse,
    LLMUsage,
    ProviderUnavailableError,
    RateLimitError,
)
from autofix_os.security.env import build_child_env

T = TypeVar("T", bound=BaseModel)

#: Default number of bytes of child output that are read.
DEFAULT_MAX_OUTPUT_BYTES = 1_000_000

#: Version probes are health checks and must not capture unbounded CLI output.
DEFAULT_MAX_VERSION_OUTPUT_BYTES = 4096

#: Environment variable that overrides the executable path.
BIN_ENV_VAR = "REPOFIX_OPENCODE_BIN"

#: The child never inherits the operator's environment: it gets the same
#: allowlist the sandboxed runners use, so an exported credential cannot be
#: picked up merely because the provider was selected.
_CHILD_ENV = build_child_env

#: The CLI is an operator-installed tool, not repository code, so it runs in a
#: neutral scratch directory instead of whatever repository the caller happens
#: to be standing in.
SAFE_CWD = Path(tempfile.gettempdir())


def _kill_process_tree(process: Any) -> None:
    """Kill a CLI and its descendants without invoking a shell.

    On POSIX the process starts a new session, so its process group is isolated.
    On Windows, taskkill /T is used with a fully qualified system path. If tree
    termination is unavailable, fall back to killing the direct child.
    """
    pid = getattr(process, "pid", None)
    if not isinstance(pid, int) or pid <= 0:
        with contextlib.suppress(OSError):
            process.kill()
        return

    if os.name == "nt":
        system_root = (
            os.environ.get("SYSTEMROOT")
            or os.environ.get("WINDIR")
            or r"C:\Windows"
        )
        taskkill = Path(system_root) / "System32" / "taskkill.exe"
        try:
            result = subprocess.run(
                [str(taskkill), "/PID", str(pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,
                timeout=2,
                check=False,
            )
            if result.returncode == 0:
                return
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        # POSIX-only: resolve the symbols portably so this module still type
        # checks on Windows, where killpg/SIGKILL do not exist.
        killpg = getattr(os, "killpg", None)
        sigkill = getattr(signal, "SIGKILL", None)
        if killpg is not None and sigkill is not None:
            try:
                # The child is launched with start_new_session=True, making pid
                # the isolated process-group ID. Kill even if the direct child
                # has already exited: a descendant may still own a pipe.
                killpg(pid, sigkill)
                return
            except ProcessLookupError:
                return
            except OSError:
                pass

    with contextlib.suppress(OSError):
        process.kill()


def _run_bounded(
    argv: list[str],
    *,
    timeout: float,
    max_output_bytes: int,
    env: dict[str, str],
    cwd: str,
) -> tuple[str, str, int, bool]:
    """Run a child while draining stdout/stderr under one combined byte cap.

    Reader threads keep both pipes moving to avoid deadlocks. Once the combined
    cap is crossed, the process tree is terminated and subsequent bytes are drained
    but not retained, so a noisy CLI cannot grow memory without bound.
    """
    popen_options: dict[str, Any] = {}
    if os.name == "nt":
        # A separate Windows process group lets taskkill /T terminate CLI
        # descendants when the output cap or timeout is reached.
        popen_options["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        # Give the child its own process group so grandchildren cannot keep
        # inherited stdout/stderr pipes open after the direct child is killed.
        popen_options["start_new_session"] = True

    process = subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=False,
        env=env,
        cwd=cwd,
        bufsize=0,
        **popen_options,
    )
    assert process.stdout is not None
    assert process.stderr is not None

    captured = {"stdout": bytearray(), "stderr": bytearray()}
    total_bytes = 0
    lock = threading.Lock()
    exceeded = threading.Event()

    def drain(name: str, stream: Any) -> None:
        nonlocal total_bytes
        while True:
            try:
                chunk = stream.read(8192)
            except (OSError, ValueError):
                return
            if not chunk:
                return
            with lock:
                if exceeded.is_set():
                    continue
                remaining = max_output_bytes - total_bytes
                if len(chunk) > remaining:
                    if remaining > 0:
                        captured[name].extend(chunk[:remaining])
                        total_bytes += remaining
                    exceeded.set()
                    with contextlib.suppress(OSError):
                        # Kill immediately: a child that ignores SIGTERM must
                        # not keep consuming CPU after crossing the hard cap.
                        _kill_process_tree(process)
                else:
                    captured[name].extend(chunk)
                    total_bytes += len(chunk)

    readers = [
        threading.Thread(target=drain, args=("stdout", process.stdout), daemon=True),
        threading.Thread(target=drain, args=("stderr", process.stderr), daemon=True),
    ]
    for reader in readers:
        reader.start()

    try:
        returncode = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_process_tree(process)
        process.wait()
        raise
    finally:
        # A CLI can exit while a descendant still owns an inherited pipe. Do
        # not leave that process or its reader threads behind after a nominally
        # successful exit: allow a short drain window, then terminate the
        # isolated process tree and join readers within a second bounded window.
        drain_deadline = time.monotonic() + 1.0
        for reader in readers:
            reader.join(timeout=max(0.0, drain_deadline - time.monotonic()))
        if any(reader.is_alive() for reader in readers):
            _kill_process_tree(process)
            cleanup_deadline = time.monotonic() + 1.0
            for reader in readers:
                reader.join(timeout=max(0.0, cleanup_deadline - time.monotonic()))
        for stream in (process.stdout, process.stderr):
            with contextlib.suppress(OSError):
                stream.close()

    return (
        captured["stdout"].decode("utf-8", errors="replace"),
        captured["stderr"].decode("utf-8", errors="replace"),
        returncode,
        exceeded.is_set(),
    )


class OpenCodeCLIProvider:
    """Drives the OpenCode CLI as a structured-output provider."""

    name = "opencode"

    def __init__(
        self,
        *,
        model: str = "default",
        executable: str | None = None,
        timeout_seconds: float = 120.0,
        data_sharing_consent: bool = False,
        max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
        extra_args: tuple[str, ...] = (),
        price_table: PriceTable | None = None,
        cost_budget_cents: float | None = None,
    ) -> None:
        self.model = model
        self.executable = executable or os.environ.get(BIN_ENV_VAR, "opencode")
        self.timeout_seconds = float(timeout_seconds)
        self.data_sharing_consent = data_sharing_consent
        if type(max_output_bytes) is not int or max_output_bytes < 1:
            raise ValueError("max_output_bytes must be a positive integer")
        self.max_output_bytes = max_output_bytes
        self.extra_args = tuple(extra_args)
        self.call_history: list[dict[str, Any]] = []
        # The CLI does not report token usage, so its cost is an estimate of
        # the completion size. The caps still apply: an estimate that is over
        # the cap is refused.
        self._ledger = BudgetLedger(
            price_table=price_table if price_table is not None else PriceTable(),
            max_cost_cents_per_run=cost_budget_cents,
        )

    @property
    def total_cost_cents(self) -> float:
        """The cost charged to this provider instance so far, in cents."""
        return self._ledger.total_cost_cents

    # -- health ------------------------------------------------------------
    def version(self) -> str | None:
        """Return the installed CLI version, or None when it is absent.

        Health probes use the same streaming byte cap as completions. Even an
        operator-configured executable is untrusted and must not be able to
        allocate unbounded memory by flooding its version output.
        """
        try:
            stdout, stderr, returncode, exceeded = _run_bounded(
                [self.executable, "--version"],
                timeout=15,
                max_output_bytes=DEFAULT_MAX_VERSION_OUTPUT_BYTES,
                env=_CHILD_ENV(),
                cwd=str(SAFE_CWD),
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if returncode != 0 or exceeded:
            return None
        # Prefer non-empty stdout, then fall back to stderr. A successful CLI
        # may still emit only whitespace (or no output); health checks must
        # report that as unavailable rather than raising IndexError.
        output = stdout.strip() or stderr.strip()
        lines = output.splitlines()
        if not lines:
            return None
        # CLI version text is untrusted terminal output. Strip ANSI control
        # sequences and remaining control characters before exposing it in
        # health diagnostics or logs.
        line = re.sub(r"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])", "", lines[0])
        line = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", line).strip()
        return line[:200] or None

    def health_check(self) -> ProviderHealth:
        """Probe the installed CLI (``--version``) and report readiness.

        A missing binary, a failed ``--version``, or a withheld consent gate is
        reported as not-ok with the reason, never as silence.
        """
        if not self.data_sharing_consent:
            return ProviderHealth(
                ok=False,
                provider=self.name,
                model=self.model,
                detail="llm.data_sharing_consent is false; the CLI would not be run",
            )
        version = self.version()
        detail = version or f"the CLI at '{self.executable}' did not report a version"
        return ProviderHealth(
            ok=version is not None, provider=self.name, model=self.model, detail=detail
        )

    # -- invocation --------------------------------------------------------
    def _argv(self, prompt_file: Path) -> list[str]:
        # OpenCode's documented run command receives its message as an
        # argument and --file attaches the prompt. Passing only a short
        # instruction avoids command-line truncation while the redacted prompt
        # stays in a temporary file.
        return [
            self.executable,
            "run",
            "--model",
            self.model,
            "--format",
            "json",
            *self.extra_args,
            "--file",
            str(prompt_file),
            "Follow the attached task prompt exactly and return only the requested JSON object.",
        ]

    def _invoke(
        self, prompt: str, timeout: float, *, max_tokens: int
    ) -> tuple[dict[str, Any], str]:
        if not self.data_sharing_consent:
            raise PolicyViolationError(
                "The opencode provider runs an external CLI but llm.data_sharing_consent is "
                "false. No process was started. Review docs/llm.md, then set "
                "data_sharing_consent = true."
            )
        safe_prompt = redact_string(prompt)
        prompt_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                suffix=".txt",
                prefix="autofix-opencode-prompt-",
                dir=str(SAFE_CWD),
                delete=False,
            ) as prompt_file:
                prompt_file.write(safe_prompt)
                prompt_path = Path(prompt_file.name)

            argv = self._argv(prompt_path)
            try:
                stdout, stderr, returncode, output_exceeded = _run_bounded(
                    argv,
                    timeout=timeout,
                    max_output_bytes=self.max_output_bytes,
                    env=_CHILD_ENV(),
                    cwd=str(SAFE_CWD),
                )
            finally:
                # The attached prompt may contain repository context. Always
                # remove the temporary copy, including on timeout or failure.
                if prompt_path is not None:
                    prompt_path.unlink(missing_ok=True)
        except FileNotFoundError as exc:
            raise ProviderUnavailableError(
                f"The opencode CLI was not found at '{self.executable}'. Install it or set "
                f"{BIN_ENV_VAR} to its path. No result was produced."
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise BudgetExceededError(
                f"The opencode CLI exceeded its {timeout:.0f}s timeout and was terminated."
            ) from exc
        except OSError as exc:
            raise ProviderUnavailableError(f"Failed to start the opencode CLI: {exc}") from exc

        if output_exceeded:
            raise ProviderContractError(
                ContractViolationReason.OUTPUT_TOO_LARGE,
                field_path="opencode output",
                detail=(
                    "combined stdout/stderr exceeded the configured "
                    f"{self.max_output_bytes}-byte cap; the process was terminated"
                ),
            )
        if returncode != 0:
            lowered = stderr.lower()
            if "rate limit" in lowered or "429" in lowered:
                raise RateLimitError("The opencode CLI reported a rate limit.")
            raise ProviderUnavailableError(
                f"The opencode CLI exited with code {returncode}: "
                f"{redact_string(stderr.strip())[:400]}"
            )
        # Reject oversized/truncated output rather than validating a fragment.
        check_output_budget(
            stdout,
            OutputBudget(max_bytes=self.max_output_bytes, max_tokens=max_tokens),
            field_path="opencode stdout",
        )
        return self._parse(stdout), stdout

    @staticmethod
    def _text_from_events(events: list[dict[str, Any]]) -> str:
        """Extract final text from OpenCode's newline-delimited JSON events.

        OpenCode emits updated text parts inside type=text events. The most
        recent value for each part is its accumulated text. Compatible CLIs
        that emit text_delta events are supported as well.
        """
        parts: dict[str, str] = {}
        deltas: list[str] = []
        for event in events:
            part = event.get("part")
            event_type = event.get("type")
            if isinstance(part, dict) and part.get("type") == "text":
                value = part.get("text")
                if isinstance(value, str):
                    part_id = str(part.get("id") or f"part-{len(parts)}")
                    parts[part_id] = value
            elif event_type in {"text_delta", "text-delta"}:
                value = event.get("text")
                if not isinstance(value, str):
                    value = event.get("delta")
                if isinstance(value, str):
                    deltas.append(value)
        if parts:
            return "".join(parts.values())
        return "".join(deltas)

    def _parse(self, stdout: str) -> dict[str, Any]:
        text = stdout.strip()
        if not text:
            raise ProviderUnavailableError("The opencode CLI returned no output.")
        try:
            parsed: Any = json.loads(text)
            # A single JSON event is also one valid JSON document and must be unwrapped.
            if isinstance(parsed, dict) and isinstance(parsed.get("part"), dict):
                text_output = self._text_from_events([parsed])
                if text_output:
                    parsed = self._parse_fenced(text_output)
        except json.JSONDecodeError:
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            events: list[dict[str, Any]] = []
            for line in lines:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    events = []
                    break
                if not isinstance(event, dict):
                    events = []
                    break
                events.append(event)
            if events and any(isinstance(event.get("part"), dict) for event in events):
                text_output = self._text_from_events(events)
                if not text_output:
                    raise ProviderUnavailableError(
                        "The opencode CLI returned JSON events but no text completion."
                    ) from None
                try:
                    parsed = json.loads(text_output.strip())
                except json.JSONDecodeError:
                    parsed = self._parse_fenced(text_output)
            else:
                parsed = self._parse_fenced(text)
        if not isinstance(parsed, dict):
            raise ProviderUnavailableError(
                "The opencode CLI returned a JSON value that is not an object; it cannot be "
                "validated against the requested schema."
            )
        return parsed

    @staticmethod
    def _parse_fenced(text: str) -> Any:
        """Recover a JSON object from a fenced or prefixed CLI response."""
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            raise ProviderUnavailableError(
                "The opencode CLI output was not valid JSON and contained no JSON object."
            )
        candidate = text[start : end + 1]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError as exc:
            raise ProviderUnavailableError(
                "The opencode CLI output was not valid JSON."
            ) from exc

    # -- provider protocol -------------------------------------------------
    def complete_structured(
        self,
        prompt: str,
        schema: dict[str, Any],
        *,
        max_tokens: int = 2048,
        timeout: int = 60,
    ) -> dict[str, Any]:
        """Return the raw JSON object the CLI produced, after contract checks."""
        parsed, _raw = self._invoke(prompt, float(timeout), max_tokens=max_tokens)
        return validate_provider_payload(parsed)

    def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        *,
        budget: BudgetConfig | None = None,
        policy: DataSharingPolicy | None = None,
    ) -> LLMResponse[T]:
        """Return a schema-validated response with usage and metadata."""
        if budget is None:
            budget = BudgetConfig()
        if policy is not None:
            policy.assert_provider_allowed(self.name)

        start = time.perf_counter()
        attempts = 0
        # Before the call: refuse it when its worst case already breaks a cap.
        self._ledger.preflight(
            model=self.model,
            estimated_prompt_tokens=estimate_tokens(prompt),
            max_completion_tokens=budget.max_tokens,
            max_cost_cents=budget.max_cost_cents,
        )
        while True:
            try:
                raw, stdout = self._invoke(
                    prompt, budget.timeout_seconds, max_tokens=budget.max_tokens
                )
                break
            except RateLimitError:
                # Bounded retry with backoff, matching the HTTP adapter. A
                # contract violation is deterministic and never retried.
                if attempts >= budget.max_retries:
                    raise
                time.sleep(min(budget.retry_backoff_factor * (2**attempts), 5.0))
                attempts += 1
        latency = time.perf_counter() - start

        parsed = validate_provider_output(raw, schema)
        # The CLI reports no token counts, so the usage is estimated from the
        # size of what it printed. The cost is charged from that estimate.
        estimated_tokens = max(1, len(stdout) // 4)
        usage = LLMUsage(
            prompt_tokens=estimated_tokens // 2,
            completion_tokens=estimated_tokens - estimated_tokens // 2,
            total_tokens=estimated_tokens,
            estimated_cost_cents=0.0,
        )
        usage.estimated_cost_cents = self._ledger.settle(
            model=self.model,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            max_cost_cents=budget.max_cost_cents,
        )
        metadata = LLMMetadata(
            provider=self.name,
            model=self.model,
            latency_seconds=latency,
            retries_attempted=attempts,
            fallback_used=False,
        )
        # Keep retained history consistent with the redacted prompt sent to the CLI.
        # Prompts can contain repository secrets even when subprocess input is sanitized.
        self.call_history.append({"prompt": redact_string(prompt), "parsed": parsed, "usage": usage})
        return LLMResponse(parsed=parsed, raw_content=raw, usage=usage, metadata=metadata)


def build_opencode_provider(
    *,
    model: str,
    executable: str | None = None,
    timeout_seconds: float = 120.0,
    data_sharing_consent: bool = False,
    price_table: PriceTable | None = None,
    cost_budget_cents: float | None = None,
) -> OpenCodeCLIProvider:
    """Construct the provider, refusing to start when it is not configured."""
    if not model:
        raise ConfigurationError("llm.model must be set when provider = 'opencode'.")
    return OpenCodeCLIProvider(
        model=model,
        executable=executable,
        timeout_seconds=timeout_seconds,
        data_sharing_consent=data_sharing_consent,
        price_table=price_table,
        cost_budget_cents=cost_budget_cents,
    )


def opencode_auth_hint() -> str:
    """Human-readable hint shown when the CLI is missing."""
    return (
        "Install the OpenCode CLI and ensure it is on PATH, or set "
        f"{BIN_ENV_VAR} to its full path."
    )


__all__ = [
    "AuthenticationError",
    "OpenCodeCLIProvider",
    "build_opencode_provider",
    "opencode_auth_hint",
]
