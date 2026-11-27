# Cross-repository behavior evidence — isolated replay

This is a manual, opt-in evaluation workflow for the CodeRabbit-style AutoFix OS reviewer. It is not enabled in the automatic GitHub PR-review workflow.

Related changes: AutoFix OS draft PR #63 (review foundation), plus [KALDRAX draft PR #1](https://github.com/KUNDURUHIMANEESHREDDY/kaldrax/pull/1) (AST-only downstream usage discovery).

## Historical Click #2796 replay

Public evidence:
- [Click PR #2796](https://github.com/pallets/click/pull/2796) changes the make_metavar API.
- [Typer discussion #1215](https://github.com/fastapi/typer/discussions/1215) documents the downstream incompatibility.

All three source checkouts were clean and pinned to the following exact commits:

| Snapshot | SHA |
|---|---|
| Click before change | 8a47580a00f3404e7071b9ecfec3692a1e18309f |
| Click changed PR head | 6748e72ea5ee533c57c8bde9e4caf115a706e3f2 |
| Typer consumer historical baseline | 38d1873c80571fb07b5597a7a443086085bdbc27 |

The independently reviewed trusted probe at tests/fixtures/click_make_metavar_probe.py calls Click Option.make_metavar() with no context argument. Successful string output returns exit 0, the specific ctx argument TypeError returns exit 20, all unexpected errors return exit 30.

Trusted probe SHA256: 0c849fce65d25ff5455d5e3f101b9d43204fc6340b49cd3af517a7276dd1e8d9

Local cached Docker image SHA256: e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90

### Observed results

| Check | Outcome |
|---|---|
| Click before PR | Exit 0; trusted probe passes |
| Click after PR | Exit 20; designated regression observed |
| GitHub comments posted | 0 |
| Files modified in public checkouts | 0 |

The observed run took 14.09 seconds within the replay tool and is preserved as benchmarks/click_2796_isolated_behavior_result.json.

The optional KALDRAX scanner found three possible historical Typer call sites, including typer/rich_utils.py:373 where a Click-annotated parameter collection is used. The combined run succeeded with the same independent Click behavioral evidence, recorded in benchmarks/click_2796_cross_repo_behavior_result.json.

These are *separate* evidence streams: the probe reproduces Click's narrow API regression, while KALDRAX locates downstream candidate code. Typer itself was not executed or demonstrated to fail. Neither result measures broad model accuracy.

## Safety boundaries

The replay feature refuses execution by default. To run, the user must explicitly opt in, provide two clean exact-SHA Git checkouts, approve the SHA256 of a small trusted probe and choose a locally cached Docker image.

Docker is invoked with --pull never, --network none, --read-only, read-only mounts, --cap-drop ALL, no-new-privileges, a non-root UID and CPU/memory/PID limits. No source dependencies are installed on the host; the same inspected image SHA is used for both snapshots. The process suppresses untrusted container stdout/stderr. No automatic comments, merges or check-status updates occur.

Docker is not a complete hardened isolation guarantee. The daemon's security settings, trusted image, filesystem permissions, container cleanup after client timeouts, and potential container runtime vulnerabilities require additional review before broad use on unknown code. Timeout is inconclusive; the runtime is not guaranteed to have killed any orphaned container. Do not enable arbitrary untrusted execution by default.

## Reproduction (Windows PowerShell)

From a trusted AutoFix OS development checkout with KALDRAX installed:

~~~powershell
$env:PYTHONPATH = "C:\path\to\kaldrax\src;src"
$historical = "$env:TEMP\autofix-historical-pr-bases"
$probe = "tests\fixtures\click_make_metavar_probe.py"
$probeSha = (Get-FileHash $probe -Algorithm SHA256).Hash.ToLowerInvariant()

# Preview only: omit --execute. This MUST decline execution.
python scripts/verify_isolated_behavior.py --baseline-root "$historical\click-base" --baseline-sha 8a47580a00f3404e7071b9ecfec3692a1e18309f --changed-root "$historical\click-head" --changed-sha 6748e72ea5ee533c57c8bde9e4caf115a706e3f2 --probe $probe --probe-sha256 $probeSha --image python:3.13-slim

# To opt into the restricted Docker replay, append --execute-isolated.
# For combined KALDRAX and Docker evaluation:
python scripts/benchmark_cross_repo_behavior.py --help
~~~

Do not treat an evidence-anchored candidate or one successful probe as a blanket claim that a repository or application is free of defects.
