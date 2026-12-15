# Recon map: CodeRabbit (Web)

Scope: Core PR review loop — automated AI code reviews on pull requests, PR overview/home page, triage board, verify testing, settings/configuration, CLI + IDE reviews.
For: Engineering teams wanting an AI code-review and change-management product they can self-host or run on their own repos.
Date: 2026-12-05

## Sources

| # | source | URL | notes |
| --- | --- | --- | --- |
| 1 | CodeRabbit home page / product marketing | https://www.coderabbit.ai | Review, Triage, Explain, Secure, Verify feature areas |
| 2 | CodeRabbit docs — settings in web app | https://docs.coderabbit.ai/configuration/web-app | Review > Review settings, org defaults, repo settings, YAML editor |
| 3 | CodeRabbit docs — CLI and IDE overview | https://docs.coderabbit.ai/cli-ide-overview | CLI tool, VS Code extension, JetBrains plugin |
| 4 | CodeRabbit changelog | https://docs.coderabbit.ai/changelog | Dashboard update, PR overview page, config V3 |
| 5 | CodeRabbit blog — Overview page for PRs | https://www.coderabbit.ai/blog/introducing-overview | PR Overview page contents |
| 6 | CodeRabbit Triage page | https://www.coderabbit.ai/triage | Kanban board, prioritize by value/risk |
| 7 | CodeRabbit CLI page | https://www.coderabbit.ai/cli | Terminal reviews, Verify test generation |
| 8 | DeepWiki — Review Configuration Options | https://deepwiki.com/coderabbitai/coderabbit-docs/2.1-review-configuration-options | .coderabbit.yaml options |

## Core loop

A developer opens a PR; CodeRabbit automatically reviews the diff, posts findings as PR comments with a walkthrough, sequence diagram, and summary; the author fixes with AI or dismisses findings; reviewers approve once findings are resolved; the PR merges when pre-merge checks pass.

## Screens

| ID | screen | route / how to reach | purpose | key components | states seen |
| --- | --- | --- | --- | --- | --- |
| S01 | Marketing home | / | Product pitch, logos, feature tiles | hero, feature grid, case studies | empty, filled |
| S02 | Login / sign up | /login, /signup | Auth gate | login form, social login | empty, error |
| S03 | Dashboard overview | /dashboard | Aggregate review metrics, team activity | metrics cards, charts, filters | empty, loading, filled, error |
| S04 | PR Overview page | app.coderabbit.ai/<org>/<repo>/PR/<n> | Single PR home — what is this change, can it merge | AI summary, PR description, walkthrough, sequence diagram, status verdict, findings list | empty, loading, filled, error |
| S05 | Review findings detail | within PR Overview | Individual finding + Fix with AI | finding card, diff, chat, dismiss/resolve buttons | empty, filled |
| S06 | Triage board | /triage | Kanban board of PRs prioritized by value/risk | Kanban columns, PR cards, priority pills, reviewer picker | empty, filled |
| S07 | Review settings | /review-settings | Org defaults + per-repo .coderabbit.yaml | YAML editor, preview panel, save/submit | empty, filled, error |
| S08 | CLI / IDE downloads | /cli-ide | CLI install, VS Code + JetBrains extension links | install cards, command reference | empty, filled |
| S09 | Verify runs | /verify | Test runs generated from PR diffs | runs list, run page, evidence drill-down (video/screenshots/logs) | empty, loading, filled, error |
| S10 | Security findings | /security | Continuous threat monitoring | findings list, severity filters | empty, filled |
| S11 | Knowledge base / learnings | /knowledge-base | Learnings, code guidelines, MCP servers | articles list, search | empty, filled |
| S12 | Settings index | /settings | Org, billing, connections, admin | sidebar nav, setting cards | empty, filled |

## Flows

```
F01 Review a PR
    S03 dashboard -> S04 PR Overview -> S05 finding -> Fix with AI -> S04 again
    happy path clicks: ~4
    edge: no findings (approved), CI failing, merge conflict, finding dismissed without fix

F02 Triage queue
    S06 triage board -> pick PR -> S04 PR Overview
    happy path clicks: 2
    edge: overlap/staleness flags, wrong reviewer assigned

F03 Configure reviews
    S12 settings -> S07 review settings -> edit YAML -> save/submit
    happy path clicks: 3
    edge: repo config overrides org defaults, preview mismatch

F04 Verify a PR
    S04 PR Overview -> S09 Verify runs -> run page -> evidence drill-down
    happy path clicks: 3
    edge: run failed, 2 of 2 scenarios failed, no test generated
```

## Components

| component | variants | states | used on |
| --- | --- | --- | --- |
| Button | primary, secondary, ghost, danger | default, hover, focus, disabled, loading | all |
| Status pill | pass, fail, pending, warning | static, animated | S04, S06, S09 |
| Finding card | code issue, style, security | open, resolved, dismissed | S04, S05 |
| Metric card | number + label + trend | loading, error | S03 |
| Kanban column | backlog, in review, approved, merged | empty, cards | S06 |
| YAML editor | light, preview | valid, invalid | S07 |
| Walkthrough | collapsed, expanded | loading, rendered | S04 |
| Sequence diagram | flow view | rendered, error | S04 |
| Evidence viewer | video, screenshots, logs, assertions | loading, played | S09 |

## Inferred data model

```
User  id, email, name, org_id, role, settings
      evidence: S02 login, S07 settings, S12 settings
      confidence: high

Organization  id, name, plan, billing, repos, members
      evidence: S07 org defaults, S12 settings
      confidence: high

Repository  id, org_id, name, platform (github/gitlab/azure/bitbucket), config_source (web/yaml), auto_review enabled
      evidence: S07 repo settings, S03 dashboard
      confidence: high

PullRequest  id, repo_id, platform_pr_number, title, description, author, base_branch, head_branch, status, mergeable, ci_status, review_verdict, created_at, updated_at, merged_at
      evidence: S04 PR Overview, S06 triage
      confidence: high

Review  id, pr_id, reviewer (CodeRabbit bot or human), verdict (approve/request_changes/comment), summary, walkthrough_html, sequence_diagram, created_at
      evidence: S04, S05
      confidence: high

Finding  id, review_id, file_path, line_start, line_end, severity, category, message, suggestion_code, status (open/resolved/dismissed), ai_fix_applied
      evidence: S04, S05
      confidence: high

TriageItem  id, pr_id, priority_score, value, risk, effort, overlap_flag, staleness_flag, suggested_reviewer, column
      evidence: S06
      confidence: medium

VerifyRun  id, pr_id, scenario_count, status (passed/failed), execution_errors, evidence_url, created_at
      evidence: S09
      confidence: medium

Learning  id, org_id, repo_id, title, content, source (cli/ide/web), applied_count
      evidence: S11
      confidence: medium

Configuration  id, repo_id or org_id, yaml_content, profile (quiet/chill/assertive), auto_review rules, path_instructions
      evidence: S07
      confidence: high
```

Relationships: User 1-n Organization, Organization 1-n Repository, Repository 1-n PullRequest, PullRequest 1-n Review, Review 1-n Finding, PullRequest 1-n VerifyRun, PullRequest 1-n TriageItem, Organization 1-n Learning

## Feature matrix

See `features.csv`. Must: ~14, should: ~8, could: ~6, skip: ~2.

## Out of scope (cannot or should not be cloned)

- CodeRabbit's trained models and fine-tuned review AI (their IP)
- The CodeRabbit bot's GitHub App integration network and OAuth flow with GitHub (their platform deal)
- Customer data and repos belonging to CodeRabbit's existing users
- Paid customer support and SLAs
- Proprietary training data / learning corpus

## Size

Screens: 12, flows: 4, entities: 11. Hard parts: AI review quality + fix-with-AI, realtime PR comment sync, Verify test generation/execution, triage scoring algorithm. Size: M (a few weeks for MVP core loop).

Next step: `/replica-architect`