export type RunStatus = "passed" | "failed" | "running" | "pending";
export type ScenarioStatus = "passed" | "failed" | "running";
export type EvidenceType = "video" | "screenshot" | "log";
export type EvidenceStatus = "passed" | "failed";

export interface LogLine {
  n: number;
  text: string;
  level: "info" | "warn" | "error";
}

export interface Evidence {
  id: string;
  type: EvidenceType;
  name: string;
  scenario: string;
  status: EvidenceStatus;
  size?: string;
  duration?: string;
  lines?: LogLine[];
}

export interface Scenario {
  id: string;
  name: string;
  status: ScenarioStatus;
  duration: string;
}

export interface VerifyRun {
  id: string;
  pr: string;
  repo: string;
  prNumber: number;
  status: RunStatus;
  commit: string;
  branch: string;
  startedAt: string;
  finishedAt?: string;
  duration?: string;
  scenarios: Scenario[];
  evidence: Evidence[];
}

const logLines = (start: number, lines: Array<{text: string; level: LogLine["level"]}>): LogLine[] =>
  lines.map((l, i) => ({ n: start + i, ...l }));

export const RUNS: VerifyRun[] = [
  {
    id: "run-101",
    pr: "Fix login redirect",
    repo: "acme/demo-repo",
    prNumber: 142,
    status: "passed",
    commit: "a1b2c3d",
    branch: "fix/login-redirect",
    startedAt: "2026-12-04T10:15:00Z",
    finishedAt: "2026-12-04T10:18:42Z",
    duration: "3m 42s",
    scenarios: [
      { id: "s1", name: "Checkout & build", status: "passed", duration: "1m 20s" },
      { id: "s2", name: "Unit tests", status: "passed", duration: "1m 05s" },
      { id: "s3", name: "Login redirect flow", status: "passed", duration: "45s" },
      { id: "s4", name: "E2E suite", status: "passed", duration: "1m 32s" },
    ],
    evidence: [
      {
        id: "ev-1",
        type: "video",
        name: "checkout-and-build.mp4",
        scenario: "Checkout & build",
        status: "passed",
        duration: "1m 20s",
      },
      {
        id: "ev-2",
        type: "screenshot",
        name: "login-redirect-flow.png",
        scenario: "Login redirect flow",
        status: "passed",
        size: "240 KB",
      },
      {
        id: "ev-3",
        type: "log",
        name: "e2e-tests.log",
        scenario: "E2E suite",
        status: "passed",
        lines: logLines(1, [
          { text: "[10:15:02] info  Running checkout on branch fix/login-redirect", level: "info" },
          { text: "[10:15:14] info  Dependencies installed (lockfile unchanged)", level: "info" },
          { text: "[10:16:01] info  Build succeeded — 0 errors, 2 warnings", level: "info" },
          { text: "[10:16:55] info  E2E suite: login redirect flow passed", level: "info" },
          { text: "[10:18:42] info  All scenarios passed", level: "info" },
        ]),
      },
    ],
  },
  {
    id: "run-102",
    pr: "Add dark mode",
    repo: "acme/demo-repo",
    prNumber: 143,
    status: "failed",
    commit: "e4f5g6h",
    branch: "feat/dark-mode",
    startedAt: "2026-12-04T11:02:00Z",
    finishedAt: "2026-12-04T11:06:10Z",
    duration: "4m 10s",
    scenarios: [
      { id: "s1", name: "Build & type-check", status: "passed", duration: "1m 10s" },
      { id: "s2", name: "Theme toggle", status: "failed", duration: "1m 05s" },
      { id: "s3", name: "WCAG contrast check", status: "failed", duration: "55s" },
      { id: "s4", name: "Theme persistence", status: "failed", duration: "2m 00s" },
    ],
    evidence: [
      {
        id: "ev-1",
        type: "video",
        name: "dark-mode-build.mp4",
        scenario: "Build & type-check",
        status: "passed",
        duration: "1m 10s",
      },
      {
        id: "ev-2",
        type: "screenshot",
        name: "dark-mode-toggle.png",
        scenario: "Theme toggle",
        status: "failed",
        size: "310 KB",
      },
      {
        id: "ev-3",
        type: "screenshot",
        name: "contrast-violations.png",
        scenario: "WCAG contrast check",
        status: "failed",
        size: "185 KB",
      },
      {
        id: "ev-4",
        type: "log",
        name: "playwright.log",
        scenario: "Theme persistence",
        status: "failed",
        lines: logLines(1, [
          { text: "[11:02:15] info  Navigating to https://demo.acme.test/login", level: "info" },
          { text: "[11:02:31] info  Toggled theme to dark", level: "info" },
          { text: "[11:02:44] error  Expected cookie theme=dark, received theme=light", level: "error" },
          { text: "[11:02:44] error  at Page.click (e2e/auth/persistence.spec.ts:42)", level: "error" },
          { text: "[11:02:45] info  Retry 1/3 after 1000ms", level: "info" },
          { text: "[11:02:46] error  Expected cookie theme=dark, received theme=light", level: "error" },
          { text: "[11:03:12] info  Screenshot saved: contrast-violations.png", level: "info" },
          { text: "[11:03:12] error  Contrast ratio 3.2:1 below 4.5:1 threshold on #text-primary", level: "error" },
          { text: "[11:05:50] error  Test failed: Theme persistence — 3 retries exhausted", level: "error" },
        ]),
      },
    ],
  },
  {
    id: "run-103",
    pr: "Refactor auth middleware",
    repo: "acme/demo-repo",
    prNumber: 144,
    status: "running",
    commit: "h8i9j0k",
    branch: "refactor/auth-middleware",
    startedAt: "2026-12-04T14:30:00Z",
    duration: "12m 30s (elapsed)",
    scenarios: [
      { id: "s1", name: "Unit tests", status: "passed", duration: "2m 15s" },
      { id: "s2", name: "Auth middleware contract", status: "passed", duration: "3m 40s" },
      { id: "s3", name: "Session renewal", status: "running", duration: "—" },
      { id: "s4", name: "Permission matrix", status: "running", duration: "—" },
    ],
    evidence: [
      {
        id: "ev-1",
        type: "video",
        name: "auth-refactor.mp4",
        scenario: "Session renewal",
        status: "passed",
        duration: "3m 40s",
      },
      {
        id: "ev-2",
        type: "log",
        name: "test-run.log",
        scenario: "Permission matrix",
        status: "passed",
        lines: logLines(1, [
          { text: "[14:30:00] info  Starting verify run for refactor/auth-middleware", level: "info" },
          { text: "[14:32:15] info  Unit tests passed (42/42)", level: "info" },
          { text: "[14:35:55] info  Auth middleware contract passed", level: "info" },
          { text: "[14:39:30] info  Session renewal scenario running", level: "info" },
          { text: "[14:42:30] info  Permission matrix scenario running", level: "info" },
        ]),
      },
    ],
  },
];

export function findRun(id: string): VerifyRun | undefined {
  return RUNS.find((r) => r.id === id);
}

export function findEvidence(runId: string, evidenceId: string): Evidence | undefined {
  const run = findRun(runId);
  return run?.evidence.find((e) => e.id === evidenceId);
}

export function runCounts() {
  return RUNS.reduce(
    (acc, r) => {
      acc.total += 1;
      acc[r.status] += 1;
      return acc;
    },
    { total: 0, passed: 0, failed: 0, running: 0, pending: 0 },
  );
}
