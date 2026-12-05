# LLM providers

This document states **exactly** what the LLM layer does in this tree, how to
configure it, and what it deliberately does not do. It reflects
`src/autofix_os/llm/openai_compat.py` as tested by
`tests/unit/test_llm_provider.py`; if the two disagree, the code and tests win.

## 1. Status at a glance

| Provider value | Implementation | Network I/O |
| --- | --- | --- |
| `none` (the default) | `NullLLMProvider` (refuses to produce any output) | none |
| `mock` | `MockLLMProvider` (deterministic canned structured output) | none |
| `openai` | `OpenAICompatibleProvider` | yes, after consent |
| `custom` | `OpenAICompatibleProvider` (explicit endpoint required) | yes, after consent |
| `ollama` | `OpenAICompatibleProvider` (OpenAI-compatible API) | local HTTP, after consent |
| `opencode` | `OpenCodeCLIProvider` (operator-installed CLI) | local subprocess; network depends on OpenCode's configured model/provider |
| `anthropic` | **unsupported**: `ConfigurationError` at build time | none |

The default is `none`: no model is contacted at all, and the deterministic
path (scanning and the deterministic fixers) needs no key, no endpoint and no
consent (`src/autofix_os/config/schema.py:123`). `mock` -- the deterministic
test double -- is an explicit opt-in, never a default and never a silent
fallback: a configured real provider is **never** replaced by it
(`src/autofix_os/llm/openai_compat.py:660`,
`tests/unit/test_llm_provider.py::test_factory_builds_real_provider_and_never_substitutes_mock`).

The `opencode` provider drives an operator-installed CLI
(`src/autofix_os/llm/openai_compat.py:668`). That child process is started with
the minimal allowlist from `security.env.build_child_env`
(`src/autofix_os/llm/opencode.py:77`) and a neutral working directory
(`src/autofix_os/llm/opencode.py:82`), so an exported `*_KEY`, `*TOKEN` or
`AWS_*` credential cannot be picked up merely because the provider was
selected
(`tests/unit/test_opencode_env.py::test_invoke_scrubs_credentials_from_the_child_environment`,
`tests/unit/test_opencode_env.py::test_version_probe_scrubs_the_environment_too`).

## 2. Configuration

Existing config fields are sufficient; the price table below is the one
addition.

### OpenCode CLI provider

Use `provider = "opencode"` when AutoFix should invoke an already installed
OpenCode CLI rather than make a direct OpenAI-compatible HTTP request:

```toml
[llm]
provider = "opencode"
model = "provider/model-id" # exact model identifier accepted by your OpenCode CLI
request_timeout_seconds = 120
data_sharing_consent = true
```

This adapter does not use `llm.endpoint` or `llm.api_key`. Install and
authenticate/configure OpenCode separately, and make its executable available
on `PATH`; set `REPOFIX_OPENCODE_BIN` when the executable is elsewhere. The
adapter invokes the CLI with a fixed argument array (no shell), sends a
redacted prompt through a temporary attachment file, applies a timeout and
output cap, and validates the returned JSON against AutoFix's strict schema.
The child receives AutoFix's allowlisted environment, not the caller's full
environment. OpenCode may itself contact a hosted model according to its own
configuration; selecting this adapter does not imply local inference.

The runtime default remains `none`. Selecting `opencode` is an explicit
operator choice and still requires `data_sharing_consent = true`; no mock or
other provider is used as a silent fallback.

```toml
[llm]
provider = "openai"              # none (default) | mock | openai | custom | ollama
model = "gpt-4o-mini"
endpoint = "https://api.openai.com/v1"  # optional for openai/ollama, required for custom
api_key = "..."                  # or AUTOFIX_LLM_API_KEY / OPENAI_API_KEY
request_timeout_seconds = 60
token_budget_per_run = 100000
cost_ceiling_cents = 500.0       # the run-level cumulative cost cap
data_sharing_consent = true      # mandatory for every provider except none/mock

# Prices, in cents per million tokens. The shipped table covers the common
# OpenAI models; override any entry, and add any model you use.
[llm.prices.gpt-4o]
input_cents_per_million = 250.0
output_cents_per_million = 1000.0

[llm.prices.gpt-4o-mini]
input_cents_per_million = 15.0
output_cents_per_million = 60.0
```

A model id is matched against the table exactly, then against the **longest**
entry it starts with, so `gpt-4o` covers `gpt-4o-2024-08-06` and
`gpt-4o-mini` is not priced as `gpt-4o` when both are listed. A model with no
entry falls back to `llm.default_price`, which is zero: the token caps still
apply to it, its **cost** cap cannot.

The shipped prices are a **snapshot** of the public list prices, not a live
feed (`config/schema.py`, `DEFAULT_MODEL_PRICES`). A stale price makes the cap
wrong, not merely imprecise: check the vendor's price list and override the
entry in `config.toml`.

The proposal's `[provider]` section is accepted as an alias for `[llm]`: the
loader maps `name`, `request_timeout_seconds`, `max_context_chars` and
`send_repository_context` onto the `[llm]` fields, and `enabled = false`
resolves to `none` -- no model, not a fake model (`src/autofix_os/config/loader.py:116`,
`tests/unit/test_spec_contract.py::test_disabled_provider_section_means_no_model`).

Environment overrides already implemented by `config/loader.py`:

- `AUTOFIX_LLM_PROVIDER`
- `AUTOFIX_LLM_API_KEY` (fallback: `OPENAI_API_KEY`)

### Endpoint defaults

`endpoint` is explicit at the provider boundary. When `llm.endpoint` is unset,
the factory uses these documented defaults:

- `openai` -> `https://api.openai.com/v1`
- `ollama` -> `http://localhost:11434/v1`
- `custom` -> no default; `ConfigurationError`

The provider always appends `/chat/completions` to the configured base URL.
Redirects are not followed.

## 3. Consent gate

If `llm.provider` is a hosted provider (anything other than `none` or `mock`)
and `llm.data_sharing_consent` is false (`src/autofix_os/llm/openai_compat.py:694`):

1. `build_llm_provider(config)` raises `PolicyViolationError` (exit code 3)
   **before constructing a client**.
2. Even if a provider is constructed directly with `data_sharing_consent=False`,
   every public completion method raises `PolicyViolationError` before creating
   an `httpx` client. The unit test asserts the transport call count is zero.

There is no bypass flag and no implicit consent.

## 4. Factory and integration contract

```python
from autofix_os.config.schema import AutoFixConfig, LLMConfig
from autofix_os.llm import LLMProvider, build_llm_provider

provider: LLMProvider = build_llm_provider(config)          # AutoFixConfig
provider = build_llm_provider(config.llm)                   # or LLMConfig
```

Signature:

```python
def build_llm_provider(
    config: AutoFixConfig | LLMConfig,
    *,
    transport: httpx.BaseTransport | None = None,   # tests only
) -> LLMProvider: ...
```

Build-time failures:

| Condition | Exception | Exit code |
| --- | --- | --- |
| hosted provider + consent false | `PolicyViolationError` | 3 |  (`src/autofix_os/llm/openai_compat.py:694`) |
| `openai` without an API key | `ConfigurationError` | 2 |
| `custom` without `endpoint` | `ConfigurationError` | 2 |
| `anthropic` | `ConfigurationError` (explicit, not faked) | 2 |
| unknown provider value | `ConfigurationError` | 2 |

`build_llm_provider` returns a `MockLLMProvider` only when
`llm.provider == "mock"` (`src/autofix_os/llm/openai_compat.py:660`) and a
`NullLLMProvider` when it is `"none"`
(`src/autofix_os/llm/openai_compat.py:662`,
`tests/unit/test_llm_provider.py::test_default_config_is_no_model_and_never_the_test_double`).
`FallbackLLMProvider` still exists in `llm/llm.py` but the factory never uses
it, so there is no hidden fallback.

## 5. Request and response contract

Request: `POST {base_url}/chat/completions` with

- `Authorization: Bearer <api_key>` (only when a key is configured);
- `model`, `messages` (system + user), `temperature: 0`, `max_tokens`, `stream: false`;
- `response_format: {"type": "json_object"}` by default (client-side `json_mode`
  can disable it by constructing the provider directly). With
  `llm.structured_output = "json_schema"` and a supplied schema, strict
  provider-enforced output is requested instead:
  `response_format: {"type": "json_schema", "json_schema": {"name":
  "codemend_output", "strict": true, "schema": ...}}`.

The Pydantic JSON schema is embedded in the system message and validated
client-side with the existing `DiagnosisReport` / `RepairPlan` schemas through
`validate_model_output`. `json_object` mode is not enforced by the remote
provider; `json_schema` mode is, when the server implements it. The default is
`json_object` because many OpenAI-compatible servers reject `json_schema`.

Response handling:

- reads the body as a stream and aborts past the byte cap;
- requires a JSON object envelope with `choices[0].message.content`;
- accepts string content or a list of `{"text": ...}` parts;
- strips a single surrounding markdown code fence;
- parses the completion as a JSON object;
- extracts `usage.prompt_tokens` / `completion_tokens` / `total_tokens` when
  present (zeros when absent).

## 6. Error mapping

Every provider failure is a typed `AutoFixError`, so the CLI's standard error
handler can return the right exit code.

| Condition | Exception | Exit code |
| --- | --- | --- |
| consent missing or provider not allowed by policy | `PolicyViolationError` / `DataPolicyViolationError` | 3 |
| HTTP 401 or 403 | `AuthenticationError` | 7 |
| HTTP 429, any 5xx, other 4xx, connect/transport error | `ProviderFailureError` | 7 |
| request timeout | `ProviderTimeoutError` | 7 |
| non-JSON body, non-object JSON, missing envelope, empty completion, byte cap | `MalformedResponseError` (an `OutputValidationError`) | 7 |
| JSON valid but schema-invalid | `OutputValidationError` | 7 |
| token budget exhausted | `BudgetExceededError` | 6 |

Error messages never include the API key, request headers, prompts, or response
bodies.

## 7. Data handling and redaction

Before a request body is built:

1. `security.redaction.redact_text` runs over the prompt;
2. `config.redaction.redact_string` runs over the result;
3. the configured API key is replaced with `[REDACTED_API_KEY]` if it appears
   in the prompt.

`OpenAICompatibleProvider.sanitize_context(files, policy=None)` additionally
applies `sanitize_context_for_prompt`: excluded paths (`.env*`, `*.pem`,
`*.key`, `secrets/*`, `*secret*` by default), the context line cap, then both
redactors per file. Callers can pass the same `DataSharingPolicy` used by the
diagnosis/planning engines.

Exposed audit data (`provider.audit_metadata()`) contains only:

`provider`, `model`, `endpoint` (userinfo/query/fragment stripped), `requests`,
`latency_seconds`, `retries_attempted`, `prompt_tokens`, `completion_tokens`,
`total_tokens`, `total_tokens_used`, `token_budget`, `estimated_cost_cents`.

It contains no prompts, completions, headers, or keys. `repr(provider)` also
omits the key.

## 8. Limits and budgets

- **Response size**: 1,000,000 decoded bytes by default (`max_response_bytes`
  constructor argument); exceeding it raises `MalformedResponseError`.
- **Output tokens**: requested `max_tokens` is clamped to
  `min(caller request, 4096, remaining per-run budget)`.
- **Per-run token budget**: from `llm.token_budget_per_run`; cumulative
  `usage.total_tokens` is tracked and exceeding the budget raises
  `BudgetExceededError`.
- **Timeout**: `httpx` timeout from `llm.request_timeout_seconds`, further
  clamped by `BudgetConfig.timeout_seconds` when the high-level API is used.
- **Retries**: zero by default. The constructor accepts `max_retries` (capped at
  5) with exponential backoff capped at 5 seconds; timeouts, 401/403, malformed
  output and schema errors are never retried.

### The cost caps are enforced, not just reported

The cost of a call is computed from the **token usage the vendor reported** and
the price table, and it is checked twice (`src/autofix_os/llm/budget.py`):

1. **Before the call.** The worst case for the request is priced (the prompt
   as it will be sent, plus the maximum completion the request may produce)
   and compared with the per-request cap (`BudgetConfig.max_cost_cents`) and
   with the run-level cap (`llm.cost_ceiling_cents`). If the worst case does
   not fit, the request is **not sent** and `BudgetExceededError` is raised.
2. **After the call.** The reported usage is charged against the same caps. A
   call that went over raises `BudgetExceededError`; the money it really cost
   is still recorded, because refusing to account for it would make the cap a
   lie.

Either refusal **ends the workflow**: the provider instance is marked
exhausted and every later call raises before it reaches the vendor. A call
refused before it was sent costs nothing and is not billed onward.

The provider reports the running total in its audit metadata
(`total_cost_cents`, `cost_budget_cents`, `estimated_cost_cents`). If cumulative
float accounting overflows after a provider has already billed a request, the
ledger trips and audit metadata emits `total_cost_cents: null` with
`cost_accounting_overflowed: true`. This preserves the overflow signal without
writing non-standard `Infinity` values into persisted JSON.

## 9. What does **not** work (residual gaps)

- **Anthropic is not implemented.** No fake shim exists; it fails loudly.
- **Provider-enforced JSON schema is opt-in, not the default.** JSON mode is
  requested and the object is validated locally. `llm.structured_output =
  "json_schema"` asks a supporting server to enforce the schema strictly, but
  servers that reject `response_format` return HTTP 400 and surface as
  `ProviderFailureError`.
- **No caller-facing streaming or tool/function calling.**
- **The cost cap only binds for a priced model.** A model that is not in
  `llm.prices` and has no `llm.default_price` is treated as free, so its cost
  cap cannot bite; its token caps still do. The shipped price table is a
  snapshot, not a live feed.
- **The `opencode` CLI reports no token usage.** Its usage is estimated from
  the size of what it printed, so its cost is an estimate of the completion
  size; the caps still apply to that estimate.
- **No automatic fallback chain.** `FallbackLLMProvider` is available for
  explicit composition only.
- **No retries by default**, and no jitter when retries are enabled.
- **Pattern-based redaction only.** Unknown/high-entropy secret formats are not
  detected.
- **Usage accounting depends on the server.** If a provider omits `usage`, token
  counts are zero and the token budget cannot be enforced for that response.
- **Not exercised against a live vendor.** The adapter is exercised over real
  HTTP against a loopback server that speaks the OpenAI-compatible shape
  (`tests/integration/test_llm_provider_live_loopback.py`), and over an
  in-process `httpx.MockTransport` in the unit suite. Vendor-specific
  behaviour (a real vendor's own quirks, its authentication flow, its rate
  limits) is still unverified.
- **`RepairService` builds its provider with `build_llm_provider(config)`,
  so a misconfigured real provider fails at service construction.**
  `--no-model` resolves to `provider = "none"` -> `NullLLMProvider`, which
  refuses to produce output: no provider is contacted and no fabricated model
  output can become a patch. The test double `FakeLLMProvider` stays test-only
  and is not reachable through that flag
  (`src/autofix_os/llm/llm.py:478`,
  `tests/unit/test_no_model_deterministic_path.py::test_no_model_resolves_to_the_null_provider`).
  `--no-model` is one semantics on both flows: no model is contacted, no
  diagnosis is fabricated, the deterministic fixers still run, and a finding no
  deterministic fixer covers ends `unresolved` with the named reason
  `NO_DETERMINISTIC_FIXER_REASON` and exit code 5
  (`src/autofix_os/orchestration/repair_executor.py:78`,
  `src/autofix_os/application/repair_service.py:351`,
  `tests/unit/test_no_model_deterministic_path.py::test_no_model_without_a_deterministic_fixer_is_a_named_non_repair`).
  Under `--no-model` no plan row is written -- nothing was planned -- and the
  attempt records `assessment = "not_run"` and
  `plan = {"model_assistance": "disabled"}`
  (`src/autofix_os/application/repair_service.py:246`,
  `src/autofix_os/application/repair_service.py:277`,
  `tests/integration/test_repair_service_gates.py::test_no_model_repair_runs_the_deterministic_fixer`).
  The repair under `--no-model` is therefore limited to the deterministic
  fixers; a model-produced diagnosis or plan still requires a configured
  provider.

## 10. Tests

```powershell
python -m pytest tests/unit/test_llm_provider.py tests/unit/test_llm.py tests/unit/test_no_model_deterministic_path.py tests/unit/test_opencode_env.py tests/unit/test_cost_limits.py -q
python -m ruff check src/autofix_os/llm tests/unit/test_llm_provider.py
python -m mypy
```

Covered without sockets or real keys:

- zero transport calls when consent/policy blocks the request;
- the default provider is "none" (no model), "mock" is an explicit opt-in, and
  a configured real provider is never substituted by the test double;
- the opencode CLI child gets the allowlisted environment and a neutral
  working directory, never the operator's exported credentials;
- factory mapping, consent refusal, no silent mock fallback, unsupported
  Anthropic, endpoint defaults;
- 401/403 -> `AuthenticationError`; 429/5xx/4xx -> `ProviderFailureError`;
  timeout -> `ProviderTimeoutError`; connect error -> `ProviderFailureError`;
- non-JSON, wrong envelope, missing choices, fenced JSON, byte cap;
- schema-invalid output -> `OutputValidationError`;
- valid `DiagnosisReport` and `RepairPlan` parsing with metadata;
- prompt redaction for GitHub tokens, `sk-` keys, passwords, Bearer headers and
  the configured key; context path exclusion/redaction;
- metadata contains no prompt/API key; bounded retry and default zero retries;
- token budget enforcement;
- the cost caps: a call refused before it is sent, a call refused after the
  vendor's own usage is known, the cumulative run budget, and the fact that a
  refused call is not billed onward (`tests/unit/test_cost_limits.py`).

The live provider test is **opt in** and never runs by default:

```powershell
$env:AUTOFIX_LIVE_LLM_TESTS = "1"   # plus AUTOFIX_LLM_API_KEY / OPENAI_API_KEY
python -m pytest tests/unit/test_cost_limits.py -q
```

It sends one 512-token completion to the configured endpoint and asserts that
the vendor's own usage was reported and priced. The budget is deliberately
generous: a reasoning model (a "flash" model that thinks) spends its first
tokens on `reasoning_content`, and a small cap truncates the answer into an
EMPTY completion, which the provider reports as a malformed response.

A local OpenAI-compatible router, with a free reasoning model:

```powershell
$env:AUTOFIX_LLM_ENDPOINT = "http://localhost:20128/v1"
$env:AUTOFIX_LLM_MODEL = "openrouter/qwen/qwen3.8-27b:free"
$env:AUTOFIX_LLM_API_KEY = "<router key>"
python -m pytest tests/unit/test_cost_limits.py -q
```

In GitHub Actions, Live lanes tries that loopback router first. If it fails,
the job has a narrowly scoped direct OpenRouter fallback: it runs only when
the configured endpoint is loopback, the model is explicitly prefixed
`openrouter/`, and the secret has the documented OpenRouter key prefix
`sk-or-v1-`. The workflow validates the normalized model against OpenRouter's
`/models` endpoint before sending the synthetic live-test prompt. It does
not log the key or route arbitrary/custom endpoint credentials to OpenRouter.
This fallback avoids making the live check depend on a missing local service
when the existing secret is already an OpenRouter key; it does **not** install
or repair the persistent Windows router. Other credential types fail closed
and still require the intended local router to be restored.

For a model id ending in `:free`, the live test requires real nonzero token
usage while correctly expecting zero estimated cost. Paid/priced models must
continue to report positive estimated cost.

The same request/response contract is exercised over a real socket -- a
loopback server, no vendor account, no key but a fake one:

```powershell
python -m pytest tests/integration/test_llm_provider_live_loopback.py -q
```
