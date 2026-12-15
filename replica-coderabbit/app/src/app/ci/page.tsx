"use client";

import { useEffect, useState } from "react";

type PipelineStatus = "passing" | "failing" | "pending" | "error" | "unknown";

type CIPipeline = {
  pipeline_id: string;
  pr_id: string | null;
  pr_number: number | null;
  pr_title: string | null;
  repo_id: string;
  pipeline_name: string;
  branch: string;
  status: PipelineStatus;
  duration_seconds: number | null;
  failure_reason: string | null;
  created_at: string;
  review_count: number;
  open_findings: number;
  ci_blocks_merge: boolean;
};

type RepoBreakdown = {
  repo_id: string;
  repo_name: string;
  total_runs: number;
  passing: number;
  failing: number;
  pending: number;
  error: number;
  pass_rate: number;
};

type CISummary = {
  total_runs: number;
  passing: number;
  failing: number;
  pending: number;
  error: number;
  pass_rate: string;
  fail_rate: string;
  avg_duration_seconds: number | null;
};

type TopFailureReason = { reason: string; count: number };

type CIAnalysisResponse = {
  ok: boolean;
  summary: CISummary;
  repo_breakdown: RepoBreakdown[];
  pr_analysis: CIPipeline[];
  top_failure_reasons: TopFailureReason[];
  error?: string;
};

const STATUS_COLOR: Record<string, string> = {
  passing: "#25E2A8",
  failing: "#FF570A",
  pending: "#f59e0b",
  error: "#FF570A",
  unknown: "#94a3b8",
};

function StatusBadge({ status }: { status: PipelineStatus }) {
  const color = STATUS_COLOR[status] ?? STATUS_COLOR.unknown;
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-md text-xs font-medium border`}
      style={{ borderColor: color, color, backgroundColor: `${color}15` }}
    >
      <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: color }} />
      {status.charAt(0).toUpperCase() + status.slice(1)}
    </span>
  );
}

export default function CIAnalysis() {
  const [data, setData] = useState<CIAnalysisResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [repoFilter, setRepoFilter] = useState("all");

  useEffect(() => {
    fetch("/api/ci/analysis")
      .then((r) => r.json())
      .then((json: CIAnalysisResponse) => {
        setData(json);
        setLoading(false);
      })
      .catch(() => {
        setLoading(false);
      });
  }, []);

  if (loading) {
    return (
      <div className="min-h-screen bg-bg text-text p-6">
        <div className="max-w-5xl mx-auto">
          <h1 className="text-4xl font-bold text-text mb-6">CI/CD Pipeline Analysis</h1>
          <div className="grid md:grid-cols-2 lg:grid-cols-4 gap-4">
            {[...Array(4)].map((_, i) => (
              <div key={i} className="card animate-pulse">
                <div className="h-4 bg-surface-elevated rounded-md w-3/4 mb-3" />
                <div className="h-6 bg-surface-elevated rounded-md w-full mb-2" />
                <div className="h-3 bg-surface-elevated rounded-md w-1/2" />
              </div>
            ))}
          </div>
          <div className="mt-8 card animate-pulse h-64" />
          <div className="mt-6 card animate-pulse h-80" />
        </div>
      </div>
    );
  }

  if (!data?.ok) {
    return (
      <div className="min-h-screen bg-bg text-text p-6">
        <div className="max-w-5xl mx-auto">
          <h1 className="text-4xl font-bold text-text mb-6">CI/CD Pipeline Analysis</h1>
          <div className="card text-center py-16">
            <p className="text-text-muted">{data?.error || "Failed to load CI analysis"}</p>
          </div>
        </div>
      </div>
    );
  }

  const { summary, repo_breakdown, pr_analysis, top_failure_reasons } = data;

  const filteredRepos = repoFilter === "all" ? repo_breakdown : repo_breakdown.filter((r) => r.repo_id === repoFilter);
  const filteredPRs = repoFilter === "all" ? pr_analysis : pr_analysis.filter((p) => p.repo_id === repoFilter);

  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-5xl mx-auto">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-6">
          <div>
            <h1 className="text-4xl font-bold text-text">CI/CD Pipeline Analysis</h1>
            <p className="text-text-muted mt-2">
              Pipeline status, failure trends, and review correlation across
              your repositories.
            </p>
          </div>
          <select
            value={repoFilter}
            onChange={(e) => setRepoFilter(e.target.value)}
            className="input bg-surface border-border-input text-text"
          >
            <option value="all">All repositories</option>
            {repo_breakdown.map((r) => (
              <option key={r.repo_id} value={r.repo_id}>
                {r.repo_name}
              </option>
            ))}
          </select>
        </div>

        {/* Summary metrics */}
        <div className="grid md:grid-cols-3 gap-4 mb-8">
          <div className="card p-4">
            <p className="text-xs text-text-muted uppercase tracking-wider mb-1">Total runs</p>
            <p className="text-3xl font-bold text-text">{summary.total_runs}</p>
          </div>
          <div className="card p-4">
            <p className="text-xs text-text-muted uppercase tracking-wider mb-1">Pass rate</p>
            <p className={`text-3xl font-bold ${summary.pass_rate === "100%" ? "text-[#25E2A8]" : "text-text"}`}>
              {summary.pass_rate}
            </p>
          </div>
          <div className="card p-4">
            <p className="text-xs text-text-muted uppercase tracking-wider mb-1">Failing runs</p>
            <p className={`text-3xl font-bold ${summary.failing > 0 ? "text-[#FF570A]" : "text-text"}`}>
              {summary.failing}
            </p>
          </div>
        </div>

        {/* Repo breakdown */}
        <div className="card mb-8">
          <h2 className="text-lg font-bold text-text mb-4">Repository breakdown</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-border text-text-muted">
                  <th className="pb-3 font-medium">Repository</th>
                  <th className="pb-3 font-medium text-right">Total runs</th>
                  <th className="pb-3 font-medium text-right">Passing</th>
                  <th className="pb-3 font-medium text-right">Failing</th>
                  <th className="pb-3 font-medium text-right">Pending</th>
                  <th className="pb-3 font-medium text-right">Error</th>
                  <th className="pb-3 font-medium text-right">Pass rate</th>
                </tr>
              </thead>
              <tbody>
                {filteredRepos.map((r) => (
                  <tr
                    key={r.repo_id}
                    className="border-b border-border/50 hover:bg-surface-elevated/30 transition-colors"
                  >
                    <td className="py-3 text-text">{r.repo_name}</td>
                    <td className="py-3 text-text-muted text-right">{r.total_runs}</td>
                    <td className="py-3 text-[#25E2A8] text-right">{r.passing}</td>
                    <td className="py-3 text-[#FF570A] text-right">{r.failing}</td>
                    <td className="py-3 text-text-muted text-right">{r.pending}</td>
                    <td className="py-3 text-text-muted text-right">{r.error}</td>
                    <td className="py-3 text-text text-right">
                      {Math.round(r.pass_rate)}%
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Top failure reasons */}
        {top_failure_reasons.length > 0 && (
          <div className="card mb-8">
            <h2 className="text-lg font-bold text-text mb-4">Top failure reasons</h2>
            <div className="grid md:grid-cols-3 gap-4">
              {top_failure_reasons.map((r) => (
                <div key={r.reason} className="card p-4">
                  <p className="text-xs text-text-muted mb-1">{r.reason}</p>
                  <p className="text-2xl font-bold text-text">{r.count}</p>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* PR analysis */}
        <div className="card">
          <h2 className="text-lg font-bold text-text mb-4">PR pipeline status</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-border text-text-muted">
                  <th className="pb-3 font-medium">PR</th>
                  <th className="pb-3 font-medium">Pipeline</th>
                  <th className="pb-3 font-medium">Branch</th>
                  <th className="pb-3 font-medium">Status</th>
                  <th className="pb-3 font-medium text-right">Duration</th>
                  <th className="pb-3 font-medium text-right">Findings</th>
                </tr>
              </thead>
              <tbody>
                {filteredPRs.map((p) => (
                  <tr
                    key={p.pipeline_id}
                    className="border-b border-border/50 hover:bg-surface-elevated/30 transition-colors"
                  >
                    <td className="py-3 text-text">{p.pr_title || "Unknown PR"}</td>
                    <td className="py-3 text-text-muted">{p.pipeline_name}</td>
                    <td className="py-3 text-text-muted">{p.branch}</td>
                    <td className="py-3">
                      <StatusBadge status={p.status} />
                    </td>
                    <td className="py-3 text-text-muted text-right">
                      {p.duration_seconds != null ? `${p.duration_seconds}s` : "—"}
                    </td>
                    <td className="py-3 text-text text-right">{p.open_findings}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
