"use client";

export type TriageColumn = "backlog" | "in_review" | "approved" | "merged" | "safe_to_close";

export interface User {
  id: string;
  name: string;
  avatar_url: string | null;
  role: string;
}

export interface PullRequest {
  id: string;
  number: number;
  title: string;
  author_login: string;
  author_avatar_url: string | null;
  base_branch: string;
  head_branch: string;
  ci_status: "passing" | "failing" | "pending" | "error" | "unknown" | "running";
  review_verdict: "approved" | "changes_requested" | "commented" | "pending";
  status: "open" | "closed" | "merged" | "draft";
  updated_at: string;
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
  suggested_reviewer_id: string | null;
  column: TriageColumn;
}

export const COLUMN_TITLES: Record<TriageColumn, string> = {
  backlog: "Backlog",
  in_review: "In review",
  approved: "Approved",
  merged: "Merged",
  safe_to_close: "Safe to close",
};

export const COLUMN_ORDER: TriageColumn[] = [
  "backlog",
  "in_review",
  "approved",
  "merged",
  "safe_to_close",
];

export function priorityBadgeClass(score: number): string {
  if (score >= 80) return "badge-p0";
  if (score >= 60) return "badge-p1";
  if (score >= 40) return "badge-p2";
  return "badge-p3";
}

export function priorityLabel(score: number): string {
  if (score >= 80) return "P0";
  if (score >= 60) return "P1";
  if (score >= 40) return "P2";
  return "P3";
}

export const users: User[] = [
  { id: "u-1", name: "Alice Rivera", avatar_url: null, role: "member" },
  { id: "u-2", name: "Bob Chen", avatar_url: null, role: "member" },
  { id: "u-3", name: "Carol Kim", avatar_url: null, role: "admin" },
  { id: "u-4", name: "Darius Boone", avatar_url: null, role: "member" },
];

export const pullRequests: PullRequest[] = [
  {
    id: "pr-1",
    number: 142,
    title: "Fix login redirect loop",
    author_login: "alice",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "fix/oauth-redirect",
    ci_status: "passing",
    review_verdict: "pending",
    status: "open",
    updated_at: "2026-12-01T10:00:00Z",
  },
  {
    id: "pr-2",
    number: 143,
    title: "Add dark mode toggle",
    author_login: "bob",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "feat/dark-mode",
    ci_status: "failing",
    review_verdict: "changes_requested",
    status: "open",
    updated_at: "2026-11-28T09:00:00Z",
  },
  {
    id: "pr-3",
    number: 144,
    title: "Update dependencies",
    author_login: "carol",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "deps/autumn",
    ci_status: "passing",
    review_verdict: "approved",
    status: "open",
    updated_at: "2026-12-02T11:00:00Z",
  },
  {
    id: "pr-4",
    number: 145,
    title: "Refactor auth middleware",
    author_login: "alice",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "refactor/auth-mw",
    ci_status: "pending",
    review_verdict: "commented",
    status: "open",
    updated_at: "2026-11-20T08:00:00Z",
  },
  {
    id: "pr-5",
    number: 146,
    title: "Add API rate limiting",
    author_login: "darius",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "feat/rate-limit",
    ci_status: "failing",
    review_verdict: "pending",
    status: "open",
    updated_at: "2026-11-15T07:00:00Z",
  },
  {
    id: "pr-6",
    number: 147,
    title: "Fix typo in README",
    author_login: "bob",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "docs/readme-typo",
    ci_status: "passing",
    review_verdict: "approved",
    status: "open",
    updated_at: "2026-12-04T12:00:00Z",
  },
  {
    id: "pr-7",
    number: 148,
    title: "Replace legacy toast component",
    author_login: "carol",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "refactor/toast",
    ci_status: "passing",
    review_verdict: "pending",
    status: "open",
    updated_at: "2026-11-10T10:00:00Z",
  },
  {
    id: "pr-8",
    number: 149,
    title: "Harden session cookie settings",
    author_login: "alice",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "security/session-cookies",
    ci_status: "passing",
    review_verdict: "changes_requested",
    status: "open",
    updated_at: "2026-11-05T09:00:00Z",
  },
  {
    id: "pr-9",
    number: 150,
    title: "Add e2e checkout tests",
    author_login: "bob",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "test/e2e-checkout",
    ci_status: "running",
    review_verdict: "pending",
    status: "open",
    updated_at: "2026-12-05T09:00:00Z",
  },
  {
    id: "pr-10",
    number: 151,
    title: "Bump Next.js to 16",
    author_login: "carol",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "upgrade/next-16",
    ci_status: "failing",
    review_verdict: "commented",
    status: "open",
    updated_at: "2026-10-20T08:00:00Z",
  },
  {
    id: "pr-11",
    number: 152,
    title: "Remove unused feature flags",
    author_login: "darius",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "cleanup/flags",
    ci_status: "passing",
    review_verdict: "approved",
    status: "merged",
    updated_at: "2026-11-30T10:00:00Z",
  },
  {
    id: "pr-12",
    number: 153,
    title: "Archive old release branches",
    author_login: "alice",
    author_avatar_url: null,
    base_branch: "main",
    head_branch: "chore/archive-branches",
    ci_status: "passing",
    review_verdict: "approved",
    status: "merged",
    updated_at: "2026-11-25T09:00:00Z",
  },
];

export const triageItems: TriageItem[] = [
  { id: "ti-1", pr_id: "pr-1", priority_score: 88, value_score: 82, risk_score: 70, effort_score: 35, overlap_flag: false, staleness_flag: false, skipBotComments: false, suggested_reviewer_id: "u-2", column: "backlog" },
  { id: "ti-2", pr_id: "pr-2", priority_score: 76, value_score: 60, risk_score: 65, effort_score: 55, overlap_flag: false, staleness_flag: false, skipBotComments: false, suggested_reviewer_id: "u-1", column: "in_review" },
  { id: "ti-3", pr_id: "pr-3", priority_score: 42, value_score: 50, risk_score: 20, effort_score: 20, overlap_flag: false, staleness_flag: false, skipBotComments: false, suggested_reviewer_id: "u-3", column: "approved" },
  { id: "ti-4", pr_id: "pr-4", priority_score: 64, value_score: 55, risk_score: 60, effort_score: 70, overlap_flag: true, staleness_flag: true, skipBotComments: false, suggested_reviewer_id: "u-4", column: "backlog" },
  { id: "ti-5", pr_id: "pr-5", priority_score: 92, value_score: 90, risk_score: 75, effort_score: 60, overlap_flag: false, staleness_flag: true, skipBotComments: false, suggested_reviewer_id: "u-1", column: "backlog" },
  { id: "ti-6", pr_id: "pr-6", priority_score: 18, value_score: 10, risk_score: 5, effort_score: 5, overlap_flag: false, staleness_flag: false, skipBotComments: false, suggested_reviewer_id: null, column: "approved" },
  { id: "ti-7", pr_id: "pr-7", priority_score: 55, value_score: 40, risk_score: 25, effort_score: 45, overlap_flag: true, staleness_flag: true, skipBotComments: false, suggested_reviewer_id: "u-3", column: "in_review" },
  { id: "ti-8", pr_id: "pr-8", priority_score: 81, value_score: 70, risk_score: 85, effort_score: 40, overlap_flag: false, staleness_flag: true, skipBotComments: false, suggested_reviewer_id: "u-2", column: "backlog" },
  { id: "ti-9", pr_id: "pr-9", priority_score: 70, value_score: 65, risk_score: 40, effort_score: 50, overlap_flag: false, staleness_flag: false, skipBotComments: false, suggested_reviewer_id: "u-4", column: "in_review" },
  { id: "ti-10", pr_id: "pr-10", priority_score: 35, value_score: 30, risk_score: 50, effort_score: 80, overlap_flag: true, staleness_flag: true, skipBotComments: false, suggested_reviewer_id: "u-3", column: "safe_to_close" },
  { id: "ti-11", pr_id: "pr-11", priority_score: 10, value_score: 15, risk_score: 5, effort_score: 10, overlap_flag: false, staleness_flag: false, skipBotComments: false, suggested_reviewer_id: null, column: "merged" },
  { id: "ti-12", pr_id: "pr-12", priority_score: 8, value_score: 10, risk_score: 2, effort_score: 5, overlap_flag: false, staleness_flag: false, skipBotComments: false, suggested_reviewer_id: null, column: "merged" },
];

export function findUser(id: string | null): User | undefined {
  if (!id) return undefined;
  return users.find((u) => u.id === id);
}

export function findPr(id: string): PullRequest | undefined {
  return pullRequests.find((p) => p.id === id);
}

export function initials(name: string): string {
  return name
    .split(" ")
    .map((part) => part[0])
    .join("")
    .toUpperCase()
    .slice(0, 2);
}
