# Policy reference

Effective policy for a run is the merge of, in increasing precedence:

1. the built-in defaults;
2. the user configuration file (`repofix.toml` / `config.toml` in the config
   directory);
3. a repository policy file (`.autofix.toml` or `autofix-policy.toml` in the
   repository root);
4. environment variables;
5. command-line overrides.

A repository policy may only **narrow** the operator's posture. Everything
outside `policy.allowed_repair_categories`, `policy.require_regression_test`
and `policy.forbid_protected_path_edits` is dropped from a repository file,
and list values are intersected with the operator's own list. The two boolean
keys are tighten-only: a repository may set them to `true`, never to `false`. A
repository cannot turn off sandboxing, secret redaction, approval gates or
audit logging.

## Hard controls

These cannot be relaxed by any configuration file, environment variable or
command-line flag:

| Control | Where it is enforced |
|---|---|
| Protected paths are never edited by a repair | `verification/engine.py` -- unconditional, not configurable |
| A patch is only accepted with persisted verification evidence | `application/apply_service.py` |
| A patch cannot approve itself | the verification engine writes the only `verified` status |
| Secrets are redacted before persistence and before any provider request | `security/redaction.py`, one shared pattern list |
| Repository content cannot authorise a push, pull request or privileged command | the provider is not given tools; the orchestrator decides |
| The source worktree is never reset, cleaned or force-checked out | `repository/git_adapter.py` |

## Modes

| Mode | Reads | Generates patches | Accepts unattended |
|---|---|---|---|
| `audit` | yes | no | no |
| `assist` | yes | yes | no |
| `safe-auto` | yes | yes | R0/R1 only |
| `security` | yes (security scanners) | no | no |

## Risk tiers

| Tier | Examples | Default behaviour |
|---|---|---|
| `R0` mechanical | formatter/linter correction with no semantic change | may be applied in the candidate worktree; still verified |
| `R1` localized | null guard, boundary fix, bounded defect | candidate patch; auto-accept only when policy allows and the checks pass |
| `R2` behaviour-sensitive | public API behaviour, data transformation, compatibility | human approval before acceptance |
| `R3` security-sensitive | authentication, authorization, crypto, secrets, CI | human review required; no unattended acceptance |
| `R4` destructive/production | data-losing migration, deploy, remote deletion | never executed automatically |

A change is placed in the **highest** tier any of its signals supports: its
category, its severity, and the paths it touches. A lint fix inside
`.github/workflows/` is `R3`, not `R0`.

## Approval

```toml
[approval]
accept_repairs = "required"           # required | allow | deny
push_branch = "required"
create_pull_request = "required"
security_sensitive_changes = "required"
package_install = "required"
```

`required` means the action needs an explicit, human-initiated command
(`--yes`). `allow` removes the gate. `deny` blocks the action outright
(exit code `8`, approval required; no protected action was taken).

## Sandbox

```toml
[sandbox]
runtime = "docker"                    # docker | process
network = "enabled"                   # the prefetch resolution container's egress
derived_image = "..."                 # an image carrying the repository's dependencies
prefetch_on_host = false              # resolve on the host instead of in a container
prefetch_index_url = ""               # the index the resolution container may reach
allow_host_home_mount = false
allow_credential_mounts = false
cpu_limit = 2
memory_limit_mb = 4096
process_limit = 128
command_timeout_seconds = 300
```

`runtime = "process"` executes repository code on the host and is therefore
**not** an isolation boundary. It exists for trusted local repositories and
must be chosen explicitly.

## Provider

```toml
[provider]
name = "opencode"                     # mock | openai | ollama | custom | opencode
enabled = false
send_repository_context = false
max_context_chars = 30000
request_timeout_seconds = 120
```

`enabled = false` forces the deterministic provider: no provider is
constructed and no repository content leaves the machine. The equivalent
`[llm]` section is also accepted; a configured `[provider]` section is
translated into it.

## Policy

```toml
[policy]
mode = "audit"
allowed_repair_categories = ["code_quality", "lint", "formatting", "type_error"]
risk_tier_allowlist = ["A"]
require_regression_test = true
forbid_protected_path_edits = true
failure_severity_threshold = "high"
blocked_paths = [".git/**", ".ssh/**", "**/.env", "**/*.pem", "**/*.key"]
protected_paths = ["repofix.toml", ".github/workflows/**", "infra/production/**"]
allow_binary_changes = false
allowed_binary_extensions = []
allow_dependency_changes = false
allow_test_deletions = false
allow_security_policy_changes = false
```

`protected_paths` is enforced **in addition to** the built-in core set (tests,
CI workflows, `SECURITY.md`, `.autofix.toml`, `ruff.toml`, `mypy.ini`,
`.pre-commit-config.yaml`), which configuration cannot remove. Entries are
repository-relative POSIX globs: backslashes are normalized, empty/`.`
segments dropped, and an absolute path, a drive letter, a `..` segment or a
control character is rejected when the configuration loads (exit code `2`)
rather than being silently ignored. An entry of `"docs/**"` protects that
subtree wherever the protected check runs (diff policy and patch tools).

`allow_binary_changes = true` does not mean "any binary": a binary change
(detected from the patch content or a known binary extension) is still rejected
unless its extension is listed in `allowed_binary_extensions`, for example
`[".png"]`. The default empty list admits none.

Unknown keys are rejected, not ignored: a configuration with a typo fails
with exit code `2` instead of silently running with a weaker policy than the
operator believes.

## Retention

```toml
[storage]
artifact_retention_days = 30
audit_retention_days = 90
```

`codemend purge` previews what would be removed under this policy and only
deletes when asked.
