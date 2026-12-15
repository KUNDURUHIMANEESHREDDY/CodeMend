-- Supabase database schema for CodeRabbit Clone
-- Matches Rust backend models.rs entities (store.ts-compatible schema)
-- Run this in the Supabase SQL Editor or via psql against your Supabase project.

-- ============================================================================
-- Custom enum types
-- ============================================================================

CREATE TYPE role AS ENUM ('member', 'admin', 'owner');

CREATE TYPE pr_status AS ENUM ('open', 'closed', 'merged', 'draft');

CREATE TYPE ci_status AS ENUM ('pending', 'passing', 'failing', 'error', 'unknown');

CREATE TYPE review_verdict AS ENUM ('approved', 'changes_requested', 'commented', 'pending');

CREATE TYPE finding_severity AS ENUM ('low', 'medium', 'high', 'blocker');

CREATE TYPE finding_status AS ENUM ('open', 'resolved', 'dismissed');

CREATE TYPE reviewer_type AS ENUM ('ai', 'human');

CREATE TYPE triage_column AS ENUM ('backlog', 'in_review', 'approved', 'merged', 'safe_to_close');

CREATE TYPE verify_status AS ENUM ('pending', 'running', 'passed', 'failed', 'error');

CREATE TYPE config_profile AS ENUM ('quiet', 'chill', 'assertive');

CREATE TYPE evidence_kind AS ENUM ('screenshot', 'video', 'log', 'assertion');

CREATE TYPE integration_platform AS ENUM ('slack', 'discord');

CREATE TYPE integration_status AS ENUM ('connected', 'disconnected', 'error');

CREATE TYPE mcp_transport AS ENUM ('stdio', 'sse', 'http');

CREATE TYPE mcp_server_status AS ENUM ('connected', 'disconnected', 'error');

CREATE TYPE agent_session_status AS ENUM ('running', 'paused', 'completed', 'stopped');

CREATE TYPE agent_step_type AS ENUM ('review', 'propose', 'apply', 're_verify');

CREATE TYPE agent_step_status AS ENUM ('pending', 'running', 'completed', 'failed');

CREATE TYPE agent_patch_status AS ENUM ('pending', 'applied', 'rejected');

CREATE TYPE stack_status AS ENUM ('open', 'closed', 'merged');

CREATE TYPE labeler_match_on AS ENUM ('title', 'body', 'author', 'path');

CREATE TYPE post_merge_action_type AS ENUM ('notify_slack', 'delete_branch', 'tag_release');

CREATE TYPE learning_source AS ENUM ('cli', 'ide', 'web', 'review');

CREATE TYPE review_source AS ENUM ('cli', 'ide', 'web');

-- ============================================================================
-- Tables
-- ============================================================================

CREATE TABLE users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email text NOT NULL UNIQUE,
    name text,
    avatar_url text,
    github_id text UNIQUE,
    role role NOT NULL DEFAULT 'member',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE organizations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    slug text NOT NULL UNIQUE,
    plan text NOT NULL DEFAULT 'free',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE organization_members (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role role NOT NULL DEFAULT 'member',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(org_id, user_id)
);

CREATE TABLE api_keys (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key_hash text NOT NULL,
    name text NOT NULL,
    last_used_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE repositories (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    installation_id text NOT NULL,
    repo_owner text NOT NULL,
    repo_name text NOT NULL,
    platform text NOT NULL DEFAULT 'web',
    auto_review boolean NOT NULL DEFAULT true,
    review_profile config_profile NOT NULL DEFAULT 'chill',
    config_source text NOT NULL DEFAULT 'web',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE pull_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    repo_id uuid NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    platform_pr_number integer NOT NULL,
    title text NOT NULL,
    description text,
    author_login text NOT NULL,
    author_avatar_url text,
    base_branch text NOT NULL,
    head_branch text NOT NULL,
    head_sha text NOT NULL,
    status pr_status NOT NULL DEFAULT 'open',
    mergeable boolean,
    ci_status ci_status,
    review_verdict review_verdict,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    merged_at timestamptz
);

CREATE TABLE reviews (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    pr_id uuid NOT NULL REFERENCES pull_requests(id) ON DELETE CASCADE,
    reviewer_type reviewer_type NOT NULL,
    source review_source NOT NULL,
    summary text,
    walkthrough_html text,
    sequence_diagram text,
    verdict review_verdict,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE findings (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    review_id uuid NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    file_path text NOT NULL,
    line_start integer NOT NULL,
    line_end integer NOT NULL,
    severity finding_severity NOT NULL,
    category text NOT NULL,
    message text NOT NULL,
    suggestion_code text,
    status finding_status NOT NULL DEFAULT 'open',
    ai_fix_applied boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE triage_items (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    pr_id uuid NOT NULL REFERENCES pull_requests(id) ON DELETE CASCADE,
    priority_score double precision NOT NULL DEFAULT 0.0,
    value_score double precision NOT NULL DEFAULT 0.0,
    risk_score double precision NOT NULL DEFAULT 0.0,
    effort_score double precision NOT NULL DEFAULT 0.0,
    overlap_flag boolean NOT NULL DEFAULT false,
    staleness_flag boolean NOT NULL DEFAULT false,
    skip_bot_comments boolean NOT NULL DEFAULT false,
    suggested_reviewer_id uuid REFERENCES users(id) ON DELETE SET NULL,
    column triage_column NOT NULL DEFAULT 'backlog',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE verify_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    pr_id uuid NOT NULL REFERENCES pull_requests(id) ON DELETE CASCADE,
    scenario_count integer NOT NULL DEFAULT 0,
    passed_count integer NOT NULL DEFAULT 0,
    failed_count integer NOT NULL DEFAULT 0,
    status verify_status NOT NULL DEFAULT 'pending',
    evidence_url text,
    execution_errors jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE verify_evidence (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    verify_run_id uuid NOT NULL REFERENCES verify_runs(id) ON DELETE CASCADE,
    kind evidence_kind NOT NULL,
    url text NOT NULL,
    step_name text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ci_pipeline_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    repo_id uuid NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    pr_id uuid REFERENCES pull_requests(id) ON DELETE SET NULL,
    pipeline_name text NOT NULL,
    branch text NOT NULL,
    commit_sha text NOT NULL,
    status ci_status NOT NULL DEFAULT 'pending',
    duration_seconds integer,
    failure_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE integrations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    repo_id uuid REFERENCES repositories(id) ON DELETE SET NULL,
    platform integration_platform NOT NULL,
    webhook_url text NOT NULL,
    channel text NOT NULL,
    status integration_status NOT NULL DEFAULT 'disconnected',
    notify_on_review boolean NOT NULL DEFAULT false,
    notify_on_finding boolean NOT NULL DEFAULT false,
    notify_on_ci_failure boolean NOT NULL DEFAULT false,
    last_test_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE mcp_servers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name text NOT NULL,
    description text,
    transport mcp_transport NOT NULL,
    command text,
    args text[],
    url text,
    env jsonb DEFAULT '{}'::jsonb,
    is_enabled boolean NOT NULL DEFAULT true,
    status mcp_server_status NOT NULL DEFAULT 'disconnected',
    last_connected_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE labelers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    repo_id uuid REFERENCES repositories(id) ON DELETE SET NULL,
    name text NOT NULL,
    color text NOT NULL DEFAULT '#3b82f6',
    auto_apply boolean NOT NULL DEFAULT false,
    enabled boolean NOT NULL DEFAULT true,
    rules jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE post_merge_actions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    repo_id uuid REFERENCES repositories(id) ON DELETE SET NULL,
    name text NOT NULL,
    r#type post_merge_action_type NOT NULL,
    enabled boolean NOT NULL DEFAULT true,
    config jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE agent_sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    pr_id uuid NOT NULL REFERENCES pull_requests(id) ON DELETE CASCADE,
    status agent_session_status NOT NULL DEFAULT 'running',
    current_step integer NOT NULL DEFAULT 0,
    total_steps integer NOT NULL DEFAULT 0,
    findings_resolved integer NOT NULL DEFAULT 0,
    findings_total integer NOT NULL DEFAULT 0,
    patches_applied integer NOT NULL DEFAULT 0,
    patches_rejected integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE agent_steps (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id uuid NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
    step_type agent_step_type NOT NULL,
    input_summary text,
    output_summary text,
    status agent_step_status NOT NULL DEFAULT 'pending',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE agent_patches (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id uuid NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
    step_id uuid NOT NULL REFERENCES agent_steps(id) ON DELETE CASCADE,
    file_path text NOT NULL,
    original_code text,
    proposed_code text,
    status agent_patch_status NOT NULL DEFAULT 'pending',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE configurations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid REFERENCES organizations(id) ON DELETE SET NULL,
    repo_id uuid REFERENCES repositories(id) ON DELETE SET NULL,
    yaml_content text NOT NULL,
    profile config_profile NOT NULL DEFAULT 'chill',
    auto_review_rules jsonb NOT NULL DEFAULT '[]'::jsonb,
    path_instructions jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE learnings (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    repo_id uuid REFERENCES repositories(id) ON DELETE SET NULL,
    title text NOT NULL,
    content text NOT NULL,
    source learning_source NOT NULL,
    applied_count integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE stacks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    repo_id uuid NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    title text NOT NULL,
    description text,
    base_branch text NOT NULL,
    status stack_status NOT NULL DEFAULT 'open',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE stack_prs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    stack_id uuid NOT NULL REFERENCES stacks(id) ON DELETE CASCADE,
    pr_id uuid NOT NULL REFERENCES pull_requests(id) ON DELETE CASCADE,
    position integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(stack_id, pr_id)
);

-- ============================================================================
-- Indexes
-- ============================================================================

CREATE INDEX idx_organization_members_org_id ON organization_members(org_id);
CREATE INDEX idx_organization_members_user_id ON organization_members(user_id);

CREATE INDEX idx_api_keys_user_id ON api_keys(user_id);
CREATE INDEX idx_api_keys_key_hash ON api_keys(key_hash);

CREATE INDEX idx_repositories_org_id ON repositories(org_id);

CREATE INDEX idx_pull_requests_repo_id ON pull_requests(repo_id);
CREATE INDEX idx_pull_requests_status ON pull_requests(status);
CREATE INDEX idx_pull_requests_repo_number ON pull_requests(repo_id, platform_pr_number);

CREATE INDEX idx_reviews_pr_id ON reviews(pr_id);

CREATE INDEX idx_findings_review_id ON findings(review_id);
CREATE INDEX idx_findings_status ON findings(status);
CREATE INDEX idx_findings_severity ON findings(severity);

CREATE INDEX idx_triage_items_pr_id ON triage_items(pr_id);
CREATE INDEX idx_triage_items_column ON triage_items(column);

CREATE INDEX idx_verify_runs_pr_id ON verify_runs(pr_id);
CREATE INDEX idx_verify_runs_status ON verify_runs(status);

CREATE INDEX idx_verify_evidence_verify_run_id ON verify_evidence(verify_run_id);

CREATE INDEX idx_ci_pipeline_runs_repo_id ON ci_pipeline_runs(repo_id);
CREATE INDEX idx_ci_pipeline_runs_pr_id ON ci_pipeline_runs(pr_id);

CREATE INDEX idx_integrations_org_id ON integrations(org_id);
CREATE INDEX idx_integrations_repo_id ON integrations(repo_id);

CREATE INDEX idx_mcp_servers_org_id ON mcp_servers(org_id);

CREATE INDEX idx_labelers_org_id ON labelers(org_id);
CREATE INDEX idx_labelers_repo_id ON labelers(repo_id);

CREATE INDEX idx_post_merge_actions_org_id ON post_merge_actions(org_id);
CREATE INDEX idx_post_merge_actions_repo_id ON post_merge_actions(repo_id);

CREATE INDEX idx_agent_sessions_pr_id ON agent_sessions(pr_id);

CREATE INDEX idx_agent_steps_session_id ON agent_steps(session_id);

CREATE INDEX idx_agent_patches_session_id ON agent_patches(session_id);

CREATE INDEX idx_configurations_org_id ON configurations(org_id);
CREATE INDEX idx_configurations_repo_id ON configurations(repo_id);

CREATE INDEX idx_learnings_org_id ON learnings(org_id);

CREATE INDEX idx_stacks_repo_id ON stacks(repo_id);

CREATE INDEX idx_stack_prs_stack_id ON stack_prs(stack_id);

-- ============================================================================
-- Row Level Security (RLS) — enable for multi-tenant safety
-- ============================================================================

ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE organizations ENABLE ROW LEVEL SECURITY;
ALTER TABLE organization_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE api_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE repositories ENABLE ROW LEVEL SECURITY;
ALTER TABLE pull_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE findings ENABLE ROW LEVEL SECURITY;
ALTER TABLE triage_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE verify_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE verify_evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE ci_pipeline_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE integrations ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_servers ENABLE ROW LEVEL SECURITY;
ALTER TABLE labelers ENABLE ROW LEVEL SECURITY;
ALTER TABLE post_merge_actions ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_steps ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_patches ENABLE ROW LEVEL SECURITY;
ALTER TABLE configurations ENABLE ROW LEVEL SECURITY;
ALTER TABLE learnings ENABLE ROW LEVEL SECURITY;
ALTER TABLE stacks ENABLE ROW LEVEL SECURITY;
ALTER TABLE stack_prs ENABLE ROW LEVEL SECURITY;

-- Default permissive policies (backend enforces auth; adjust for production)
CREATE POLICY "Allow all on users" ON users FOR ALL USING (true);
CREATE POLICY "Allow all on organizations" ON organizations FOR ALL USING (true);
CREATE POLICY "Allow all on organization_members" ON organization_members FOR ALL USING (true);
CREATE POLICY "Allow all on api_keys" ON api_keys FOR ALL USING (true);
CREATE POLICY "Allow all on repositories" ON repositories FOR ALL USING (true);
CREATE POLICY "Allow all on pull_requests" ON pull_requests FOR ALL USING (true);
CREATE POLICY "Allow all on reviews" ON reviews FOR ALL USING (true);
CREATE POLICY "Allow all on findings" ON findings FOR ALL USING (true);
CREATE POLICY "Allow all on triage_items" ON triage_items FOR ALL USING (true);
CREATE POLICY "Allow all on verify_runs" ON verify_runs FOR ALL USING (true);
CREATE POLICY "Allow all on verify_evidence" ON verify_evidence FOR ALL USING (true);
CREATE POLICY "Allow all on ci_pipeline_runs" ON ci_pipeline_runs FOR ALL USING (true);
CREATE POLICY "Allow all on integrations" ON integrations FOR ALL USING (true);
CREATE POLICY "Allow all on mcp_servers" ON mcp_servers FOR ALL USING (true);
CREATE POLICY "Allow all on labelers" ON labelers FOR ALL USING (true);
CREATE POLICY "Allow all on post_merge_actions" ON post_merge_actions FOR ALL USING (true);
CREATE POLICY "Allow all on agent_sessions" ON agent_sessions FOR ALL USING (true);
CREATE POLICY "Allow all on agent_steps" ON agent_steps FOR ALL USING (true);
CREATE POLICY "Allow all on agent_patches" ON agent_patches FOR ALL USING (true);
CREATE POLICY "Allow all on configurations" ON configurations FOR ALL USING (true);
CREATE POLICY "Allow all on learnings" ON learnings FOR ALL USING (true);
CREATE POLICY "Allow all on stacks" ON stacks FOR ALL USING (true);
CREATE POLICY "Allow all on stack_prs" ON stack_prs FOR ALL USING (true);

-- ============================================================================
-- Updated-at trigger helper (optional: add triggers per table if needed)
-- ============================================================================

-- Example trigger function for updated_at (uncomment and attach per table as needed):
--
-- CREATE OR REPLACE FUNCTION update_updated_at_column()
-- RETURNS TRIGGER AS $$
-- BEGIN
--     NEW.updated_at = now();
--     RETURN NEW;
-- END;
-- $$ language 'plpgsql';
--
-- CREATE TRIGGER update_users_updated_at BEFORE UPDATE ON users
--     FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
