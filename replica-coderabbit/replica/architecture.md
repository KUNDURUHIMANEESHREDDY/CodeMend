# Architecture: CodeRabbit replica (Web + CLI)

Based on `replica/recon.md` and `replica/features.csv`.

## Stack

| layer | choice | why |
| --- | --- | --- |
| web app | Next.js (App Router) + TypeScript | Managed, SEO-friendly, rapid UI build; matches dashboard/PR Overview needs |
| styling | Tailwind CSS + design tokens from replica-design | Fast dark-themed UI, consistent components |
| API backend | Next.js Server Actions + Route handlers | Single codebase, no separate API service needed at MVP |
| database | Postgres on Neon (serverless) | Managed, cheap at zero users, good RLS support |
| ORM | Drizzle | Type-safe, close to SQL, good Postgres support |
| auth | Supabase Auth (email + GitHub OAuth) | GitHub login is core for PR reviews; Supabase handles OAuth |
| payments | Stripe Checkout + Billing | Standard, well-documented, subscription gating |
| email | Resend | Transactional emails (review notifications, digests) |
| jobs | Vercel Cron + Inngest | Background review jobs, webhook handling, reminders |
| files | Supabase Storage | Screenshots/evidence storage for Verify |
| hosting | Vercel | Next.js-native, easy preview deploys |
| git platform | GitHub App (OAuth + webhooks) | Primary PR source; public API, user's own keys |

One database. No microservices. The clone needs CodeRabbit's features, not CodeRabbit's architecture.

## Schema (`replica/schema.sql`)

```sql
-- extensions
create extension if not exists pgcrypto;

-- users (linked to Supabase auth.users via id)
create table users (
  id uuid primary key default gen_random_uuid(),
  email text not null unique,
  name text,
  avatar_url text,
  github_id text unique,
  role text not null default 'member' check (role in ('member','admin','owner')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- organizations
create table organizations (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  slug text not null unique,
  plan text not null default 'free' check (plan in ('free','lite','pro','proplus','enterprise')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- organization membership
create table organization_members (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null references organizations(id) on delete cascade,
  user_id uuid not null references users(id) on delete cascade,
  role text not null default 'member' check (role in ('member','admin','owner')),
  created_at timestamptz not null default now(),
  unique (org_id, user_id)
);

-- repositories (connected git repos)
create table repositories (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null references organizations(id) on delete cascade,
  installation_id text not null, -- GitHub App installation id
  repo_owner text not null,
  repo_name text not null,
  platform text not null default 'github' check (platform in ('github','gitlab','azure','bitbucket')),
  auto_review boolean not null default true,
  review_profile text not null default 'chill' check (review_profile in ('quiet','chill','assertive')),
  config_source text not null default 'web' check (config_source in ('web','yaml')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (repo_owner, repo_name, platform)
);

-- pull requests
create table pull_requests (
  id uuid primary key default gen_random_uuid(),
  repo_id uuid not null references repositories(id) on delete cascade,
  platform_pr_number integer not null,
  title text not null,
  description text,
  author_login text not null,
  author_avatar_url text,
  base_branch text not null,
  head_branch text not null,
  head_sha text not null,
  status text not null default 'open' check (status in ('open','closed','merged','draft')),
  mergeable boolean,
  ci_status text check (ci_status in ('pending','passing','failing','error','unknown')),
  review_verdict text check (review_verdict in ('approved','changes_requested','commented','pending')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  merged_at timestamptz,
  unique (repo_id, platform_pr_number)
);

create index on pull_requests (repo_id, status);
create index on pull_requests (head_sha);

-- reviews (CodeRabbit AI review per PR)
create table reviews (
  id uuid primary key default gen_random_uuid(),
  pr_id uuid not null references pull_requests(id) on delete cascade,
  reviewer_type text not null default 'ai' check (reviewer_type in ('ai','human')),
  summary text,
  walkthrough_html text,
  sequence_diagram text, -- mermaid or similar
  verdict text check (verdict in ('approved','changes_requested','commented','pending')),
  created_at timestamptz not null default now()
);

create index on reviews (pr_id);
create index on reviews (created_at);

-- findings (individual issues in a review)
create table findings (
  id uuid primary key default gen_random_uuid(),
  review_id uuid not null references reviews(id) on delete cascade,
  file_path text not null,
  line_start integer not null,
  line_end integer not null,
  severity text not null check (severity in ('low','medium','high','blocker')),
  category text not null,
  message text not null,
  suggestion_code text,
  status text not null default 'open' check (status in ('open','resolved','dismissed')),
  ai_fix_applied boolean not null default false,
  created_at timestamptz not null default now()
);

create index on findings (review_id, status);
create index on findings (file_path, line_start);

-- triage items (prioritized PR queue)
create table triage_items (
  id uuid primary key default gen_random_uuid(),
  pr_id uuid not null references pull_requests(id) on delete cascade,
  priority_score double precision not null default 0,
  value_score double precision not null default 0,
  risk_score double precision not null default 0,
  effort_score double precision not null default 0,
  overlap_flag boolean not null default false,
  staleness_flag boolean not null default false,
  suggested_reviewer_id uuid references users(id),
  column text not null default 'backlog' check (column in ('backlog','in_review','approved','merged','safe_to_close')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index on triage_items (priority_score desc);
create index on triage_items (column);

-- verify runs (test runs generated from PR diffs)
create table verify_runs (
  id uuid primary key default gen_random_uuid(),
  pr_id uuid not null references pull_requests(id) on delete cascade,
  scenario_count integer not null default 0,
  passed_count integer not null default 0,
  failed_count integer not null default 0,
  status text not null check (status in ('pending','running','passed','failed','error')),
  evidence_url text,
  execution_errors jsonb not null default '[]',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index on verify_runs (pr_id, status);

-- learnings (org-level code guidelines learned from reviews)
create table learnings (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null references organizations(id) on delete cascade,
  repo_id uuid references repositories(id) on delete set null,
  title text not null,
  content text not null,
  source text not null check (source in ('cli','ide','web','review')),
  applied_count integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index on learnings (org_id);
create index on learnings (repo_id);

-- configurations (.coderabbit.yaml-equivalent settings)
create table configurations (
  id uuid primary key default gen_random_uuid(),
  org_id uuid references organizations(id) on delete cascade,
  repo_id uuid references repositories(id) on delete cascade,
  yaml_content text not null,
  profile text not null default 'chill' check (profile in ('quiet','chill','assertive')),
  auto_review_rules jsonb not null default '{}',
  path_instructions jsonb not null default '[]',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (org_id is not null or repo_id is not null)
);

-- verify evidence artifacts (screenshots, videos, logs)
create table verify_evidence (
  id uuid primary key default gen_random_uuid(),
  verify_run_id uuid not null references verify_runs(id) on delete cascade,
  kind text not null check (kind in ('screenshot','video','log','assertion')),
  url text not null,
  step_name text,
  created_at timestamptz not null default now()
);

create index on verify_evidence (verify_run_id);

-- row level security
alter table users enable row level security;
alter table organizations enable row level security;
alter table organization_members enable row level security;
alter table repositories enable row level security;
alter table pull_requests enable row level security;
alter table reviews enable row level security;
alter table findings enable row level security;
alter table triage_items enable row level security;
alter table verify_runs enable row level security;
alter table verify_evidence enable row level security;
alter table learnings enable row level security;
alter table configurations enable row level security;

-- RLS policies (simplified: org members can read/write their org's data)
create policy org_members_read on organizations for select using (
  exists (select 1 from organization_members where org_id = organizations.id and user_id = auth.uid())
);
create policy org_members_write on organizations for all using (
  exists (select 1 from organization_members where org_id = organizations.id and user_id = auth.uid() and role in ('admin','owner'))
);

create policy repo_read on repositories for select using (
  exists (select 1 from organization_members om join repositories r on r.org_id = om.org_id where r.id = repositories.id and om.user_id = auth.uid())
);
create policy repo_write on repositories for all using (
  exists (select 1 from organization_members om join repositories r on r.org_id = om.org_id where r.id = repositories.id and om.user_id = auth.uid() and om.role in ('admin','owner'))
);

-- similar cascading policies for pull_requests, reviews, findings, triage_items, verify_runs, learnings, configurations
-- (each: select if user is member of the org; insert/update/delete if admin/owner)

create policy pr_read on pull_requests for select using (
  exists (select 1 from repositories r join organization_members om on om.org_id = r.org_id where r.id = pull_requests.repo_id and om.user_id = auth.uid())
);

create policy finding_read on findings for select using (
  exists (select 1 from reviews rv
    join pull_requests pr on pr.id = rv.pr_id
    join repositories r on r.id = pr.repo_id
    join organization_members om on om.org_id = r.org_id
    where rv.id = findings.review_id and om.user_id = auth.uid())
);
```

## API

| method | path | what it does | who | input | output | flow |
| --- | --- | --- | --- | --- | --- | --- |
| POST | /api/webhooks/github | Receive GitHub webhooks (PR opened, closed, merged, check run) | GitHub | webhook payload | 200 | F01 trigger |
| POST | /api/reviews | Trigger AI review of a PR | system (webhook) | pr_id | review_id | F01 |
| GET | /api/repos | List connected repos | org member | — | repos[] | F03 |
| GET | /api/repos/:id/settings | Get repo config | org member | repo_id | config | F03 |
| PUT | /api/repos/:id/settings | Update repo config | admin/owner | yaml_content | updated config | F03 |
| GET | /api/prs/:id | Get PR + review + findings | org member | pr_id | PR, review, findings[] | F01 |
| GET | /api/triage | List triage items | org member | filters | triage_items[] | F02 |
| PATCH | /api/triage/:id | Update triage column/reviewer | admin/owner | id, column, reviewer_id | updated item | F02 |
| POST | /api/verify/runs | Trigger verify run for a PR | org member | pr_id | run_id | F04 |
| GET | /api/verify/runs/:id | Get verify run + evidence | org member | run_id | run, evidence[] | F04 |
| GET | /api/dashboard/metrics | Dashboard aggregates | org member | org_id, filters | metrics | F01/F03 |
| POST | /api/findings/:id/dismiss | Dismiss a finding | org member | finding_id | updated finding | F01 |
| POST | /api/findings/:id/resolve | Resolve a finding | org member | finding_id | updated finding | F01 |

Webhooks in: GitHub (PR events, check runs), Stripe (checkout, subscription).
Background jobs: review generation (on PR open), verify run execution (on demand), triage re-scoring (hourly), reminder emails (daily).

## Parts that bite

- Time zones and DST: PR timestamps, reminder scheduling — store timestamptz, always UTC.
- Idempotency: GitHub webhooks can arrive twice — dedupe by delivery ID.
- Race conditions: two reviews of same PR head SHA — lock per head_sha.
- Rate limits: GitHub API rate limits — cache repo data, respect headers.
- Realtime: PR comment sync — use polling or Supabase Realtime at MVP.
- Multi-tenancy: org isolation via RLS — critical.
- GDPR deletion: user data deletion on request.

## Build order

1. **Vertical slice (core loop, ugly):** sign up, connect GitHub repo, auto-review a PR, see findings, dismiss one, approve. Screens S02, S04, S05. Tables: users, organizations, repositories, pull_requests, reviews, findings. Routes: webhooks/github, reviews, prs/:id, findings/:id/dismiss|resolve.
2. **Must-haves:** triage board (S06), review settings (S07), CLI tool, VS Code extension, dashboard (S03).
3. **Should-haves:** Verify runs (S09), Security (S10), IDE/CLI metrics.
4. **Could-haves:** Knowledge base (S11), post-merge actions, change stack, agent loops.

Next step: `/replica-design`