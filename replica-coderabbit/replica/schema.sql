-- CodeRabbit replica schema
-- Based on replica/architecture.md
-- Run this against your Postgres database (Neon/Supabase)

create extension if not exists pgcrypto;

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

create table organizations (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  slug text not null unique,
  plan text not null default 'free' check (plan in ('free','lite','pro','proplus','enterprise')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table organization_members (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null references organizations(id) on delete cascade,
  user_id uuid not null references users(id) on delete cascade,
  role text not null default 'member' check (role in ('member','admin','owner')),
  created_at timestamptz not null default now(),
  unique (org_id, user_id)
);

create table repositories (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null references organizations(id) on delete cascade,
  installation_id text not null,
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

create table reviews (
  id uuid primary key default gen_random_uuid(),
  pr_id uuid not null references pull_requests(id) on delete cascade,
  reviewer_type text not null default 'ai' check (reviewer_type in ('ai','human')),
  summary text,
  walkthrough_html text,
  sequence_diagram text,
  verdict text check (verdict in ('approved','changes_requested','commented','pending')),
  created_at timestamptz not null default now()
);

create index on reviews (pr_id);
create index on reviews (created_at);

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

create table verify_evidence (
  id uuid primary key default gen_random_uuid(),
  verify_run_id uuid not null references verify_runs(id) on delete cascade,
  kind text not null check (kind in ('screenshot','video','log','assertion')),
  url text not null,
  step_name text,
  created_at timestamptz not null default now()
);

create index on verify_evidence (verify_run_id);

-- RLS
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

create policy org_members_read on organizations for select using (
  exists (select 1 from organization_members where org_id = organizations.id and user_id = auth.uid())
);
create policy org_members_write on organizations for all using (
  exists (select 1 from organization_members where org_id = organizations.id and user_id = auth.uid() and role in ('admin','owner'))
);

create policy repo_read on repositories for select using (
  exists (select 1 from organization_members om where om.org_id = repositories.org_id and om.user_id = auth.uid())
);
create policy repo_write on repositories for all using (
  exists (select 1 from organization_members om where om.org_id = repositories.org_id and om.user_id = auth.uid() and om.role in ('admin','owner'))
);

create policy pr_read on pull_requests for select using (
  exists (select 1 from repositories r join organization_members om on om.org_id = r.org_id where r.id = pull_requests.repo_id and om.user_id = auth.uid())
);

create policy review_read on reviews for select using (
  exists (select 1 from pull_requests pr join repositories r on r.id = pr.repo_id join organization_members om on om.org_id = r.org_id where pr.id = reviews.pr_id and om.user_id = auth.uid())
);

create policy finding_read on findings for select using (
  exists (select 1 from reviews rv join pull_requests pr on pr.id = rv.pr_id join repositories r on r.id = pr.repo_id join organization_members om on om.org_id = r.org_id where rv.id = findings.review_id and om.user_id = auth.uid())
);

create policy triage_read on triage_items for select using (
  exists (select 1 from pull_requests pr join repositories r on r.id = pr.repo_id join organization_members om on om.org_id = r.org_id where pr.id = triage_items.pr_id and om.user_id = auth.uid())
);

create policy verify_read on verify_runs for select using (
  exists (select 1 from pull_requests pr join repositories r on r.id = pr.repo_id join organization_members om on om.org_id = r.org_id where pr.id = verify_runs.pr_id and om.user_id = auth.uid())
);

create policy evidence_read on verify_evidence for select using (
  exists (select 1 from verify_runs vr join pull_requests pr on pr.id = vr.pr_id join repositories r on r.id = pr.repo_id join organization_members om on om.org_id = r.org_id where vr.id = verify_evidence.verify_run_id and om.user_id = auth.uid())
);

create policy learning_read on learnings for select using (
  exists (select 1 from organization_members om where om.org_id = learnings.org_id and om.user_id = auth.uid())
);

create policy config_read on configurations for select using (
  exists (select 1 from organization_members om where om.org_id = coalesce(configurations.org_id, (select org_id from repositories where id = configurations.repo_id)) and om.user_id = auth.uid())
);