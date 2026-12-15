/**
 * API client that proxies Next.js API routes to the Rust backend.
 * Replaces the in-memory store.ts with HTTP calls to the Rust backend.
 *
 * Base URL: NEXT_PUBLIC_API_URL (default http://localhost:3001/api)
 */

const API_BASE = (typeof process !== "undefined" && process.env.NEXT_PUBLIC_API_URL)
  ? process.env.NEXT_PUBLIC_API_URL
  : "http://localhost:3001/api";

async function request<T = unknown>(
  path: string,
  { method = "GET", body, headers = {} }: { method?: string; body?: unknown; headers?: Record<string, string> } = {}
): Promise<T> {
  const url = path.startsWith("http") ? path : `${API_BASE}${path}`;
  const res = await fetch(url, {
    method,
    headers: {
      "Content-Type": "application/json",
      ...headers,
    },
    body: body ? JSON.stringify(body) : undefined,
  });

  if (!res.ok) {
    const errorText = await res.text().catch(() => "");
    throw new Error(`API ${method} ${path} failed (${res.status}): ${errorText}`);
  }

  if (res.status === 204) {
    return undefined as T;
  }

  return res.json();
}

// ============================================================================
// Auth
// ============================================================================

export interface LoginRequest {
  email: string;
  password?: string;
  api_key?: string;
}

export interface LoginResponse {
  token: string;
  user: User;
}

export interface ApiResponse<T = unknown> {
  ok: boolean;
  data?: T;
  error?: string;
}

export async function apiLogin(payload: LoginRequest): Promise<ApiResponse<LoginResponse>> {
  return request("/auth/login", { method: "POST", body: payload });
}

export async function apiRefreshToken(refreshToken: string): Promise<ApiResponse<LoginResponse>> {
  return request("/auth/refresh", { method: "POST", body: { refresh_token: refreshToken } });
}

export async function apiCreateApiKey(
  name: string,
  scopes: string[],
  token: string
): Promise<ApiResponse<{ api_key: string; name: string; scopes: string[] }>> {
  return request("/auth/api-keys", {
    method: "POST",
    body: { name, scopes },
    headers: { Authorization: `Bearer ${token}` },
  });
}

export async function apiListApiKeys(token: string): Promise<ApiResponse<Array<{ id: string; name: string; last_used_at?: string }>>> {
  return request("/auth/api-keys", {
    method: "GET",
    headers: { Authorization: `Bearer ${token}` },
  });
}

export async function apiDeleteApiKey(id: string, token: string): Promise<ApiResponse<{ deleted: boolean }>> {
  return request(`/auth/api-keys/${id}`, {
    method: "DELETE",
    headers: { Authorization: `Bearer ${token}` },
  });
}

export async function apiGithubOAuthUrl(state: string): Promise<ApiResponse<{ url: string }>> {
  return request("/auth/oauth/github", { method: "POST", body: { state } });
}

export async function apiGitlabOAuthUrl(state: string): Promise<ApiResponse<{ url: string }>> {
  return request("/auth/oauth/gitlab", { method: "POST", body: { state } });
}

// ============================================================================
// Repositories
// ============================================================================

export interface Repository {
  id: string;
  org_id: string;
  installation_id: string;
  repo_owner: string;
  repo_name: string;
  platform: string;
  auto_review: boolean;
  review_profile: string;
  config_source: string;
  created_at: string;
  updated_at: string;
}

export async function apiListRepos(orgId?: string): Promise<ApiResponse<Repository[]>> {
  const qs = orgId ? `?org_id=${orgId}` : "";
  return request(`/repos${qs}`, { method: "GET" });
}

export async function apiCreateRepo(payload: {
  org_id: string;
  installation_id: string;
  repo_owner: string;
  repo_name: string;
  platform?: string;
  auto_review?: boolean;
  review_profile?: string;
  config_source?: string;
}): Promise<ApiResponse<Repository>> {
  return request("/repos", { method: "POST", body: payload });
}

export async function apiGetRepoSettings(id: string): Promise<ApiResponse<Repository>> {
  return request(`/repos/${id}/settings`, { method: "GET" });
}

export async function apiUpdateRepoSettings(
  id: string,
  payload: Record<string, unknown>
): Promise<ApiResponse<Repository>> {
  return request(`/repos/${id}/settings`, { method: "POST", body: payload });
}

// ============================================================================
// Pull Requests
// ============================================================================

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
  status: string;
  mergeable?: boolean | null;
  ci_status?: string | null;
  review_verdict?: string | null;
  created_at: string;
  updated_at: string;
  merged_at?: string | null;
}

export async function apiListPrs(params?: { repo_id?: string; status?: string }): Promise<ApiResponse<PullRequest[]>> {
  const qs = new URLSearchParams();
  if (params?.repo_id) qs.set("repo_id", params.repo_id);
  if (params?.status) qs.set("status", params.status);
  return request(`/prs${qs.toString() ? `?${qs.toString()}` : ""}`, { method: "GET" });
}

export async function apiCreatePr(payload: {
  repo_id: string;
  platform_pr_number: number;
  title: string;
  description?: string;
  author_login: string;
  author_avatar_url?: string;
  base_branch: string;
  head_branch: string;
  head_sha: string;
}): Promise<ApiResponse<PullRequest>> {
  return request("/prs", { method: "POST", body: payload });
}

export async function apiGetPr(id: string): Promise<ApiResponse<PullRequest>> {
  return request(`/prs/${id}`, { method: "GET" });
}

export async function apiUpdatePr(id: string, payload: Record<string, unknown>): Promise<ApiResponse<PullRequest>> {
  return request(`/prs/${id}`, { method: "PUT", body: payload });
}

// ============================================================================
// Reviews
// ============================================================================

export interface Review {
  id: string;
  pr_id: string;
  reviewer_type: string;
  source: string;
  summary?: string | null;
  walkthrough_html?: string | null;
  sequence_diagram?: string | null;
  verdict?: string | null;
  created_at: string;
}

export async function apiListReviews(prId?: string): Promise<ApiResponse<Review[]>> {
  const qs = prId ? `?pr_id=${prId}` : "";
  return request(`/reviews${qs}`, { method: "GET" });
}

export async function apiCreateReview(payload: {
  pr_id: string;
  reviewer_type: string;
  source: string;
  summary?: string;
  walkthrough_html?: string;
  sequence_diagram?: string;
  verdict?: string;
}): Promise<ApiResponse<Review>> {
  return request("/reviews", { method: "POST", body: payload });
}

export async function apiUpdateReview(id: string, payload: Record<string, unknown>): Promise<ApiResponse<Review>> {
  return request(`/reviews/${id}`, { method: "PUT", body: payload });
}

// ============================================================================
// Findings
// ============================================================================

export interface Finding {
  id: string;
  review_id: string;
  file_path: string;
  line_start: number;
  line_end: number;
  severity: string;
  category: string;
  message: string;
  suggestion_code?: string | null;
  status: string;
  ai_fix_applied: boolean;
  created_at: string;
}

export async function apiListFindings(reviewId?: string): Promise<ApiResponse<Finding[]>> {
  const qs = reviewId ? `?review_id=${reviewId}` : "";
  return request(`/findings${qs}`, { method: "GET" });
}

export async function apiUpdateFinding(id: string, payload: Record<string, unknown>): Promise<ApiResponse<Finding>> {
  return request(`/findings/${id}`, { method: "PUT", body: payload });
}

// ============================================================================
// Triage
// ============================================================================

export interface TriageItem {
  id: string;
  pr_id: string;
  priority_score: number;
  value_score: number;
  risk_score: number;
  effort_score: number;
  overlap_flag: boolean;
  staleness_flag: boolean;
  skip_bot_comments: boolean;
  suggested_reviewer_id?: string | null;
  column: string;
  created_at: string;
  updated_at: string;
}

export async function apiListTriage(params?: { pr_id?: string }): Promise<ApiResponse<TriageItem[]>> {
  const qs = params?.pr_id ? `?pr_id=${params.pr_id}` : "";
  return request(`/triage${qs}`, { method: "GET" });
}

export async function apiCreateTriageItem(payload: {
  pr_id: string;
  priority_score?: number;
  value_score?: number;
  risk_score?: number;
  effort_score?: number;
  overlap_flag?: boolean;
  staleness_flag?: boolean;
  skip_bot_comments?: boolean;
  suggested_reviewer_id?: string;
  column?: string;
}): Promise<ApiResponse<TriageItem>> {
  return request("/triage", { method: "POST", body: payload });
}

export async function apiUpdateTriageItem(id: string, payload: Record<string, unknown>): Promise<ApiResponse<TriageItem>> {
  return request(`/triage/${id}`, { method: "PUT", body: payload });
}

export interface DashboardMetrics {
  open_prs: number;
  reviews_pending: number;
  findings_open: number;
  findings_resolved: number;
  findings_dismissed: number;
  merge_rate: string;
  total_prs: number;
  merged_prs: number;
  ide_reviews: number;
  cli_reviews: number;
  web_reviews: number;
}

export async function apiGetDashboardMetrics(): Promise<ApiResponse<DashboardMetrics>> {
  return request("/dashboard/metrics", { method: "GET" });
}

// ============================================================================
// Integrations
// ============================================================================

export interface Integration {
  id: string;
  org_id: string;
  repo_id?: string | null;
  platform: string;
  webhook_url: string;
  channel: string;
  status: string;
  notify_on_review: boolean;
  notify_on_finding: boolean;
  notify_on_ci_failure: boolean;
  last_test_at?: string | null;
  created_at: string;
  updated_at: string;
}

export async function apiListIntegrations(orgId?: string): Promise<ApiResponse<Integration[]>> {
  const qs = orgId ? `?org_id=${orgId}` : "";
  return request(`/integrations${qs}`, { method: "GET" });
}

export async function apiCreateIntegration(payload: Record<string, unknown>): Promise<ApiResponse<Integration>> {
  return request("/integrations", { method: "POST", body: payload });
}

export async function apiGetIntegration(id: string): Promise<ApiResponse<Integration>> {
  return request(`/integrations/${id}`, { method: "GET" });
}

export async function apiUpdateIntegration(id: string, payload: Record<string, unknown>): Promise<ApiResponse<Integration>> {
  return request(`/integrations/${id}`, { method: "PUT", body: payload });
}

export async function apiDeleteIntegration(id: string): Promise<ApiResponse<{ deleted: boolean }>> {
  return request(`/integrations/${id}`, { method: "DELETE" });
}

// ============================================================================
// Labelers
// ============================================================================

export interface Labeler {
  id: string;
  org_id: string;
  repo_id?: string | null;
  name: string;
  color: string;
  auto_apply: boolean;
  enabled: boolean;
  rules: unknown;
  created_at: string;
  updated_at: string;
}

export async function apiListLabelers(orgId?: string): Promise<ApiResponse<Labeler[]>> {
  const qs = orgId ? `?org_id=${orgId}` : "";
  return request(`/labelers${qs}`, { method: "GET" });
}

export async function apiCreateLabeler(payload: Record<string, unknown>): Promise<ApiResponse<Labeler>> {
  return request("/labelers", { method: "POST", body: payload });
}

export async function apiGetLabeler(id: string): Promise<ApiResponse<Labeler>> {
  return request(`/labelers/${id}`, { method: "GET" });
}

export async function apiUpdateLabeler(id: string, payload: Record<string, unknown>): Promise<ApiResponse<Labeler>> {
  return request(`/labelers/${id}`, { method: "PUT", body: payload });
}

export async function apiDeleteLabeler(id: string): Promise<ApiResponse<{ deleted: boolean }>> {
  return request(`/labelers/${id}`, { method: "DELETE" });
}

// ============================================================================
// MCP Servers
// ============================================================================

export interface MCPServer {
  id: string;
  org_id: string;
  name: string;
  description?: string | null;
  transport: string;
  command?: string | null;
  args?: string[] | null;
  url?: string | null;
  env: unknown;
  is_enabled: boolean;
  status: string;
  last_connected_at?: string | null;
  created_at: string;
  updated_at: string;
}

export async function apiListMcpServers(orgId?: string): Promise<ApiResponse<MCPServer[]>> {
  const qs = orgId ? `?org_id=${orgId}` : "";
  return request(`/mcp-servers${qs}`, { method: "GET" });
}

export async function apiCreateMcpServer(payload: Record<string, unknown>): Promise<ApiResponse<MCPServer>> {
  return request("/mcp-servers", { method: "POST", body: payload });
}

export async function apiGetMcpServer(id: string): Promise<ApiResponse<MCPServer>> {
  return request(`/mcp-servers/${id}`, { method: "GET" });
}

export async function apiUpdateMcpServer(id: string, payload: Record<string, unknown>): Promise<ApiResponse<MCPServer>> {
  return request(`/mcp-servers/${id}`, { method: "PUT", body: payload });
}

export async function apiDeleteMcpServer(id: string): Promise<ApiResponse<{ deleted: boolean }>> {
  return request(`/mcp-servers/${id}`, { method: "DELETE" });
}

export async function apiToggleMcpServer(id: string): Promise<ApiResponse<MCPServer>> {
  return request(`/mcp-servers/${id}/toggle`, { method: "POST" });
}

// ============================================================================
// Post Merge Actions
// ============================================================================

export interface PostMergeAction {
  id: string;
  org_id: string;
  repo_id?: string | null;
  name: string;
  type: string;
  enabled: boolean;
  config: unknown;
  created_at: string;
  updated_at: string;
}

export async function apiListPostMergeActions(orgId?: string): Promise<ApiResponse<PostMergeAction[]>> {
  const qs = orgId ? `?org_id=${orgId}` : "";
  return request(`/post-merge-actions${qs}`, { method: "GET" });
}

export async function apiCreatePostMergeAction(payload: Record<string, unknown>): Promise<ApiResponse<PostMergeAction>> {
  return request("/post-merge-actions", { method: "POST", body: payload });
}

export async function apiGetPostMergeAction(id: string): Promise<ApiResponse<PostMergeAction>> {
  return request(`/post-merge-actions/${id}`, { method: "GET" });
}

export async function apiUpdatePostMergeAction(id: string, payload: Record<string, unknown>): Promise<ApiResponse<PostMergeAction>> {
  return request(`/post-merge-actions/${id}`, { method: "PUT", body: payload });
}

export async function apiDeletePostMergeAction(id: string): Promise<ApiResponse<{ deleted: boolean }>> {
  return request(`/post-merge-actions/${id}`, { method: "DELETE" });
}

// ============================================================================
// Webhooks
// ============================================================================

export async function apiGithubWebhook(payload: unknown, signature: string): Promise<Response> {
  return fetch(`${API_BASE}/webhooks/github`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Hub-Signature-256": signature,
    },
    body: JSON.stringify(payload),
  });
}

// ============================================================================
// User type
// ============================================================================

export interface User {
  id: string;
  email: string;
  name?: string | null;
  avatar_url?: string | null;
  github_id?: string | null;
  role: string;
  created_at: string;
  updated_at: string;
}
