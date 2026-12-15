"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

/* ------------------------------------------------------------------ */
/* Mock data (stand-in for an API layer)                              */
/* ------------------------------------------------------------------ */

type Finding = {
  id: string;
  file: string;
  line: number;
  severity: "high" | "medium" | "low";
  status: "open" | "resolved" | "dismissed";
  title: string;
  body: string;
  suggestion?: string;
};

const FINDINGS: Finding[] = [
  {
    id: "f-1",
    file: "src/auth/oauth.ts",
    line: 42,
    severity: "high",
    status: "open",
    title: "Unvalidated return URL",
    body:
      "The return URL is not validated before redirect, allowing an open redirect to external domains.",
    suggestion:
      'const allowed = new URL(returnUrl).origin;\nif (!ALLOWED_ORIGINS.includes(allowed)) {\n  return redirect("/");\n}',
  },
  {
    id: "f-2",
    file: "src/auth/oauth.ts",
    line: 58,
    severity: "medium",
    status: "open",
    title: "Missing state parameter validation",
    body:
      "OAuth state parameter is not validated against the session, enabling CSRF on the authorization flow.",
    suggestion:
      "if (state !== session.oauthState) {\n  return redirect(\"/login?error=invalid_state\");\n}",
  },
  {
    id: "f-3",
    file: "src/components/Header.tsx",
    line: 12,
    severity: "low",
    status: "resolved",
    title: "Unused import",
    body: "The `useEffect` import is unused and should be removed.",
  },
  {
    id: "f-4",
    file: "src/routes/protected.ts",
    line: 7,
    severity: "high",
    status: "open",
    title: "Missing authentication guard",
    body:
      "Route does not verify the user session before rendering protected content.",
    suggestion:
      "if (!userSession) {\n  return redirect(\"/login\");\n}\nreturn <Outlet />;",
  },
  {
    id: "f-5",
    file: "src/utils/logger.ts",
    line: 3,
    severity: "low",
    status: "dismissed",
    title: "Console.log in production code",
    body: "A console.log statement was left in the logger utility.",
  },
];

type WalkthroughStep = {
  id: string;
  title: string;
  body: string;
  code?: string;
};

const WALKTHROUGH_STEPS: WalkthroughStep[] = [
  {
    id: "w-1",
    title: "OAuth callback receives authorization code",
    body:
      "The /auth/callback endpoint exchanges the short-lived authorization code for an access token.",
    code: "app.post('/auth/callback', async (req, res) => {\n  const { code } = req.query;\n  const token = await exchangeCode(code);\n  res.redirect(`/dashboard?token=${token}`);\n});",
  },
  {
    id: "w-2",
    title: "Return URL is read from the request",
    body:
      "The `return_to` parameter is taken directly from the query string without validation.",
    code: "const returnUrl = req.query.return_to;\nres.redirect(returnUrl); // ← open redirect",
  },
  {
    id: "w-3",
    title: "Fix: validate against allow-list",
    body:
      "Before redirecting, verify the origin of `return_to` against `ALLOWED_ORIGINS`.",
    code: "const allowed = new URL(returnUrl).origin;\nif (!ALLOWED_ORIGINS.includes(allowed)) {\n  return redirect('/');\n}",
  },
];

type SequenceNode = {
  id: string;
  label: string;
};

type SequenceEdge = {
  from: string;
  to: string;
  label: string;
  type: "request" | "response" | "error";
};

const SEQUENCE_NODES: SequenceNode[] = [
  { id: "browser", label: "Browser" },
  { id: "app", label: "PullWise App" },
  { id: "oauth", label: "OAuth Provider" },
  { id: "db", label: "Session Store" },
];

const SEQUENCE_EDGES: SequenceEdge[] = [
  { from: "browser", to: "app", label: "GET /login?return_to=evil.com", type: "request" },
  { from: "app", to: "oauth", label: "Redirect to authorize", type: "request" },
  { from: "oauth", to: "browser", label: "Auth code + return_to", type: "response" },
  { from: "browser", to: "app", label: "GET /auth/callback?code=xxx&return_to=evil.com", type: "request" },
  { from: "app", to: "db", label: "Look up session", type: "request" },
  { from: "db", to: "app", label: "Session data", type: "response" },
  { from: "app", to: "browser", label: "Redirect to evil.com ← BUG", type: "response" },
];

/* ------------------------------------------------------------------ */
/* Walkthrough component                                              */
/* ------------------------------------------------------------------ */

function Walkthrough() {
  const [expanded, setExpanded] = useState(false);
  const [stepExpanded, setStepExpanded] = useState<string | null>(null);

  return (
    <div className="card">
      <div className="flex items-center justify-between mb-4">
        <div>
          <h2 className="text-lg font-bold text-text">Walkthrough</h2>
          <p className="text-xs text-text-muted mt-1">
            Step-by-step explanation of the review findings.
          </p>
        </div>
        <button
          onClick={() => setExpanded(!expanded)}
          className="btn btn-ghost btn-sm text-text-muted hover:text-text flex items-center gap-1"
        >
          {expanded ? "Collapse" : "Expand"}{" "}
          <svg
            className="w-4 h-4"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={2}
              d={expanded ? "M19 9l-7 7-7-7" : "M5 15l7-7 7 7"}
            />
          </svg>
        </button>
      </div>
      {expanded && (
        <div className="space-y-3 animate-in fade-in slide-in-from-left-4 duration-300">
          {WALKTHROUGH_STEPS.map((step) => (
            <div
              key={step.id}
              className={`border-l-2 pl-4 py-2 ${
                stepExpanded === step.id
                  ? "border-l-accent bg-surface-elevated/30"
                  : "border-l-border/50"
              }`}
            >
              <button
                onClick={() =>
                  setStepExpanded(stepExpanded === step.id ? null : step.id)
                }
                className="flex w-full items-center gap-2 text-sm font-medium text-text hover:text-accent transition-colors"
              >
                <span className="w-6 h-6 rounded-full border border-border flex items-center justify-center text-xs text-text-muted">
                  {WALKTHROUGH_STEPS.indexOf(step) + 1}
                </span>
                <span>{step.title}</span>
                <svg
                  className={`w-4 h-4 ml-auto transition-transform ${
                    stepExpanded === step.id ? "rotate-180" : ""
                  }`}
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M19 9l-7 7-7-7"
                  />
                </svg>
              </button>
              {stepExpanded === step.id && (
                <div className="ml-10 mt-2 p-3 rounded-md bg-surface-elevated border border-border/50">
                  <p className="text-sm text-text mb-2">{step.body}</p>
                  {step.code && (
                    <div className="font-mono text-xs text-text-muted bg-surface rounded-md p-2 overflow-x-auto mb-2">
                      {step.code}
                    </div>
                  )}
                  <button
                    className="btn btn-ghost btn-sm text-accent hover:text-accent/90"
                  >
                    Apply fix
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Sequence diagram (SVG)                                             */
/* ------------------------------------------------------------------ */

function SequenceDiagram() {
  const width = 700;
  const height = 200;
  const nodeX = 140;
  const nodeY = 40;
  const lineHeight = 22;

  return (
    <div className="card">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-lg font-bold text-text">Review flow</h2>
      </div>
      <svg width={width} height={height} className="block text-text-muted" style={{ fontSize: 12 }}>
        {/* Nodes */}
        {SEQUENCE_NODES.map((node, i) => {
          const x = 60 + i * nodeX;
          return (
            <g key={node.id}>
              <rect x={x - 60} y={nodeY - 10} width={120} height={20} fill="none" stroke="currentColor" strokeWidth={1} rx={4} />
              <text x={x} y={nodeY + 5} textAnchor="middle" fill="currentColor" fontWeight="600">{node.label}</text>
            </g>
          );
        })}
        {/* Edges */}
        {SEQUENCE_EDGES.map((edge, i) => {
          const fromIdx = SEQUENCE_NODES.findIndex((n) => n.id === edge.from);
          const toIdx = SEQUENCE_NODES.findIndex((n) => n.id === edge.to);
          const fromX = 60 + fromIdx * nodeX;
          const toX = 60 + toIdx * nodeX;
          const y = nodeY + 30 + i * lineHeight;
          const color = edge.type === "error" ? "#FF570A" : edge.type === "request" ? "#687FF5" : "#25E2A8";
          return (
            <g key={`edge-${i}`}>
              <line x1={fromX + 60} y1={y} x2={toX - 60} y2={y} stroke={color} strokeWidth={1} markerEnd="url(#arrowhead)" />
              <text x={(fromX + toX) / 2} y={y - 6} textAnchor="middle" fill="currentColor" fontSize={10}>{edge.label}</text>
            </g>
          );
        })}
        <defs>
          <marker id="arrowhead" markerWidth={10} markerHeight={7} refX={0} refY={3.5} orient="auto">
            <polygon points="0 0, 10 3.5, 0 7" fill="currentColor" />
          </marker>
        </defs>
      </svg>
      <div className="mt-4 flex flex-wrap gap-2">
        <span className="flex items-center gap-1 text-xs">
          <span className="w-3 h-3 rounded-full" style={{ backgroundColor: "#687FF5" }} /> Request
        </span>
        <span className="flex items-center gap-1 text-xs">
          <span className="w-3 h-3 rounded-full" style={{ backgroundColor: "#25E2A8" }} /> Response
        </span>
        <span className="flex items-center gap-1 text-xs">
          <span className="w-3 h-3 rounded-full" style={{ backgroundColor: "#FF570A" }} /> Error / Bug
        </span>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Findings list                                                      */
/* ------------------------------------------------------------------ */

function FindingsList({ findings }: { findings: Finding[] }) {
  return (
    <div className="card">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-lg font-bold text-text">Review findings</h2>
        <span className="text-xs font-medium text-accent">5 findings</span>
      </div>
      <div className="space-y-2">
        {findings.map((f) => (
          <div
            key={f.id}
            className={`finding-card ${
              f.severity === "high"
                ? "finding-card-high"
                : f.severity === "medium"
                  ? "finding-card-medium"
                  : "finding-card-low"
            }`}
          >
            <div className="flex items-start justify-between gap-3">
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2 mb-1">
                  <span className={`badge ${f.severity === "high" ? "badge-fail" : f.severity === "medium" ? "badge-p2" : "badge-p3"}`}>
                    {f.severity}
                  </span>
                  <span className={`badge ${f.status === "open" ? "badge-pending" : f.status === "resolved" ? "badge-pass" : "badge-running"}`}>
                    {f.status}
                  </span>
                </div>
                <h3 className="text-sm font-medium text-text mb-1">{f.title}</h3>
                <p className="text-xs text-text-muted leading-tight">{f.body}</p>
                <div className="mt-2 flex items-center gap-1 text-[10px] font-medium text-text-muted">
                  <span>{f.file}</span>
                  <span className="text-accent">:{f.line}</span>
                </div>
              </div>
              {f.suggestion && (
                <button className="btn btn-ghost btn-sm text-accent hover:text-accent/90">
                  Fix with AI
                </button>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Main PR overview                                                     */
/* ------------------------------------------------------------------ */

export default function PROverview() {
  const prNumber = "1";
  const org = "acme";
  const repo = "demo-repo";

  const openFindings = FINDINGS.filter((f) => f.status === "open");
  const resolvedFindings = FINDINGS.filter((f) => f.status === "resolved");
  const dismissedFindings = FINDINGS.filter((f) => f.status === "dismissed");

  const verdict = openFindings.some((f) => f.severity === "high")
    ? "fail"
    : openFindings.length > 0
      ? "pending"
      : "pass";

  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-6xl mx-auto">
        {/* Header */}
        <div className="flex items-start justify-between mb-8">
          <div>
            <Link href="/" className="inline-flex items-center gap-2 text-text-muted hover:text-text mb-4">
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 19l-7-7 7-7" />
              </svg>
              Back to dashboard
            </Link>
            <div className="flex items-center gap-1 mb-2">
              <span className="text-xs font-medium text-text-muted uppercase tracking-wider">{org}</span>
              <span className="w-1 h-1 rounded-full bg-text-muted mx-1" />
              <span className="text-xs font-medium text-text-muted uppercase tracking-wider">{repo}</span>
              <span className="w-1 h-1 rounded-full bg-text-muted mx-1" />
              <span className="text-xs font-medium text-text-muted uppercase tracking-wider">PR #{prNumber}</span>
            </div>
            <h1 className="text-4xl font-bold text-text">Review #1</h1>
            <p className="text-text-muted mt-2">OAuth callback open redirect vulnerability</p>
          </div>
          <div className="flex items-center gap-3">
            <span
              className={`px-3 py-1.5 rounded-md text-xs font-medium border ${
                verdict === "pass"
                  ? "bg-[rgba(37,226,168,0.1)] text-[#25E2A8] border-[rgba(37,226,168,0.3)]"
                  : verdict === "fail"
                    ? "bg-[rgba(255,87,10,0.1)] text-[#FF570A] border-[rgba(255,87,10,0.3)]"
                    : "bg-[rgba(245,158,11,0.1)] text-[#f59e0b] border-[rgba(245,158,11,0.3)]"
              }`}
            >
              {verdict === "pass" ? "Passed" : verdict === "fail" ? "Needs work" : "Pending"}
            </span>
            <button className="btn btn-primary btn-sm">
              Request re-review
            </button>
          </div>
        </div>

        {/* Stats row */}
        <div className="grid md:grid-cols-4 gap-4 mb-8">
          <div className="card p-4">
            <p className="text-xs text-text-muted mb-1">Total findings</p>
            <p className="text-3xl font-bold text-text">{FINDINGS.length}</p>
          </div>
          <div className="card p-4">
            <p className="text-xs text-text-muted mb-1">Open</p>
            <p className="text-3xl font-bold text-text">{openFindings.length}</p>
          </div>
          <div className="card p-4">
            <p className="text-xs text-text-muted mb-1">Resolved</p>
            <p className="text-3xl font-bold text-text">{resolvedFindings.length}</p>
          </div>
          <div className="card p-4">
            <p className="text-xs text-text-muted mb-1">Dismissed</p>
            <p className="text-3xl font-bold text-text">{dismissedFindings.length}</p>
          </div>
        </div>

        {/* Main content */}
        <div className="grid lg:grid-cols-3 gap-6">
          {/* Left: Walkthrough */}
          <div className="lg:col-span-2">
            <Walkthrough />
          </div>
          {/* Right: Sequence diagram */}
          <div className="lg:col-span-1">
            <SequenceDiagram />
          </div>
        </div>

        {/* Findings */}
        <div className="mt-8">
          <FindingsList findings={FINDINGS} />
        </div>
      </div>
    </div>
  );
}
