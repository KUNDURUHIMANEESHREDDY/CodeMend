/**
 * In-memory mock data store shaped to replica/schema.sql.
 *
 * No Postgres connection is configured in this repo, so the API routes read
 * and write from this store. It mirrors the real tables and relationships so
 * the frontend can be wired to a real database later without changing the
 * route contracts.
 *
 * Entities: users, organizations, organization_members, repositories,
 * pull_requests, reviews, findings, triage_items, verify_runs,
 * verify_evidence, configurations, learnings.
 */

export type Role = "member" | "admin" | "owner";
export type PRStatus = "open" | "closed" | "merged" | "draft";
export type CIStatus = "pending" | "passing" | "failing" | "error" | "unknown";
export type ReviewVerdict = "approved" | "changes_requested" | "commented" | "pending";
export type FindingSeverity = "low" | "medium" | "high" | "blocker";
export type FindingStatus = "open" | "resolved" | "dismissed";
export type ReviewerType = "ai" | "human";
export type TriageColumn = "backlog" | "in_review" | "approved" | "merged" | "safe_to_close";
export type VerifyStatus = "pending" | "running" | "passed" | "failed" | "error";
export type ConfigProfile = "quiet" | "chill" | "assertive";
export type EvidenceKind = "screenshot" | "video" | "log" | "assertion";
export type LearningSource = "cli" | "ide" | "web" | "review";
export type ReviewSource = "cli" | "ide" | "web";
export type IntegrationPlatform = "slack" | "discord";
export type IntegrationStatus = "connected" | "disconnected" | "error";
export type MCPTransport = "stdio" | "sse" | "http";
export type MCPServerStatus = "connected" | "disconnected" | "error";
export type AgentSessionStatus = "running" | "paused" | "completed" | "stopped";
export type AgentStepType = "review" | "propose" | "apply" | "re-verify";
export type AgentStepStatus = "pending" | "running" | "completed" | "failed";
export type AgentPatchStatus = "pending" | "applied" | "rejected";
export type StackStatus = "open" | "closed" | "merged";

export interface Stack {
  id: string;
  repo_id: string;
  title: string;
  description?: string | null;
  base_branch: string;
  status: StackStatus;
  created_at: string;
  updated_at: string;
}

export interface StackPR {
  id: string;
  stack_id: string;
  pr_id: string;
  position: number;
  created_at: string;
}

export interface User {
  id: string;
  email: string;
  name?: string | null;
  avatar_url?: string | null;
  github_id?: string | null;
  role: Role;
  created_at: string;
  updated_at: string;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  plan: string;
  created_at: string;
  updated_at: string;
}

export interface OrganizationMember {
  id: string;
  org_id: string;
  user_id: string;
  role: Role;
  created_at: string;
}

export interface Repository {
  id: string;
  org_id: string;
  installation_id: string;
  repo_owner: string;
  repo_name: string;
  platform: string;
  auto_review: boolean;
  review_profile: ConfigProfile;
  config_source: string;
  created_at: string;
  updated_at: string;
}

export interface PullRequest {
  id: string;
  repo_id: string;
  platform_pr_number: number;
  title: string;
  description?: string | null;
  author_login: string;
  author_avatar_url?: string | null;
  base_branch: string;
  head_branch: string;
  head_sha: string;
  status: PRStatus;
  mergeable?: boolean | null;
  ci_status?: CIStatus | null;
  review_verdict?: ReviewVerdict | null;
  created_at: string;
  updated_at: string;
  merged_at?: string | null;
}

export interface Review {
  id: string;
  pr_id: string;
  reviewer_type: ReviewerType;
  source: ReviewSource;
  summary?: string | null;
  walkthrough_html?: string | null;
  sequence_diagram?: string | null;
  verdict?: ReviewVerdict | null;
  created_at: string;
}

export interface Finding {
  id: string;
  review_id: string;
  file_path: string;
  line_start: number;
  line_end: number;
  severity: FindingSeverity;
  category: string;
  message: string;
  suggestion_code?: string | null;
  status: FindingStatus;
  ai_fix_applied: boolean;
  created_at: string;
}

export interface TriageItem {
  id: string;
  pr_id: string;
  priority_score: number;
  value_score: number;
  risk_score: number;
  effort_score: number;
  overlap_flag: boolean;
  staleness_flag: boolean;
  skipBotComments: boolean;
  suggested_reviewer_id?: string | null;
  column: TriageColumn;
  created_at: string;
  updated_at: string;
}

export interface VerifyRun {
  id: string;
  pr_id: string;
  scenario_count: number;
  passed_count: number;
  failed_count: number;
  status: VerifyStatus;
  evidence_url?: string | null;
  execution_errors: any[];
  created_at: string;
  updated_at: string;
}

export interface VerifyEvidence {
  id: string;
  verify_run_id: string;
  kind: EvidenceKind;
  url: string;
  step_name?: string | null;
  created_at: string;
}

export interface CIPipelineRun {
  id: string;
  repo_id: string;
  pr_id?: string | null;
  pipeline_name: string;
  branch: string;
  commit_sha: string;
  status: CIStatus;
  duration_seconds?: number | null;
  failure_reason?: string | null;
  created_at: string;
  updated_at: string;
}

export interface Integration {
  id: string;
  org_id: string;
  repo_id?: string | null;
  platform: IntegrationPlatform;
  webhook_url: string;
  channel: string;
  status: IntegrationStatus;
  notify_on_review: boolean;
  notify_on_finding: boolean;
  notify_on_ci_failure: boolean;
  last_test_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface MCPServer {
  id: string;
  org_id: string;
  name: string;
  description?: string | null;
  transport: MCPTransport;
  command?: string | null;
  args?: string[] | null;
  url?: string | null;
  env?: Record<string, string> | null;
  is_enabled: boolean;
  status: MCPServerStatus;
  last_connected_at?: string | null;
  created_at: string;
  updated_at: string;
}

export type LabelerMatchOn = "title" | "body" | "author" | "path";

export interface LabelerRule {
  pattern: string;
  match_on: LabelerMatchOn;
  action: "add" | "remove";
}

export interface Labeler {
  id: string;
  org_id: string;
  repo_id: string | null;
  name: string;
  color: string;
  auto_apply: boolean;
  enabled: boolean;
  rules: LabelerRule[];
  created_at: string;
  updated_at: string;
}

export type PostMergeActionType = "notify_slack" | "delete_branch" | "tag_release";

export interface PostMergeAction {
  id: string;
  org_id: string;
  repo_id: string | null;
  name: string;
  type: PostMergeActionType;
  enabled: boolean;
  config: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface AgentSession {
  id: string;
  pr_id: string;
  status: AgentSessionStatus;
  current_step: number;
  total_steps: number;
  findings_resolved: number;
  findings_total: number;
  patches_applied: number;
  patches_rejected: number;
  created_at: string;
  updated_at: string;
}

export interface AgentStep {
  id: string;
  session_id: string;
  step_type: AgentStepType;
  input_summary?: string | null;
  output_summary?: string | null;
  status: AgentStepStatus;
  created_at: string;
  updated_at: string;
}

export interface AgentPatch {
  id: string;
  session_id: string;
  step_id: string;
  file_path: string;
  original_code?: string | null;
  proposed_code?: string | null;
  status: AgentPatchStatus;
  created_at: string;
  updated_at: string;
}

export interface Configuration {
  id: string;
  org_id?: string | null;
  repo_id?: string | null;
  yaml_content: string;
  profile: ConfigProfile;
  auto_review_rules: any;
  path_instructions: any[];
  created_at: string;
  updated_at: string;
}

export interface Learning {
  id: string;
  org_id: string;
  repo_id?: string | null;
  title: string;
  content: string;
  source: LearningSource;
  applied_count: number;
  created_at: string;
  updated_at: string;
}

function now() {
  return new Date().toISOString();
}

function id() {
  return crypto.randomUUID();
}

/* ------------------------------------------------------------------ */
/* Seed data                                                          */
/* ------------------------------------------------------------------ */

const SEED_USER: User = {
  id: "user-00000000-0000-0000-0000-000000000001",
  email: "dev@example.com",
  name: "Developer One",
  avatar_url: null,
  github_id: "github-1",
  role: "owner",
  created_at: now(),
  updated_at: now(),
};

const SEED_ORG: Organization = {
  id: "org-00000000-0000-0000-0000-000000000001",
  name: "Acme Corp",
  slug: "acme",
  plan: "pro",
  created_at: now(),
  updated_at: now(),
};

const SEED_MEMBER: OrganizationMember = {
  id: "member-00000000-0000-0000-0000-000000000001",
  org_id: SEED_ORG.id,
  user_id: SEED_USER.id,
  role: "owner",
  created_at: now(),
};

const SEED_REPOS: Repository[] = [
  {
    id: "repo-00000000-0000-0000-0000-000000000001",
    org_id: SEED_ORG.id,
    installation_id: "install-1",
    repo_owner: "acme",
    repo_name: "demo-repo",
    platform: "github",
    auto_review: true,
    review_profile: "chill",
    config_source: "web",
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "repo-00000000-0000-0000-0000-000000000002",
    org_id: SEED_ORG.id,
    installation_id: "install-2",
    repo_owner: "acme",
    repo_name: "frontend",
    platform: "github",
    auto_review: true,
    review_profile: "assertive",
    config_source: "yaml",
    created_at: now(),
    updated_at: now(),
  },
];

const SEED_PRS: PullRequest[] = [
  {
    id: "pr-00000000-0000-0000-0000-000000000001",
    repo_id: SEED_REPOS[0].id,
    platform_pr_number: 1,
    title: "Fix login redirect loop",
    description:
      "Redirects to /login after OAuth callback instead of the original page.",
    author_login: "alice",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "fix/login-redirect",
    head_sha: "a1b2c3d4e5f6",
    status: "open",
    mergeable: true,
    ci_status: "pending",
    review_verdict: "pending",
    created_at: now(),
    updated_at: now(),
    merged_at: null,
  },
  {
    id: "pr-00000000-0000-0000-0000-000000000002",
    repo_id: SEED_REPOS[0].id,
    platform_pr_number: 2,
    title: "Add dark mode toggle",
    description: "Add a dark/light theme toggle to the header.",
    author_login: "bob",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "feature/dark-mode",
    head_sha: "b2c3d4e5f6a1",
    status: "open",
    mergeable: true,
    ci_status: "failing",
    review_verdict: "changes_requested",
    created_at: now(),
    updated_at: now(),
    merged_at: null,
  },
  {
    id: "pr-00000000-0000-0000-0000-000000000003",
    repo_id: SEED_REPOS[0].id,
    platform_pr_number: 3,
    title: "Update dependencies",
    description: "Bump dependencies to latest stable versions.",
    author_login: "carol",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "deps/update",
    head_sha: "c3d4e5f6a1b2",
    status: "merged",
    mergeable: true,
    ci_status: "passing",
    review_verdict: "approved",
    created_at: now(),
    updated_at: now(),
    merged_at: now(),
  },
  {
    id: "pr-00000000-0000-0000-0000-000000000004",
    repo_id: SEED_REPOS[1].id,
    platform_pr_number: 4,
    title: "Refactor navigation component",
    description: "Extract shared navigation into a reusable component.",
    author_login: "dan",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "refactor/nav",
    head_sha: "d4e5f6a1b2c3",
    status: "open",
    mergeable: true,
    ci_status: "passing",
    review_verdict: "approved",
    created_at: now(),
    updated_at: now(),
    merged_at: null,
  },
];

const SEED_REVIEWS: Review[] = [
  {
    id: "review-00000000-0000-0000-0000-000000000001",
    pr_id: SEED_PRS[0].id,
    reviewer_type: "ai",
    source: "web",
    summary:
      "This PR fixes the redirect loop in the OAuth flow by storing the return URL in session state.",
    walkthrough_html: null,
    sequence_diagram: null,
    verdict: "pending",
    created_at: now(),
  },
  {
    id: "review-00000000-0000-0000-0000-000000000002",
    pr_id: SEED_PRS[1].id,
    reviewer_type: "ai",
    source: "web",
    summary: "Dark mode toggle added but contrast needs work in header.",
    walkthrough_html: null,
    sequence_diagram: null,
    verdict: "changes_requested",
    created_at: now(),
  },
  {
    id: "review-00000000-0000-0000-0000-000000000003",
    pr_id: SEED_PRS[3].id,
    reviewer_type: "ai",
    source: "web",
    summary: "Navigation refactor looks clean and well tested.",
    walkthrough_html: null,
    sequence_diagram: null,
    verdict: "approved",
    created_at: now(),
  },
];

const SEED_FINDINGS: Finding[] = [
  {
    id: "finding-00000000-0000-0000-0000-000000000001",
    review_id: SEED_REVIEWS[0].id,
    file_path: "src/auth/oauth.ts",
    line_start: 42,
    line_end: 42,
    severity: "high",
    category: "security",
    message:
      "Return URL is not validated, allowing open redirect to external domains.",
    suggestion_code:
      'const allowed = new URL(returnUrl).origin;\nif (!ALLOWED_ORIGINS.includes(allowed)) {\n  return redirect("/");\n}',
    status: "open",
    ai_fix_applied: false,
    created_at: now(),
  },
  {
    id: "finding-00000000-0000-0000-0000-000000000002",
    review_id: SEED_REVIEWS[0].id,
    file_path: "src/auth/oauth.ts",
    line_start: 55,
    line_end: 58,
    severity: "medium",
    category: "style",
    message: "Missing JSDoc on public callback handler.",
    suggestion_code: null,
    status: "open",
    ai_fix_applied: false,
    created_at: now(),
  },
  {
    id: "finding-00000000-0000-0000-0000-000000000003",
    review_id: SEED_REVIEWS[1].id,
    file_path: "src/components/ThemeToggle.tsx",
    line_start: 12,
    line_end: 12,
    severity: "low",
    category: "style",
    message: "Use semantic color variables instead of hardcoded hex.",
    suggestion_code: null,
    status: "dismissed",
    ai_fix_applied: false,
    created_at: now(),
  },
  {
    id: "finding-00000000-0000-0000-0000-000000000004",
    review_id: SEED_REVIEWS[2].id,
    file_path: "src/components/Nav.tsx",
    line_start: 5,
    line_end: 7,
    severity: "low",
    category: "code",
    message: "Consider extracting link list into a subcomponent.",
    suggestion_code: null,
    status: "resolved",
    ai_fix_applied: true,
    created_at: now(),
  },
];

const SEED_TRIAGE: TriageItem[] = [
  {
    id: "triage-00000000-0000-0000-0000-000000000001",
    pr_id: SEED_PRS[0].id,
    priority_score: 8.5,
    value_score: 9,
    risk_score: 7,
    effort_score: 3,
    overlap_flag: false,
    staleness_flag: false,
    skipBotComments: false,
    suggested_reviewer_id: SEED_USER.id,
    column: "in_review",
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "triage-00000000-0000-0000-0000-000000000002",
    pr_id: SEED_PRS[1].id,
    priority_score: 6,
    value_score: 5,
    risk_score: 4,
    effort_score: 2,
    overlap_flag: false,
    staleness_flag: false,
    skipBotComments: false,
    suggested_reviewer_id: SEED_USER.id,
    column: "backlog",
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "triage-00000000-0000-0000-0000-000000000003",
    pr_id: SEED_PRS[3].id,
    priority_score: 4,
    value_score: 3,
    risk_score: 2,
    effort_score: 1,
    overlap_flag: false,
    staleness_flag: false,
    skipBotComments: false,
    suggested_reviewer_id: null,
    column: "merged",
    created_at: now(),
    updated_at: now(),
  },
];

const SEED_VERIFY_RUNS: VerifyRun[] = [
  {
    id: "verify-00000000-0000-0000-0000-000000000001",
    pr_id: SEED_PRS[0].id,
    scenario_count: 3,
    passed_count: 3,
    failed_count: 0,
    status: "passed",
    evidence_url: null,
    execution_errors: [],
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "verify-00000000-0000-0000-0000-000000000002",
    pr_id: SEED_PRS[1].id,
    scenario_count: 2,
    passed_count: 1,
    failed_count: 1,
    status: "failed",
    evidence_url: null,
    execution_errors: [{ step: "login-flow", error: "timeout" }],
    created_at: now(),
    updated_at: now(),
  },
];

const SEED_CI_PIPELINES: CIPipelineRun[] = [
  {
    id: "ci-00000000-0000-0000-0000-000000000001",
    repo_id: SEED_REPOS[0].id,
    pr_id: SEED_PRS[0].id,
    pipeline_name: "GitHub Actions",
    branch: "fix/login-redirect",
    commit_sha: "a1b2c3d4e5f6",
    status: "failing",
    duration_seconds: 420,
    failure_reason: "Test timeout: login-flow integration test exceeded 300s",
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "ci-00000000-0000-0000-0000-000000000002",
    repo_id: SEED_REPOS[0].id,
    pr_id: SEED_PRS[1].id,
    pipeline_name: "GitHub Actions",
    branch: "feature/dark-mode",
    commit_sha: "b2c3d4e5f6a1",
    status: "failing",
    duration_seconds: 180,
    failure_reason: "Build error: TypeScript type mismatch in ThemeToggle component",
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "ci-00000000-0000-0000-0000-000000000003",
    repo_id: SEED_REPOS[0].id,
    pr_id: SEED_PRS[2].id,
    pipeline_name: "GitHub Actions",
    branch: "deps/update",
    commit_sha: "c3d4e5f6a1b2",
    status: "passing",
    duration_seconds: 300,
    failure_reason: null,
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "ci-00000000-0000-0000-0000-000000000004",
    repo_id: SEED_REPOS[1].id,
    pr_id: SEED_PRS[3].id,
    pipeline_name: "GitHub Actions",
    branch: "refactor/nav",
    commit_sha: "d4e5f6a1b2c3",
    status: "passing",
    duration_seconds: 240,
    failure_reason: null,
    created_at: now(),
    updated_at: now(),
  },
];

const SEED_CONFIGS: Configuration[] = [
  {
    id: "config-00000000-0000-0000-0000-000000000001",
    org_id: SEED_ORG.id,
    repo_id: null,
    yaml_content: "# Organization defaults\nprofile: chill\nauto_review: true\n",
    profile: "chill",
    auto_review_rules: {},
    path_instructions: [],
    created_at: now(),
    updated_at: now(),
  },
];

const SEED_INTEGRATIONS: Integration[] = [
  {
    id: "integration-00000000-0000-0000-0000-000000000001",
    org_id: SEED_ORG.id,
    repo_id: SEED_REPOS[0].id,
    platform: "slack",
    webhook_url: "https://example.com/slack/webhook/placeholder",
    channel: "#engineering",
    status: "connected",
    notify_on_review: true,
    notify_on_finding: true,
    notify_on_ci_failure: true,
    last_test_at: now(),
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "integration-00000000-0000-0000-0000-000000000002",
    org_id: SEED_ORG.id,
    repo_id: null,
    platform: "discord",
    webhook_url: "https://discord.com/api/webhooks/000000000000000000/XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX",
    channel: "#dev-alerts",
    status: "connected",
    notify_on_review: false,
    notify_on_finding: true,
    notify_on_ci_failure: true,
    last_test_at: now(),
    created_at: now(),
    updated_at: now(),
  },
];

const SEED_MCP_SERVERS: MCPServer[] = [
  {
    id: "mcp-00000000-0000-0000-0000-000000000001",
    org_id: SEED_ORG.id,
    name: "GitHub MCP",
    description:
      "Official GitHub MCP server for repository and pull-request context.",
    transport: "stdio",
    command: "npx",
    args: ["-y", "@modelcontextprotocol/server-github"],
    env: { GITHUB_TOKEN: "ghp_example" },
    is_enabled: true,
    status: "connected",
    last_connected_at: now(),
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "mcp-00000000-0000-0000-0000-000000000002",
    org_id: SEED_ORG.id,
    name: "Filesystem MCP",
    description:
      "Read/write local files for review and verify steps.",
    transport: "stdio",
    command: "npx",
    args: ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"],
    env: null,
    is_enabled: false,
    status: "disconnected",
    last_connected_at: null,
    created_at: now(),
    updated_at: now(),
  },
];

const SEED_LABELERS: Labeler[] = [
  {
    id: "labeler-00000000-0000-0000-0000-000000000001",
    org_id: SEED_ORG.id,
    repo_id: SEED_REPOS[0].id,
    name: "frontend",
    color: "#3b82f6",
    auto_apply: true,
    enabled: true,
    rules: [
      { pattern: "src/components/**", match_on: "path", action: "add" },
      { pattern: "frontend", match_on: "title", action: "add" },
    ],
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "labeler-00000000-0000-0000-0000-000000000002",
    org_id: SEED_ORG.id,
    repo_id: null,
    name: "docs",
    color: "#94a3b8",
    auto_apply: false,
    enabled: true,
    rules: [
      { pattern: "docs/**", match_on: "path", action: "add" },
    ],
    created_at: now(),
    updated_at: now(),
  },
];

const SEED_POST_MERGE_ACTIONS: PostMergeAction[] = [
  {
    id: "post-merge-00000000-0000-0000-0000-000000000001",
    org_id: SEED_ORG.id,
    repo_id: SEED_REPOS[0].id,
    name: "Notify Slack on merge",
    type: "notify_slack",
    enabled: true,
    config: { channel: "#releases", message: "PR {{pr_number}} merged into {{base_branch}}" },
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "post-merge-00000000-0000-0000-0000-000000000002",
    org_id: SEED_ORG.id,
    repo_id: null,
    name: "Delete source branch",
    type: "delete_branch",
    enabled: true,
    config: { delete_after_merge: true },
    created_at: now(),
    updated_at: now(),
  },
];

const SEED_AGENT_SESSIONS: AgentSession[] = [
  {
    id: "agent-session-00000000-0000-0000-0000-000000000001",
    pr_id: SEED_PRS[0].id,
    status: "running",
    current_step: 1,
    total_steps: 4,
    findings_resolved: 0,
    findings_total: 2,
    patches_applied: 0,
    patches_rejected: 0,
    created_at: now(),
    updated_at: now(),
  },
];

const SEED_AGENT_STEPS: AgentStep[] = [
  {
    id: "agent-step-00000000-0000-0000-0000-000000000001",
    session_id: SEED_AGENT_SESSIONS[0].id,
    step_type: "review",
    input_summary: "PR #1: Fix login redirect loop - 2 files changed",
    output_summary: "Found 2 findings: 1 high (open redirect), 1 medium (missing JSDoc)",
    status: "completed",
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "agent-step-00000000-0000-0000-0000-000000000002",
    session_id: SEED_AGENT_SESSIONS[0].id,
    step_type: "propose",
    input_summary: "2 open findings from review step",
    output_summary: "Proposed 2 patches: validate return URL, add JSDoc to callback",
    status: "completed",
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "agent-step-00000000-0000-0000-0000-000000000003",
    session_id: SEED_AGENT_SESSIONS[0].id,
    step_type: "apply",
    input_summary: "2 proposed patches awaiting approval",
    output_summary: null,
    status: "pending",
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "agent-step-00000000-0000-0000-0000-000000000004",
    session_id: SEED_AGENT_SESSIONS[0].id,
    step_type: "re-verify",
    input_summary: null,
    output_summary: null,
    status: "pending",
    created_at: now(),
    updated_at: now(),
  },
];

const SEED_AGENT_PATCHES: AgentPatch[] = [
  {
    id: "agent-patch-00000000-0000-0000-0000-000000000001",
    session_id: SEED_AGENT_SESSIONS[0].id,
    step_id: SEED_AGENT_STEPS[2].id,
    file_path: "src/auth/oauth.ts",
    original_code: "return redirect(returnUrl);",
    proposed_code:
      "const allowed = new URL(returnUrl).origin;\nif (!ALLOWED_ORIGINS.includes(allowed)) {\n  return redirect(\"/\");\n}\nreturn redirect(returnUrl);",
    status: "pending",
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "agent-patch-00000000-0000-0000-0000-000000000002",
    session_id: SEED_AGENT_SESSIONS[0].id,
    step_id: SEED_AGENT_STEPS[2].id,
    file_path: "src/auth/oauth.ts",
    original_code: "async function handleCallback(req, res) {",
    proposed_code:
      "/**\n * Handles the OAuth callback from the identity provider.\n * Validates the return URL before redirecting.\n */\nasync function handleCallback(req, res) {",
    status: "pending",
    created_at: now(),
    updated_at: now(),
  },
];

const SEED_STACKS: Stack[] = [
  {
    id: "stack-00000000-0000-0000-0000-000000000001",
    repo_id: SEED_REPOS[0].id,
    title: "OAuth + dark mode stack",
    description:
      "Stacked PRs that fix the OAuth redirect loop, then layer a dark mode toggle on top.",
    base_branch: "main",
    status: "open",
    created_at: now(),
    updated_at: now(),
  },
  {
    id: "stack-00000000-0000-0000-0000-000000000002",
    repo_id: SEED_REPOS[1].id,
    title: "Navigation refactor stack",
    description: "Single-PR stack extracting shared navigation into a reusable component.",
    base_branch: "main",
    status: "open",
    created_at: now(),
    updated_at: now(),
  },
];

const SEED_STACK_PRS: StackPR[] = [
  {
    id: "stack-pr-00000000-0000-0000-0000-000000000001",
    stack_id: SEED_STACKS[0].id,
    pr_id: SEED_PRS[0].id,
    position: 1,
    created_at: now(),
  },
  {
    id: "stack-pr-00000000-0000-0000-0000-000000000002",
    stack_id: SEED_STACKS[0].id,
    pr_id: SEED_PRS[1].id,
    position: 2,
    created_at: now(),
  },
  {
    id: "stack-pr-00000000-0000-0000-0000-000000000003",
    stack_id: SEED_STACKS[1].id,
    pr_id: SEED_PRS[3].id,
    position: 1,
    created_at: now(),
  },
];

/* ------------------------------------------------------------------ */
/* Store                                                              */
/* ------------------------------------------------------------------ */

export class Store {
  private users = new Map<string, User>([[SEED_USER.id, SEED_USER]]);
  private organizations = new Map<string, Organization>([[SEED_ORG.id, SEED_ORG]]);
  private members = new Map<string, OrganizationMember>([[SEED_MEMBER.id, SEED_MEMBER]]);
  private repositories = new Map<string, Repository>(
    SEED_REPOS.map((r) => [r.id, r])
  );
  private pullRequests = new Map<string, PullRequest>(
    SEED_PRS.map((p) => [p.id, p])
  );
  private reviews = new Map<string, Review>(SEED_REVIEWS.map((r) => [r.id, r]));
  private findings = new Map<string, Finding>(SEED_FINDINGS.map((f) => [f.id, f]));
  private triageItems = new Map<string, TriageItem>(
    SEED_TRIAGE.map((t) => [t.id, t])
  );
  private verifyRuns = new Map<string, VerifyRun>(
    SEED_VERIFY_RUNS.map((v) => [v.id, v])
  );
  private verifyEvidence = new Map<string, VerifyEvidence>();
  private ciPipelineRuns = new Map<string, CIPipelineRun>(
    SEED_CI_PIPELINES.map((c) => [c.id, c])
  );
  private integrations = new Map<string, Integration>(
    SEED_INTEGRATIONS.map((i) => [i.id, i])
  );
  private mcpServers = new Map<string, MCPServer>(
    SEED_MCP_SERVERS.map((s) => [s.id, s])
  );
  private labelers = new Map<string, Labeler>(
    SEED_LABELERS.map((l) => [l.id, l])
  );
  private postMergeActions = new Map<string, PostMergeAction>(
    SEED_POST_MERGE_ACTIONS.map((a) => [a.id, a])
  );
  private agentSessions = new Map<string, AgentSession>(
    SEED_AGENT_SESSIONS.map((s) => [s.id, s])
  );
  private agentSteps = new Map<string, AgentStep>(
    SEED_AGENT_STEPS.map((s) => [s.id, s])
  );
  private agentPatches = new Map<string, AgentPatch>(
    SEED_AGENT_PATCHES.map((p) => [p.id, p])
  );
  private configurations = new Map<string, Configuration>(
    SEED_CONFIGS.map((c) => [c.id, c])
  );
  private learnings = new Map<string, Learning>();
  private stacks = new Map<string, Stack>(
    SEED_STACKS.map((s) => [s.id, s])
  );
  private stackPRs = new Map<string, StackPR>(
    SEED_STACK_PRS.map((sp) => [sp.id, sp])
  );

  /* ---------- users ---------- */
  getUser(id: string) {
    return this.users.get(id) ?? null;
  }
  getUserByEmail(email: string) {
    return (
      Array.from(this.users.values()).find((u) => u.email === email) ?? null
    );
  }
  createUser(user: Omit<User, "id" | "created_at" | "updated_at">): User {
    const u: User = {
      ...user,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.users.set(u.id, u);
    return u;
  }

  /* ---------- organizations ---------- */
  getOrganization(id: string) {
    return this.organizations.get(id) ?? null;
  }
  listOrganizations() {
    return Array.from(this.organizations.values());
  }
  createOrganization(org: Omit<Organization, "id" | "created_at" | "updated_at">) {
    const o: Organization = {
      ...org,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.organizations.set(o.id, o);
    return o;
  }

  /* ---------- members ---------- */
  listMembers(orgId: string) {
    return Array.from(this.members.values()).filter((m) => m.org_id === orgId);
  }
  createMember(
    member: Omit<OrganizationMember, "id" | "created_at">
  ): OrganizationMember {
    const m: OrganizationMember = { ...member, id: id(), created_at: now() };
    this.members.set(m.id, m);
    return m;
  }

  /* ---------- repositories ---------- */
  listRepositories(orgId?: string) {
    let items = Array.from(this.repositories.values());
    if (orgId) items = items.filter((r) => r.org_id === orgId);
    return items;
  }
  getRepository(id: string) {
    return this.repositories.get(id) ?? null;
  }
  getRepositoryByOwnerName(owner: string, name: string) {
    return (
      Array.from(this.repositories.values()).find(
        (r) => r.repo_owner === owner && r.repo_name === name
      ) ?? null
    );
  }
  createRepository(repo: Omit<Repository, "id" | "created_at" | "updated_at">) {
    const r: Repository = {
      ...repo,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.repositories.set(r.id, r);
    return r;
  }
  updateRepository(id: string, patch: Partial<Repository>) {
    const r = this.repositories.get(id);
    if (!r) return null;
    const updated = { ...r, ...patch, updated_at: now() };
    this.repositories.set(id, updated);
    return updated;
  }

  /* ---------- pull requests ---------- */
  listPullRequests(repoId?: string, status?: PRStatus) {
    let items = Array.from(this.pullRequests.values());
    if (repoId) items = items.filter((p) => p.repo_id === repoId);
    if (status) items = items.filter((p) => p.status === status);
    return items.sort((a, b) => b.platform_pr_number - a.platform_pr_number);
  }
  getPullRequest(id: string) {
    return this.pullRequests.get(id) ?? null;
  }
  getPullRequestByRepoNumber(repoId: string, number: number) {
    return (
      Array.from(this.pullRequests.values()).find(
        (p) => p.repo_id === repoId && p.platform_pr_number === number
      ) ?? null
    );
  }
  createPullRequest(pr: Omit<PullRequest, "id" | "created_at" | "updated_at" | "merged_at">) {
    const p: PullRequest = {
      ...pr,
      id: id(),
      created_at: now(),
      updated_at: now(),
      merged_at: null,
    };
    this.pullRequests.set(p.id, p);
    return p;
  }
  updatePullRequest(id: string, patch: Partial<PullRequest>) {
    const p = this.pullRequests.get(id);
    if (!p) return null;
    const updated = { ...p, ...patch, updated_at: now() };
    this.pullRequests.set(id, updated);
    return updated;
  }

  /* ---------- reviews ---------- */
  getReview(id: string) {
    return this.reviews.get(id) ?? null;
  }
  listReviewsByPR(prId: string) {
    return Array.from(this.reviews.values())
      .filter((r) => r.pr_id === prId)
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
  }
  listReviewsBySource(source: ReviewSource) {
    return Array.from(this.reviews.values()).filter((r) => r.source === source);
  }
  listReviewsByPRAndSource(prId: string, source: ReviewSource) {
    return Array.from(this.reviews.values())
      .filter((r) => r.pr_id === prId && r.source === source)
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
  }
  createReview(review: Omit<Review, "id" | "created_at">): Review {
    const r: Review = { ...review, id: id(), created_at: now() };
    this.reviews.set(r.id, r);
    return r;
  }
  updateReview(id: string, patch: Partial<Review>) {
    const r = this.reviews.get(id);
    if (!r) return null;
    const updated = { ...r, ...patch };
    this.reviews.set(id, updated);
    return updated;
  }

  /* ---------- findings ---------- */
  getFinding(id: string) {
    return this.findings.get(id) ?? null;
  }
  listFindingsByReview(reviewId: string) {
    return Array.from(this.findings.values())
      .filter((f) => f.review_id === reviewId)
      .sort((a, b) => a.line_start - b.line_start);
  }
  listFindingsByPR(prId: string) {
    const reviewIds = new Set(
      Array.from(this.reviews.values())
        .filter((r) => r.pr_id === prId)
        .map((r) => r.id)
    );
    return Array.from(this.findings.values())
      .filter((f) => reviewIds.has(f.review_id))
      .sort((a, b) => a.line_start - b.line_start);
  }
  updateFinding(id: string, patch: Partial<Finding>) {
    const f = this.findings.get(id);
    if (!f) return null;
    const updated = { ...f, ...patch };
    this.findings.set(id, updated);
    return updated;
  }

  /* ---------- triage ---------- */
  listTriageItems(filters?: { column?: TriageColumn; repoId?: string }) {
    let items = Array.from(this.triageItems.values());
    if (filters?.column) items = items.filter((t) => t.column === filters.column);
    if (filters?.repoId) {
      items = items.filter((t) => {
        const pr = this.pullRequests.get(t.pr_id);
        return pr && pr.repo_id === filters.repoId;
      });
    }
    return items.sort((a, b) => b.priority_score - a.priority_score);
  }
  getTriageItem(id: string) {
    return this.triageItems.get(id) ?? null;
  }
  updateTriageItem(id: string, patch: Partial<TriageItem>) {
    const t = this.triageItems.get(id);
    if (!t) return null;
    const updated = { ...t, ...patch, updated_at: now() };
    this.triageItems.set(id, updated);
    return updated;
  }

  /* ---------- verify runs ---------- */
  listVerifyRuns(prId?: string) {
    let items = Array.from(this.verifyRuns.values());
    if (prId) items = items.filter((v) => v.pr_id === prId);
    return items.sort((a, b) => b.created_at.localeCompare(a.created_at));
  }
  getVerifyRun(id: string) {
    return this.verifyRuns.get(id) ?? null;
  }
  listVerifyEvidence(runId: string) {
    return Array.from(this.verifyEvidence.values()).filter(
      (e) => e.verify_run_id === runId
    );
  }
  createVerifyRun(run: Omit<VerifyRun, "id" | "created_at" | "updated_at">) {
    const v: VerifyRun = {
      ...run,
      id: id(),
      created_at: now(),
      updated_at: now(),
      execution_errors: run.execution_errors ?? [],
    };
    this.verifyRuns.set(v.id, v);
    return v;
  }
  updateVerifyRun(id: string, patch: Partial<VerifyRun>) {
    const v = this.verifyRuns.get(id);
    if (!v) return null;
    const updated = { ...v, ...patch, updated_at: now() };
    this.verifyRuns.set(id, updated);
    return updated;
  }
  addVerifyEvidence(evidence: Omit<VerifyEvidence, "id" | "created_at">) {
    const e: VerifyEvidence = { ...evidence, id: id(), created_at: now() };
    this.verifyEvidence.set(e.id, e);
    return e;
  }

  /* ---------- CI pipeline runs ---------- */
  listCIPipelineRuns(repoId?: string, status?: CIStatus) {
    let items = Array.from(this.ciPipelineRuns.values());
    if (repoId) items = items.filter((c) => c.repo_id === repoId);
    if (status) items = items.filter((c) => c.status === status);
    return items.sort((a, b) => b.created_at.localeCompare(a.created_at));
  }
  getCIPipelineRun(id: string) {
    return this.ciPipelineRuns.get(id) ?? null;
  }
  listCIPipelineRunsByPR(prId: string) {
    return Array.from(this.ciPipelineRuns.values())
      .filter((c) => c.pr_id === prId)
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
  }
  createCIPipelineRun(run: Omit<CIPipelineRun, "id" | "created_at" | "updated_at">) {
    const c: CIPipelineRun = {
      ...run,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.ciPipelineRuns.set(c.id, c);
    return c;
  }
  updateCIPipelineRun(id: string, patch: Partial<CIPipelineRun>) {
    const c = this.ciPipelineRuns.get(id);
    if (!c) return null;
    const updated = { ...c, ...patch, updated_at: now() };
    this.ciPipelineRuns.set(id, updated);
    return updated;
  }

  /* ---------- integrations ---------- */
  listIntegrations(orgId: string, repoId?: string) {
    let items = Array.from(this.integrations.values()).filter(
      (i) => i.org_id === orgId
    );
    if (repoId) items = items.filter((i) => i.repo_id === repoId);
    return items.sort((a, b) => b.created_at.localeCompare(a.created_at));
  }
  getIntegration(id: string) {
    return this.integrations.get(id) ?? null;
  }
  createIntegration(
    integration: Omit<Integration, "id" | "created_at" | "updated_at">
  ): Integration {
    const i: Integration = {
      ...integration,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.integrations.set(i.id, i);
    return i;
  }
  updateIntegration(id: string, patch: Partial<Integration>) {
    const i = this.integrations.get(id);
    if (!i) return null;
    const updated = { ...i, ...patch, updated_at: now() };
    this.integrations.set(id, updated);
    return updated;
  }
  deleteIntegration(id: string) {
    return this.integrations.delete(id);
  }

  /* ---------- labelers ---------- */
  listLabelers(orgId: string, repoId?: string) {
    let items = Array.from(this.labelers.values()).filter(
      (l) => l.org_id === orgId
    );
    if (repoId) items = items.filter((l) => l.repo_id === repoId);
    return items.sort((a, b) => b.created_at.localeCompare(a.created_at));
  }
  getLabeler(id: string) {
    return this.labelers.get(id) ?? null;
  }
  createLabeler(
    labeler: Omit<Labeler, "id" | "created_at" | "updated_at">
  ): Labeler {
    const l: Labeler = {
      ...labeler,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.labelers.set(l.id, l);
    return l;
  }
  updateLabeler(id: string, patch: Partial<Labeler>) {
    const l = this.labelers.get(id);
    if (!l) return null;
    const updated = { ...l, ...patch, updated_at: now() };
    this.labelers.set(id, updated);
    return updated;
  }
  deleteLabeler(id: string) {
    return this.labelers.delete(id);
  }

  /* ---------- post-merge actions ---------- */
  listPostMergeActions(orgId: string, repoId?: string) {
    let items = Array.from(this.postMergeActions.values()).filter(
      (a) => a.org_id === orgId
    );
    if (repoId) items = items.filter((a) => a.repo_id === repoId);
    return items.sort((a, b) => b.created_at.localeCompare(a.created_at));
  }
  getPostMergeAction(id: string) {
    return this.postMergeActions.get(id) ?? null;
  }
  createPostMergeAction(
    action: Omit<PostMergeAction, "id" | "created_at" | "updated_at">
  ): PostMergeAction {
    const a: PostMergeAction = {
      ...action,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.postMergeActions.set(a.id, a);
    return a;
  }
  updatePostMergeAction(id: string, patch: Partial<PostMergeAction>) {
    const a = this.postMergeActions.get(id);
    if (!a) return null;
    const updated = { ...a, ...patch, updated_at: now() };
    this.postMergeActions.set(id, updated);
    return updated;
  }
  deletePostMergeAction(id: string) {
    return this.postMergeActions.delete(id);
  }

  /* ---------- mcp servers ---------- */
  listMCPServers(orgId?: string) {
    let items = Array.from(this.mcpServers.values());
    if (orgId) items = items.filter((s) => s.org_id === orgId);
    return items.sort((a, b) => b.created_at.localeCompare(a.created_at));
  }
  getMCPServer(id: string) {
    return this.mcpServers.get(id) ?? null;
  }
  createMCPServer(
    server: Omit<MCPServer, "id" | "created_at" | "updated_at">
  ): MCPServer {
    const s: MCPServer = {
      ...server,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.mcpServers.set(s.id, s);
    return s;
  }
  updateMCPServer(id: string, patch: Partial<MCPServer>) {
    const s = this.mcpServers.get(id);
    if (!s) return null;
    const updated = { ...s, ...patch, updated_at: now() };
    this.mcpServers.set(id, updated);
    return updated;
  }
  deleteMCPServer(id: string) {
    return this.mcpServers.delete(id);
  }
  toggleMCPServer(id: string) {
    const s = this.mcpServers.get(id);
    if (!s) return null;
    const updated = { ...s, is_enabled: !s.is_enabled, updated_at: now() };
    this.mcpServers.set(id, updated);
    return updated;
  }

  /* ---------- agent sessions ---------- */
  listAgentSessions(prId?: string) {
    let items = Array.from(this.agentSessions.values());
    if (prId) items = items.filter((s) => s.pr_id === prId);
    return items.sort((a, b) => b.created_at.localeCompare(a.created_at));
  }
  getAgentSession(id: string) {
    return this.agentSessions.get(id) ?? null;
  }
  createAgentSession(
    session: Omit<AgentSession, "id" | "created_at" | "updated_at">
  ): AgentSession {
    const s: AgentSession = {
      ...session,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.agentSessions.set(s.id, s);
    return s;
  }
  updateAgentSession(id: string, patch: Partial<AgentSession>) {
    const s = this.agentSessions.get(id);
    if (!s) return null;
    const updated = { ...s, ...patch, updated_at: now() };
    this.agentSessions.set(id, updated);
    return updated;
  }
  deleteAgentSession(id: string) {
    return this.agentSessions.delete(id);
  }

  /* ---------- agent steps ---------- */
  listAgentSteps(sessionId: string) {
    return Array.from(this.agentSteps.values())
      .filter((s) => s.session_id === sessionId)
      .sort((a, b) => a.created_at.localeCompare(b.created_at));
  }
  getAgentStep(id: string) {
    return this.agentSteps.get(id) ?? null;
  }
  createAgentStep(step: Omit<AgentStep, "id" | "created_at" | "updated_at">) {
    const s: AgentStep = {
      ...step,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.agentSteps.set(s.id, s);
    return s;
  }
  updateAgentStep(id: string, patch: Partial<AgentStep>) {
    const s = this.agentSteps.get(id);
    if (!s) return null;
    const updated = { ...s, ...patch, updated_at: now() };
    this.agentSteps.set(id, updated);
    return updated;
  }

  /* ---------- agent patches ---------- */
  listAgentPatches(stepId: string) {
    return Array.from(this.agentPatches.values())
      .filter((p) => p.step_id === stepId)
      .sort((a, b) => a.created_at.localeCompare(b.created_at));
  }
  getAgentPatch(id: string) {
    return this.agentPatches.get(id) ?? null;
  }
  createAgentPatch(
    patch: Omit<AgentPatch, "id" | "created_at" | "updated_at">
  ): AgentPatch {
    const p: AgentPatch = {
      ...patch,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.agentPatches.set(p.id, p);
    return p;
  }
  updateAgentPatch(id: string, patch: Partial<AgentPatch>) {
    const p = this.agentPatches.get(id);
    if (!p) return null;
    const updated = { ...p, ...patch, updated_at: now() };
    this.agentPatches.set(id, updated);
    return updated;
  }

  /* ---------- configurations ---------- */
  getConfiguration(orgId?: string | null, repoId?: string | null) {
    return (
      Array.from(this.configurations.values()).find(
        (c) =>
          (orgId ? c.org_id === orgId : c.org_id == null) &&
          (repoId ? c.repo_id === repoId : c.repo_id == null)
      ) ?? null
    );
  }
  upsertConfiguration(
    config: Omit<Configuration, "id" | "created_at" | "updated_at">
  ): Configuration {
    const existing = this.getConfiguration(config.org_id ?? null, config.repo_id ?? null);
    if (existing) {
      const updated = { ...existing, ...config, updated_at: now() };
      this.configurations.set(existing.id, updated);
      return updated;
    }
    const c: Configuration = {
      ...config,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.configurations.set(c.id, c);
    return c;
  }

  /* ---------- learnings ---------- */
  listLearnings(orgId: string) {
    return Array.from(this.learnings.values())
      .filter((l) => l.org_id === orgId)
      .sort((a, b) => b.applied_count - a.applied_count);
  }
  createLearning(learning: Omit<Learning, "id" | "created_at" | "updated_at">) {
    const l: Learning = {
      ...learning,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.learnings.set(l.id, l);
    return l;
  }

  /* ---------- stacks ---------- */
  listStacks(repoId?: string) {
    let items = Array.from(this.stacks.values());
    if (repoId) items = items.filter((s) => s.repo_id === repoId);
    return items.sort((a, b) => b.created_at.localeCompare(a.created_at));
  }
  getStack(id: string) {
    return this.stacks.get(id) ?? null;
  }
  createStack(stack: Omit<Stack, "id" | "created_at" | "updated_at">): Stack {
    const s: Stack = {
      ...stack,
      id: id(),
      created_at: now(),
      updated_at: now(),
    };
    this.stacks.set(s.id, s);
    return s;
  }
  updateStack(id: string, patch: Partial<Stack>) {
    const s = this.stacks.get(id);
    if (!s) return null;
    const updated = { ...s, ...patch, updated_at: now() };
    this.stacks.set(id, updated);
    return updated;
  }
  deleteStack(id: string) {
    // Remove all stack PRs belonging to this stack first.
    for (const [spId, sp] of this.stackPRs.entries()) {
      if (sp.stack_id === id) this.stackPRs.delete(spId);
    }
    return this.stacks.delete(id);
  }

  /* ---------- stack PRs ---------- */
  listStackPRs(stackId: string) {
    return Array.from(this.stackPRs.values())
      .filter((sp) => sp.stack_id === stackId)
      .sort((a, b) => a.position - b.position);
  }
  getStackPR(id: string) {
    return this.stackPRs.get(id) ?? null;
  }
  addStackPR(
    stackId: string,
    prId: string,
    position?: number
  ): StackPR | null {
    if (!this.stacks.get(stackId)) return null;
    // Prevent duplicate PR in the same stack.
    if (Array.from(this.stackPRs.values()).some((sp) => sp.stack_id === stackId && sp.pr_id === prId)) {
      return null;
    }
    const pos = position ?? (this.listStackPRs(stackId).length + 1);
    const sp: StackPR = {
      id: id(),
      stack_id: stackId,
      pr_id: prId,
      position: pos,
      created_at: now(),
    };
    this.stackPRs.set(sp.id, sp);
    return sp;
  }
  removeStackPR(stackId: string, prId: string) {
    for (const [spId, sp] of this.stackPRs.entries()) {
      if (sp.stack_id === stackId && sp.pr_id === prId) {
        this.stackPRs.delete(spId);
        return true;
      }
    }
    return false;
  }
}

export const store = new Store();
