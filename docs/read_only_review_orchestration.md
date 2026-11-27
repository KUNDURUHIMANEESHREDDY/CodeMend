# Safe cross-repository review orchestration (experimental)

An off-by-default, five-stage evidence coordinator for the CodeRabbit-style
AutoFix OS reviewer. It does not autonomously run contributed code or publish
model suggestions to GitHub. Review CLI and GitHub publishing rules are unchanged.

## Deterministic stages

1. **Snapshot pinning:** Three clean Git worktrees verified at exact commit SHAs.
   Incorrect SHAs or dirty trees fail before external scanning or probe execution.
2. **Declared dependency versions:** Parse PEP 621 core dependencies using the
   optional PEP 440/508 packaging parser. Classify as declared range allows,
   excludes or unresolved. A permissive range is NOT proof of compatibility.
   Conditional markers, optional extras, dynamic version metadata, direct URLs
   and unsupported manifests are not silently treated as compatible.
3. **Downstream caller evidence:** Use the optional KALDRAX read-only scanner
   to identify call-site candidates in an independently pinned consumer repo.
   Method-name coincidences and annotated receiver hints cannot prove types.
4. **Behavioral verification:** Optional, manually approved, digest-matched
   Python probe in an isolated no-network read-only Docker container.
   Never executes by default. A before-pass and expected after-failure confirms
   only the narrow provider behavior checked by that probe.
5. **Evidence ledger:** Each stage reports supported, unsupported or unresolved
   facts; the output lists specific next actions. Publication is disabled
   regardless of outcomes. No automatic model comments, commits or merges.

## Historical Click/Typer example

Click PR #2796 at head SHA 6748e72ea5ee533c57c8bde9e4caf115a706e3f2
reports version 8.2.0.dev in its pinned pyproject.toml. Typer consumer
base SHA 38d1873c80571fb07b5597a7a443086085bdbc27 declares
click >= 8.0.0 in its core dependencies. This **allows the snapshot**
under the declared version range, but has a prerelease/development-version
caveat and does not establish runtime compatibility.

The KALDRAX scanner separately found three Typer call candidates, including
an annotated use at typer/rich_utils.py:373. The approved Click probe
independently reproduced the API change with baseline exit 0 and head exit 20.
The Typer application itself was not run or verified to fail.

## Reproduction and limitations

Install the optional review extra for a PEP 440/508 parser, and install
KALDRAX from a trusted source if downstream scanning is needed.
The existing benchmark command now calls the staged orchestrator:

    python scripts/benchmark_cross_repo_behavior.py --help

Supply three local Git roots and exact SHA arguments, provider package and
changed exported member(s). This runs **read-only**, without Docker.
To run a trusted probe, also supply its path, SHA256 and an already-cached
image, and explicitly pass --execute. See isolated_behavior_replay.md for
the sandbox restrictions and remaining hardening work.

The resulting JSON includes the snapshot IDs, version_compatibility,
external_call_evidence, independently_observed_behavior, evidence_ledger,
next_actions, and outcome. An observed provider regression has outcome
provider_regression_observed_downstream_unverified, never downstream-pass or
proven consumer failure.

Limitations: PEP 621 core dependencies only; no universal lockfile solver,
no Poetry/requirements.txt support, no platform-marker inference, no
automatic dependencies downloaded, no general-purpose hostile code execution,
and no verified CodeRabbit-equivalent detection accuracy. Hosted AutoFix OS
CI/security remains blocked by GitHub Actions runner allocation (issue #17).
Do not bypass that merge gate.
