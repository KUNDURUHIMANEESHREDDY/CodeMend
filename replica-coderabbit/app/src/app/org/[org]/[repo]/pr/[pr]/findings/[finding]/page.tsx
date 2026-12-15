"use client";

import Link from "next/link";
import { useCallback, useState } from "react";

/* ------------------------------------------------------------------ */
/* Mock data (stand-in for an API layer)                              */
/* ------------------------------------------------------------------ */

type Finding = {
  id: string;
  pr: number;
  repo: string;
  org: string;
  file: string;
  line: number;
  severity: "high" | "medium" | "low";
  status: "open" | "resolved" | "dismissed";
  title: string;
  body: string;
  suggestion?: string;
  createdAt: string;
  author: string;
};

const FINDINGS: Record<string, Finding> = {
  "f-1": {
    id: "f-1",
    pr: 1,
    repo: "demo-repo",
    org: "acme",
    file: "src/auth/oauth.ts",
    line: 42,
    severity: "high",
    status: "open",
    title: "Unvalidated return URL",
    body:
      "The return URL is not validated before redirect, allowing an open redirect to external domains. An attacker can craft a malicious `return_to` parameter that redirects users to a phishing site after OAuth.",
    suggestion:
      "const allowed = new URL(returnUrl).origin;\nif (!ALLOWED_ORIGINS.includes(allowed)) {\n  return redirect(\"/\");\n}",
    createdAt: "2024-01-15T09:30:00Z",
    author: "PullWise AI",
  },
  "f-2": {
    id: "f-2",
    pr: 1,
    repo: "demo-repo",
    org: "acme",
    file: "src/auth/oauth.ts",
    line: 58,
    severity: "medium",
    status: "open",
    title: "Missing state parameter validation",
    body:
      "The OAuth state parameter is not validated against the session, enabling CSRF on the authorization flow.",
    suggestion:
      "if (state !== session.oauthState) {\n  return redirect(\"/login?error=invalid_state\");\n}",
    createdAt: "2024-01-15T09:30:00Z",
    author: "PullWise AI",
  },
  "f-3": {
    id: "f-3",
    pr: 1,
    repo: "demo-repo",
    org: "acme",
    file: "src/components/Header.tsx",
    line: 12,
    severity: "low",
    status: "resolved",
    title: "Unused import",
    body: "The `useEffect` import is unused and should be removed.",
    createdAt: "2024-01-14T14:20:00Z",
    author: "PullWise AI",
  },
};

type DiffHunk = {
  oldStart: number;
  oldLines: number;
  newStart: number;
  newLines: number;
  lines: DiffLine[];
};

type DiffLine = {
  type: "context" | "add" | "remove";
  content: string;
  oldNo?: number;
  newNo?: number;
};

const DIFF_HUNKS: DiffHunk[] = [
  {
    oldStart: 38,
    oldLines: 6,
    newStart: 38,
    newLines: 9,
    lines: [
      { type: "context", content: "  const returnUrl = req.query.return_to;" },
      {
        type: "context",
        content: "  // TODO: validate return URL",
      },
      {
        type: "remove",
        content: "-  res.redirect(returnUrl);",
        oldNo: 41,
      },
      {
        type: "add",
        content: "+  const allowed = new URL(returnUrl).origin;",
        newNo: 41,
      },
      {
        type: "add",
        content: "+  if (!ALLOWED_ORIGINS.includes(allowed)) {",
        newNo: 42,
      },
      {
        type: "add",
        content: "+    return redirect(\"/\");",
        newNo: 43,
      },
      {
        type: "add",
        content: "+  }",
        newNo: 44,
      },
      {
        type: "context",
        content: "  res.redirect(returnUrl);",
        oldNo: 42,
        newNo: 45,
      },
    ],
  },
];

/* ------------------------------------------------------------------ */
/* Status chip                                                        */
/* ------------------------------------------------------------------ */

function StatusChip({ status }: { status: Finding["status"] }) {
  const variants: Record<string, string> = {
    open: "badge-pending",
    resolved: "badge-pass",
    dismissed: "badge-fail",
  };
  return (
    <span className={`badge ${variants[status]}`}>
      {status}
    </span>
  );
}

/* ------------------------------------------------------------------ */
/* Severity chip                                                      */
/* ------------------------------------------------------------------ */

function SeverityChip({ severity }: { severity: Finding["severity"] }) {
  const variants: Record<string, string> = {
    high: "badge-fail",
    medium: "badge-p2",
    low: "badge-p3",
  };
  return (
    <span className={`badge ${variants[severity]}`}>
      {severity}
    </span>
  );
}

/* ------------------------------------------------------------------ */
/* Diff viewer                                                        */
/* ------------------------------------------------------------------ */

function DiffLineRow({ line }: { line: DiffLine }) {
  const getClass = (type: DiffLine["type"]) => {
    switch (type) {
      case "add":
        return "bg-[rgba(37,226,168,0.1)] text-[#25E2A8] border-l-2 border-l-[#25E2A8] pl-3";
      case "remove":
        return "bg-[rgba(255,87,10,0.1)] text-[#FF570A] border-l-2 border-l-[#FF570A] pl-3";
      default:
        return "text-text-muted";
    }
  };

  const prefix =
    line.type === "add"
      ? "+"
      : line.type === "remove"
        ? "-"
        : " ";

  return (
    <div
      className={`flex items-start gap-2 px-2 py-0.5 text-xs font-mono leading-relaxed ${getClass(line.type)}`}
    >
      <span className="w-4 text-text-muted">{prefix}</span>
      <span className="whitespace-pre break-words">{line.content}</span>
    </div>
  );
}

function DiffViewer({ finding }: { finding: Finding }) {
  return (
    <div className="card">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-lg font-bold text-text">Suggested diff</h2>
        <span className="badge badge-pending">Unified diff</span>
      </div>
      <div className="overflow-x-auto bg-surface-elevated rounded-md border border-border">
        <div className="p-4 font-mono text-xs">
          <div className="text-text-muted mb-2">
            a/{finding.file} b/{finding.file}
          </div>
          <div className="space-y-0.5">
            {DIFF_HUNKS.map((hunk, h) => (
              <div key={h} className="mb-2">
                <div className="text-[10px] text-text-muted mb-1">
                  @@ -{hunk.oldStart},{hunk.oldLines} +{hunk.newStart},{hunk.newLines} @@
                </div>
                {hunk.lines.map((line, l) => (
                  <DiffLineRow key={l} line={line} />
                ))}
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Actions                                                            */
/* ------------------------------------------------------------------ */

function Actions({ finding }: { finding: Finding }) {
  return (
    <div className="card">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-lg font-bold text-text">Actions</h2>
      </div>
      <div className="grid md:grid-cols-2 gap-3">
        <button className="btn btn-primary btn-sm">
          Fix with AI
        </button>
        <button className="btn btn-secondary btn-sm">
          Dismiss
        </button>
        {finding.status === "open" && (
          <button className="btn btn-secondary btn-sm">
            Resolve
          </button>
        )}
        {finding.status === "resolved" && (
          <button className="btn btn-secondary btn-sm">
            Reopen
          </button>
        )}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Main finding page                                                  */
/* ------------------------------------------------------------------ */

export default function FindingPage() {
  const finding = FINDINGS["f-1"];
  const [status, setStatus] = useState<Finding["status"]>("open");

  const handleStatusChange = useCallback((next: Finding["status"]) => {
    setStatus(next);
  }, []);

  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-6xl mx-auto">
        {/* Header */}
        <div className="flex items-start justify-between mb-8">
          <div>
            <Link href={`/org/${finding.org}/${finding.repo}/pr/${finding.pr}`} className="inline-flex items-center gap-2 text-text-muted hover:text-text mb-4">
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 19l-7-7 7-7" />
              </svg>
              Back to PR #{finding.pr}
            </Link>
            <div className="flex items-center gap-1 mb-2">
              <span className="text-xs font-medium text-text-muted uppercase tracking-wider">{finding.org}</span>
              <span className="w-1 h-1 rounded-full bg-text-muted mx-1" />
              <span className="text-xs font-medium text-text-muted uppercase tracking-wider">{finding.repo}</span>
              <span className="w-1 h-1 rounded-full bg-text-muted mx-1" />
              <span className="text-xs font-medium text-text-muted uppercase tracking-wider">PR #{finding.pr}</span>
            </div>
            <h1 className="text-4xl font-bold text-text">{finding.title}</h1>
            <p className="text-text-muted mt-2">{finding.file}:{finding.line}</p>
          </div>
          <div className="flex items-center gap-3">
            <StatusChip status={status} />
            <button
              onClick={() =>
                handleStatusChange(
                  status === "open" ? "resolved" : status === "resolved" ? "dismissed" : "open"
                )
              }
              className="btn btn-secondary btn-sm"
            >
              Change status
            </button>
          </div>
        </div>

        {/* Main content */}
        <div className="grid lg:grid-cols-3 gap-6">
          {/* Left: Body */}
          <div className="lg:col-span-2">
            <div className="card mb-6">
              <div className="flex items-start justify-between mb-4">
                <div>
                  <h2 className="text-lg font-bold text-text">Description</h2>
                  <p className="text-xs text-text-muted mt-1">
                    {finding.author} • {new Date(finding.createdAt).toLocaleDateString()}
                  </p>
                </div>
                <SeverityChip severity={finding.severity} />
              </div>
              <div className="prose-sm text-text/90 leading-relaxed">
                {finding.body.split("\n").map((p, i) => (
                  <p key={i} className="mb-4">
                    {p}
                  </p>
                ))}
              </div>
            </div>
            <DiffViewer finding={finding} />
          </div>

          {/* Right: Actions */}
          <div className="lg:col-span-1">
            <Actions finding={finding} />
          </div>
        </div>
      </div>
    </div>
  );
}
