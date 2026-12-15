/**
 * CodeMend API client library.
 *
 * Typed fetch functions for every FastAPI backend endpoint used by the
 * white-theme Next.js pages:
 *   - repositories        POST/GET /repositories(local), GET /repositories/{id},
 *                          GET /repositories/{id}/discovery
 *   - scans               POST /repositories/{id}/scans, GET /scans/{id},
 *                          GET /scans/{id}/scanner-executions
 *   - findings            GET /repositories/{id}/findings, GET /findings/{id}
 *   - repair tasks        POST /findings/{id}/repair-tasks,
 *                          GET /repair-tasks/{id}, POST /repair-tasks/{id}/execute,
 *                          GET /repair-tasks/{id}/attempts
 *   - repair attempts     GET /repair-attempts/{id}/diff|/verification,
 *                          POST /repair-attempts/{id}/discard|/accept
 *   - workspace           /workspace/{id}/tree|/file, /workspace/{id}/terminal/{action},
 *                          /workspace/security/challenge-catalog
 *   - health              /health/live, /health/ready
 *
 * Configure the backend base URL with the NEXT_PUBLIC_API_BASE_URL env var.
 * It defaults to http://localhost:8000. Only NEXT_PUBLIC_* variables are
 * readable in the browser, so the value must be exposed there.
 */

const DEFAULT_BASE_URL = "http://localhost:8000";

/** Resolve the FastAPI base URL from env (strips a trailing slash). */
export function getApiBaseUrl(): string {
  const raw =
    typeof process !== "undefined" && process.env
      ? (process.env.NEXT_PUBLIC_API_BASE_URL as string | undefined)
      : undefined;
  return (raw ?? DEFAULT_BASE_URL).replace(/\/+$/, "");
}

/** Error thrown by the API client on non-ok responses. */
export class ApiError extends Error {
  readonly status: number;
  readonly body: unknown;

  constructor(status: number, body: unknown, message?: string) {
    super(message ?? `API request failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

/**
 * Low-level typed fetch wrapper.
 * - Joins `path` against the configured base URL.
 * - Sends/accepts JSON by default.
 * - Throws ApiError on non-ok responses, including the parsed body.
 */
type ApiFetchInit = Omit<RequestInit, "body"> & {
  body?: unknown;
  headers?: HeadersInit;
};

async function apiFetch<T>(path: string, init: ApiFetchInit = {}): Promise<T> {
  const base = getApiBaseUrl();
  const url = `${base}${path.startsWith("/") ? "" : "/"}${path}`;

  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");

  const rawBody = init.body;
  const isMultipart = rawBody instanceof FormData;
  const isUrlEncoded = rawBody instanceof URLSearchParams;
  let body: BodyInit | undefined;
  if (rawBody !== undefined && rawBody !== null && !isMultipart && !isUrlEncoded) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(rawBody);
  } else if (isMultipart || isUrlEncoded) {
    body = rawBody as BodyInit;
  }

  const res = await fetch(url, { ...init, headers, body } as RequestInit);

  const contentType = res.headers.get("content-type") ?? "";
  let data: unknown;
  if (contentType.includes("application/json")) {
    data = await res.json();
  } else {
    const text = await res.text();
    data = text ? { message: text } : undefined;
  }

  if (!res.ok) {
    const detail =
      data !== null &&
      typeof data === "object" &&
      "detail" in data
        ? (data as { detail?: unknown }).detail
        : data;
    throw new ApiError(
      res.status,
      data,
      typeof detail === "string" ? detail : `API request failed with status ${res.status}`
    );
  }

  return data as T;
}

/** Build a query string from an object of optional values. */
function toQueryString(
  params: Record<string, string | number | boolean | null | undefined>
): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null) continue;
    search.append(key, String(value));
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

// ---------------------------------------------------------------------------
// Response shape interfaces (matching FastAPI backend response models)
// ---------------------------------------------------------------------------

export interface Repository {
  id: string;
  provider: string;
  display_name: string;
  canonical_location: string;
  default_branch: string | null;
  status: string | null;
  organization_id: string | null;
}

export interface RepositoryResponse extends Repository {}

export interface RegisterLocalRepoRequest {
  path: string;
  display_name?: string | null;
  allowed_roots?: string[] | null;
  organization_id?: string | null;
}

export interface DiscoveryResponse {
  languages: string[];
  manifests: string[];
  test_dirs: string[];
  unsupported: string[];
  test_commands: string[];
}

export interface ScanResponse {
  id: string;
  repository_id: string;
  base_commit_sha: string;
  status: string;
  policy_digest: string | null;
}

export interface ScanRequest {
  base_commit_sha?: string | null;
  idempotency_key?: string | null;
}

export interface ScannerExecution {
  id: string;
  scanner: string;
  version: string | null;
  status: string;
  exit_code: number | null;
  duration: number | null;
  error: string | null;
}

export interface Finding {
  id: string;
  fingerprint: string;
  category: string;
  rule_id: string | null;
  title: string;
  description: string;
  severity: string;
  confidence: number | null;
  status: string;
  file_path: string;
  start_line: number | null;
  end_line: number | null;
  source_scanner: string | null;
  source_evidence?: unknown;
  scanner_version: string | null;
  commit_sha: string | null;
}

export interface ListFindingsParams {
  severity?: string | null;
  status?: string | null;
  category?: string | null;
  rule_id?: string | null;
  limit?: number;
  offset?: number;
}

export interface RepairTask {
  id: string;
  finding_id: string;
  status: string;
  current_stage: string;
  base_commit_sha: string;
  outcome_reason: string | null;
  attempt_cap: number;
}

export interface RepairTaskRequest {
  finding_id?: string | null;
  idempotency_key?: string | null;
}

export interface ExecuteRepairRequest {
  patch_diff?: string | null;
}

export interface RepairAttempt {
  id: string;
  attempt_number: number;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  result_summary: string | null;
}

export interface DiffResponse {
  attempt_id: string;
  diff: string;
  changed_files: string[];
  content_hash: string | null;
}

export interface VerificationCheck {
  id: string;
  check_type: string;
  command: string;
  status: string;
  exit_code: number | null;
  duration: number | null;
  required: boolean;
}

export interface WorkspaceFileEntry {
  path: string;
  size: number;
  kind: string;
}

export interface WorkspaceTreeResponse {
  repository_id: string;
  root_name: string;
  files: WorkspaceFileEntry[];
  truncated: boolean;
}

export interface WorkspaceFileReadResponse {
  path: string;
  content: string;
  bytes: number;
}

export interface WorkspaceFileWriteRequest {
  content: string;
  expected_content?: string | null;
}

export interface WorkspaceFileWriteResponse {
  saved: boolean;
  path: string;
  bytes: number;
}

export interface TerminalActionResponse {
  action: string;
  exit_code: number;
  stdout: string;
  stderr: string;
}

export interface Challenge {
  id: string;
  label: string;
  category: string;
  severity: string;
  description: string;
}

export interface ChallengeCatalogResponse {
  mode: string;
  note: string;
  challenges: Challenge[];
}

export interface Setting {
  id: string;
  label: string;
  description: string;
  category: 'general' | 'severity' | 'language' | 'notification';
  enabled: boolean;
}

export interface ListSettingsParams {
  category?: string | null;
}

export interface ToggleSettingRequest {
  enabled: boolean;
}

export interface HealthLiveResponse {
  status: "ok";
}

export interface HealthReadyResponse {
  status: "ready";
}

// ---------------------------------------------------------------------------
// Auth response shape interfaces (matching FastAPI backend response models)
// ---------------------------------------------------------------------------

export interface AuthUser {
  id: string;
  email: string;
  name: string | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  user: AuthUser;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface SignupRequest {
  name: string;
  email: string;
  password: string;
}

// ---------------------------------------------------------------------------
// Namespaced typed fetch functions
// ---------------------------------------------------------------------------

export const repositories = {
  registerLocalRepo(body: RegisterLocalRepoRequest): Promise<RepositoryResponse> {
    return apiFetch<RepositoryResponse>("/repositories/local", {
      method: "POST",
      body,
    });
  },

  listRepositories(): Promise<RepositoryResponse[]> {
    return apiFetch<RepositoryResponse[]>("/repositories");
  },

  getRepository(repositoryId: string): Promise<RepositoryResponse> {
    return apiFetch<RepositoryResponse>(`/repositories/${encodeURIComponent(repositoryId)}`);
  },

  discoverRepository(repositoryId: string): Promise<DiscoveryResponse> {
    return apiFetch<DiscoveryResponse>(
      `/repositories/${encodeURIComponent(repositoryId)}/discovery`
    );
  },
};

export const scans = {
  startScan(repositoryId: string, body?: ScanRequest): Promise<ScanResponse> {
    return apiFetch<ScanResponse>(
      `/repositories/${encodeURIComponent(repositoryId)}/scans`,
      { method: "POST", body }
    );
  },

  getScan(scanId: string): Promise<ScanResponse> {
    return apiFetch<ScanResponse>(`/scans/${encodeURIComponent(scanId)}`);
  },

  listScannerExecutions(scanId: string): Promise<ScannerExecution[]> {
    return apiFetch<ScannerExecution[]>(
      `/scans/${encodeURIComponent(scanId)}/scanner-executions`
    );
  },
};

export const findings = {
  listFindings(
    repositoryId: string,
    params: ListFindingsParams = {}
  ): Promise<Finding[]> {
    return apiFetch<Finding[]>(
      `/repositories/${encodeURIComponent(repositoryId)}/findings${toQueryString(params as Record<string, string | number | boolean | null | undefined>)}`
    );
  },

  getFinding(findingId: string): Promise<Finding> {
    return apiFetch<Finding>(`/findings/${encodeURIComponent(findingId)}`);
  },
};

export const repairTasks = {
  createRepairTask(
    findingId: string,
    body?: RepairTaskRequest
  ): Promise<{ id: string; finding_id: string; status: string }> {
    return apiFetch<{ id: string; finding_id: string; status: string }>(
      `/findings/${encodeURIComponent(findingId)}/repair-tasks`,
      { method: "POST", body }
    );
  },

  getRepairTask(taskId: string): Promise<RepairTask> {
    return apiFetch<RepairTask>(`/repair-tasks/${encodeURIComponent(taskId)}`);
  },

  executeRepairTask(
    taskId: string,
    body?: ExecuteRepairRequest
  ): Promise<unknown> {
    return apiFetch<unknown>(
      `/repair-tasks/${encodeURIComponent(taskId)}/execute`,
      { method: "POST", body }
    );
  },

  listAttempts(taskId: string): Promise<RepairAttempt[]> {
    return apiFetch<RepairAttempt[]>(
      `/repair-tasks/${encodeURIComponent(taskId)}/attempts`
    );
  },
};

export const repairAttempts = {
  getDiff(attemptId: string): Promise<DiffResponse> {
    return apiFetch<DiffResponse>(
      `/repair-attempts/${encodeURIComponent(attemptId)}/diff`
    );
  },

  getVerification(attemptId: string): Promise<VerificationCheck[]> {
    return apiFetch<VerificationCheck[]>(
      `/repair-attempts/${encodeURIComponent(attemptId)}/verification`
    );
  },

  discardAttempt(attemptId: string): Promise<{ status: string }> {
    return apiFetch<{ status: string }>(
      `/repair-attempts/${encodeURIComponent(attemptId)}/discard`,
      { method: "POST" }
    );
  },

  acceptAttempt(attemptId: string): Promise<{ status: string; attempt_id: string }> {
    return apiFetch<{ status: string; attempt_id: string }>(
      `/repair-attempts/${encodeURIComponent(attemptId)}/accept`,
      { method: "POST" }
    );
  },
};

export const workspace = {
  getTree(repositoryId: string): Promise<WorkspaceTreeResponse> {
    return apiFetch<WorkspaceTreeResponse>(
      `/workspace/${encodeURIComponent(repositoryId)}/tree`
    );
  },

  readFile(repositoryId: string, path: string): Promise<WorkspaceFileReadResponse> {
    return apiFetch<WorkspaceFileReadResponse>(
      `/workspace/${encodeURIComponent(repositoryId)}/file${toQueryString({ path })}`
    );
  },

  writeFile(
    repositoryId: string,
    path: string,
    body: WorkspaceFileWriteRequest
  ): Promise<WorkspaceFileWriteResponse> {
    return apiFetch<WorkspaceFileWriteResponse>(
      `/workspace/${encodeURIComponent(repositoryId)}/file${toQueryString({ path })}`,
      { method: "PUT", body }
    );
  },

  terminalAction(
    repositoryId: string,
    action: string
  ): Promise<TerminalActionResponse> {
    return apiFetch<TerminalActionResponse>(
      `/workspace/${encodeURIComponent(repositoryId)}/terminal/${encodeURIComponent(action)}`
    );
  },

  getChallengeCatalog(): Promise<ChallengeCatalogResponse> {
    return apiFetch<ChallengeCatalogResponse>("/workspace/security/challenge-catalog");
  },
};

export const settings = {
  listSettings(params: ListSettingsParams = {}): Promise<Setting[]> {
    return apiFetch<Setting[]>(
      `/settings${toQueryString(params as Record<string, string | number | boolean | null | undefined>)}`
    );
  },

  toggleSetting(settingId: string, body: ToggleSettingRequest): Promise<Setting> {
    return apiFetch<Setting>(`/settings/${encodeURIComponent(settingId)}`, {
      method: "PATCH",
      body,
    });
  },
};

export const health = {
  live(): Promise<HealthLiveResponse> {
    return apiFetch<HealthLiveResponse>("/health/live");
  },

  ready(): Promise<HealthReadyResponse> {
    return apiFetch<HealthReadyResponse>("/health/ready");
  },
};

export const auth = {
  login(body: LoginRequest): Promise<TokenResponse> {
    return apiFetch<TokenResponse>("/auth/login", {
      method: "POST",
      body,
    });
  },

  signup(body: SignupRequest): Promise<TokenResponse> {
    return apiFetch<TokenResponse>("/auth/signup", {
      method: "POST",
      body,
    });
  },
};
