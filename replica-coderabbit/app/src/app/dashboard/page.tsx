"use client";

import Link from "next/link";
import { useCallback, useMemo, useState } from "react";

/* ------------------------------------------------------------------ */
/* Mock data (stand-in for an API layer)                              */
/* ------------------------------------------------------------------ */

type Metric = {
  label: string;
  value: string;
  trend: string;
  trendGood: boolean;
  icon: React.ReactNode;
};

const METRICS: Metric[] = [
  {
    label: "Open PRs",
    value: "12",
    trend: "-2 from last week",
    trendGood: true,
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 6v4m0 2v-4a2 2 0 10-4 0v4m0 0h4m-4 0h-4" />
      </svg>
    ),
  },
  {
    label: "Reviews pending",
    value: "4",
    trend: "needs attention",
    trendGood: false,
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
      </svg>
    ),
  },
  {
    label: "Findings resolved",
    value: "89",
    trend: "+12 today",
    trendGood: true,
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
      </svg>
    ),
  },
  {
    label: "Merge rate",
    value: "94%",
    trend: "on target",
    trendGood: true,
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 10V3L4 14h7v7l9-11h-7z" />
      </svg>
    ),
  },
  {
    label: "Avg review time",
    value: "24m",
    trend: "-3m vs last week",
    trendGood: true,
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
      </svg>
    ),
  },
  {
    label: "Critical findings",
    value: "2",
    trend: "requires triage",
    trendGood: false,
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
      </svg>
    ),
  },
];

type ActivityItem = {
  id: string;
  repo: string;
  pr: string;
  author: string;
  verdict: "pass" | "fail" | "pending";
  findings: number;
  time: string;
};

const ACTIVITY: ActivityItem[] = [
  { id: "1", repo: "acme/frontend", pr: "#142", author: "sarah", verdict: "pass", findings: 0, time: "2m ago" },
  { id: "2", repo: "acme/api", pr: "#210", author: "marcus", verdict: "fail", findings: 5, time: "15m ago" },
  { id: "3", repo: "acme/mobile", pr: "#88", author: "jen", verdict: "pending", findings: 2, time: "1h ago" },
  { id: "4", repo: "acme/frontend", pr: "#145", author: "sarah", verdict: "pass", findings: 1, time: "3h ago" },
  { id: "5", repo: "acme/api", pr: "#213", author: "marcus", verdict: "fail", findings: 8, time: "5h ago" },
];

type TrendPoint = { name: string; value: number };

const TREND_DATA: TrendPoint[] = [
  { name: "Mon", value: 12 },
  { name: "Tue", value: 19 },
  { name: "Wed", value: 15 },
  { name: "Thu", value: 25 },
  { name: "Fri", value: 22 },
  { name: "Sat", value: 30 },
  { name: "Sun", value: 28 },
];

type Severity = { name: string; value: number; color: string };

const SEVERITY_DATA: Severity[] = [
  { name: "Critical", value: 2, color: "#fb540c" },
  { name: "High", value: 7, color: "#f97316" },
  { name: "Medium", value: 14, color: "#f59e0b" },
  { name: "Low", value: 22, color: "#687FF5" },
];

type Repo = { value: string; label: string };

const REPOS: Repo[] = [
  { value: "all", label: "All repositories" },
  { value: "acme/frontend", label: "acme/frontend" },
  { value: "acme/api", label: "acme/api" },
  { value: "acme/mobile", label: "acme/mobile" },
  { value: "acme/infra", label: "acme/infra" },
];

type Status = { value: string; label: string };

const STATUSES: Status[] = [
  { value: "all", label: "All statuses" },
  { value: "pass", label: "Passed" },
  { value: "fail", label: "Failed" },
  { value: "pending", label: "Pending" },
];

/* ------------------------------------------------------------------ */
/* Chart components                                                   */
/* ------------------------------------------------------------------ */

function TrendChart({ data }: { data: TrendPoint[] }) {
  const width = 320;
  const height = 160;
  const padding = { top: 24, right: 24, bottom: 24, left: 40 };
  const chartWidth = width - padding.left - padding.right;
  const chartHeight = height - padding.top - padding.bottom;

  const maxValue = Math.max(...data.map((d) => d.value));
  const minValue = Math.min(...data.map((d) => d.value));
  const range = maxValue - minValue || 1;

  const points = data.map((d, i) => {
    const x = padding.left + (i / (data.length - 1)) * chartWidth;
    const y =
      padding.top +
      chartHeight -
      ((d.value - minValue) / range) * chartHeight;
    return { x, y, value: d.value, name: d.name };
  });

  const areaPath = points
    .map((p, i) => {
      const lineTo = i === 0 ? "M" : "L";
      return `${lineTo} ${p.x} ${p.y}`;
    })
    .join(" ");
  const areaClose = `L ${points[points.length - 1].x} ${padding.top + chartHeight} L ${points[0].x} ${padding.top + chartHeight} Z`;

  return (
    <div className="card h-full">
      <h3 className="text-xl font-medium text-text mb-4">Review activity (7 days)</h3>
      <div className="flex items-end justify-between h-[120px] w-full">
        <div className="text-[10px] text-text-muted w-8 text-right">
          {Math.round(maxValue)}
        </div>
        <svg width={width} height={height} className="block">
          <defs>
            <linearGradient id="trend-gradient" x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor="#fb540c" stopOpacity="0.6" />
              <stop offset="100%" stopColor="#fb540c" stopOpacity="0" />
            </linearGradient>
          </defs>
          <path
            d={`${areaPath} ${areaClose}`}
            fill="url(#trend-gradient)"
            className="opacity-80"
          />
          <polyline
            fill="none"
            stroke="#fb540c"
            strokeWidth="2"
            points={points.map((p) => `${p.x},${p.y}`).join(" ")}
          />
          {points.map((p) => (
            <circle
              key={p.name}
              cx={p.x}
              cy={p.y}
              r={3}
              fill="#fb540c"
              className="transition-all hover:r-4 hover:stroke-text/20 hover:stroke-2"
            />
          ))}
        </svg>
        <div className="flex gap-2">
          {data.map((d) => (
            <div
              key={d.name}
              className="flex flex-col items-center gap-1"
              onMouseEnter={() => {}}
            >
              <span className="text-[10px] text-text-muted">{d.name}</span>
              <span className="text-xs font-medium text-text">{d.value}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function DonutChart({ data }: { data: Severity[] }) {
  const size = 160;
  const radius = 60;
  const center = size / 2;
  const total = data.reduce((sum, d) => sum + d.value, 0);

  const arcs = data.reduce<{ d: string; color: string; value: number; name: string; pct: number }[]>(
    (acc, d, i) => {
      const prev = acc[i - 1];
      const startPct = prev ? prev.pct : 0;
      const endPct = startPct + (d.value / total) * 100;
      const startAngle = (startPct / 100) * 360;
      const endAngle = (endPct / 100) * 360;
      const largeArc = endAngle - startAngle > 180 ? 1 : 0;
      const x1 = center + radius * Math.cos((startAngle * Math.PI) / 180);
      const y1 = center + radius * Math.sin((startAngle * Math.PI) / 180);
      const x2 = center + radius * Math.cos((endAngle * Math.PI) / 180);
      const y2 = center + radius * Math.sin((endAngle * Math.PI) / 180);
      return [
        ...acc,
        {
          d: `M ${x1} ${y1} A ${radius} ${radius} 0 ${largeArc} 1 ${x2} ${y2}`,
          color: d.color,
          value: d.value,
          name: d.name,
          pct: total ? Math.round((d.value / total) * 100) : 0,
        },
      ];
    },
    []
  );

  return (
    <div className="card h-full flex flex-col items-center justify-center p-4">
      <h3 className="text-xl font-medium text-text mb-4">Findings by severity</h3>
      <div className="relative w-40 h-40 mb-2">
        <svg width={size} height={size}>
          <circle
            cx={center}
            cy={center}
            r={radius - 4}
            fill="none"
            stroke="#334155"
            strokeWidth="8"
          />
          {arcs.map((arc, i) => (
            <path
              key={i}
              d={arc.d}
              fill="none"
              stroke={arc.color}
              strokeWidth="8"
              strokeLinecap="round"
              className="transition-all hover:stroke-opacity-80"
            />
          ))}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className="text-lg font-medium text-text">{total}</span>
          <span className="text-xs text-text-muted">findings</span>
        </div>
      </div>
      <div className="flex flex-col gap-1 w-full">
        {arcs.map((arc) => (
          <div
            key={arc.name}
            className="flex items-center justify-between text-xs"
          >
            <span className="text-text-muted">{arc.name}</span>
            <span className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-full" style={{ backgroundColor: arc.color }} />
              <span className="text-text">{arc.value} ({arc.pct}%)</span>
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* State variants                                                     */
/* ------------------------------------------------------------------ */

function EmptyState() {
  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-4xl mx-auto">
        <div className="card text-center py-[146px]">
          <div className="w-16 h-16 rounded-sm bg-surface flex items-center justify-center mx-auto mb-4">
            <svg className="w-8 h-8 text-text-muted" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
            </svg>
          </div>
          <h2 className="text-xl font-medium mb-2">No data yet</h2>
          <p className="text-base text-text-muted mb-6 max-w-sm mx-auto leading-relaxed">
            Connect a repository to see metrics, charts, and recent activity on your dashboard.
          </p>
          <Link href="/org/acme/demo-repo/pr/1" className="btn-primary btn-lg">
            Connect repository
          </Link>
        </div>
      </div>
    </div>
  );
}

function LoadingState() {
  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-4xl mx-auto">
        <h1 className="text-3xl font-medium mb-6">Dashboard</h1>
        <div className="grid md:grid-cols-2 lg:grid-cols-4 gap-4">
          {[...Array(8)].map((_, i) => (
            <div key={i} className="card animate-pulse">
              <div className="h-4 bg-surface rounded-sm w-3/4 mb-3" />
              <div className="h-6 bg-surface rounded-sm w-full mb-2" />
              <div className="h-3 bg-surface rounded-sm w-1/2" />
            </div>
          ))}
        </div>
        <div className="mt-8 grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="card animate-pulse h-64" />
          <div className="card animate-pulse h-64" />
        </div>
        <div className="mt-8 card animate-pulse h-48" />
      </div>
    </div>
  );
}

function ErrorState({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-4xl mx-auto">
        <div className="card text-center py-[146px]">
          <div className="w-16 h-16 rounded-sm bg-danger/10 flex items-center justify-center mx-auto mb-4">
            <svg className="w-8 h-8 text-danger" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M6 18L18 6M6 6l12 12" />
            </svg>
          </div>
          <h2 className="text-xl font-medium mb-2">Something went wrong</h2>
          <p className="text-base text-text-muted mb-6">
            Failed to load dashboard data. Please try again.
          </p>
          <button onClick={onRetry} className="btn-primary btn-lg">
            Retry
          </button>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Filter chips                                                       */
/* ------------------------------------------------------------------ */

type FilterChipProps = {
  value: string;
  label: string;
  active: boolean;
  onChange: (value: string) => void;
};

function FilterChip({ value, label, active, onChange }: FilterChipProps) {
  return (
    <button
      onClick={() => onChange(value)}
      className={`px-3 py-1.5 rounded-sm text-sm font-medium transition-colors border ${
        active
          ? "bg-accent text-on-accent border-accent"
          : "bg-surface text-text-muted border-border hover:bg-surface/50 hover:text-text"
      }`}
    >
      {label}
    </button>
  );
}

/* ------------------------------------------------------------------ */
/* Main dashboard                                                     */
/* ------------------------------------------------------------------ */

export default function Dashboard() {
  const [viewState, setViewState] = useState<"loading" | "filled" | "empty" | "error">("filled");
  const [repoFilter, setRepoFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");

  const filteredActivity = useMemo(() => {
    return ACTIVITY.filter((a) => {
      const matchRepo = repoFilter === "all" || a.repo === repoFilter;
      const matchStatus = statusFilter === "all" || a.verdict === statusFilter;
      return matchRepo && matchStatus;
    });
  }, [repoFilter, statusFilter]);

  const handleRetry = useCallback(() => {
    setViewState("loading");
    setTimeout(() => setViewState("filled"), 800);
  }, []);

  const content = useMemo(() => {
    if (viewState === "loading") return <LoadingState />;
    if (viewState === "empty") return <EmptyState />;
    if (viewState === "error") return <ErrorState onRetry={handleRetry} />;

    return (
      <div className="space-y-[48px]">
        {/* Header */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-[30px]">
          <div>
            <h1 className="text-3xl font-medium">Dashboard</h1>
            <p className="text-base text-text-muted mt-2 leading-relaxed">
              Repository health and review activity at a glance.
            </p>
          </div>
          <div className="flex items-center gap-[16px]">
            <button
              onClick={() => setViewState("empty")}
              className="btn-ghost btn-sm text-text-muted hover:text-text"
            >
              Empty state
            </button>
            <button
              onClick={() => setViewState("error")}
              className="btn-ghost btn-sm text-text-muted hover:text-text"
            >
              Error state
            </button>
            <button
              onClick={() => setViewState("filled")}
              className="btn-primary btn-sm"
            >
              Restore data
            </button>
          </div>
        </div>

        {/* Filters */}
        <div className="card p-4">
          <div className="flex flex-wrap items-center gap-[16px]">
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-medium text-text-muted uppercase tracking-tighter">Repository</span>
              <select
                value={repoFilter}
                onChange={(e) => setRepoFilter(e.target.value)}
                className="input bg-surface border-border-input text-text text-xs"
              >
                {REPOS.map((r) => (
                  <option key={r.value} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-medium text-text-muted uppercase tracking-tighter">Status</span>
              <div className="flex gap-1">
                {STATUSES.map((s) => (
                  <FilterChip
                    key={s.value}
                    value={s.value}
                    label={s.label}
                    active={statusFilter === s.value}
                    onChange={setStatusFilter}
                  />
                ))}
              </div>
            </div>
          </div>
        </div>

        {/* Metrics */}
        <div className="grid md:grid-cols-3 lg:grid-cols-6 gap-4">
          {METRICS.map((m) => (
            <div key={m.label} className="card">
              <div className="flex items-center justify-between mb-3">
                <div className="w-8 h-8 rounded-sm bg-surface flex items-center justify-center">
                  {m.icon}
                </div>
                <span
                  className={`text-[10px] font-medium ${
                    m.trendGood ? "text-success" : "text-warning"
                  }`}
                >
                  {m.trend}
                </span>
              </div>
              <p className="text-[10px] text-text-muted mb-1 uppercase tracking-tighter">{m.label}</p>
              <p className="text-2xl font-medium text-text">{m.value}</p>
            </div>
          ))}
        </div>

        {/* Charts */}
        <div className="grid lg:grid-cols-2 gap-[48px]">
          <TrendChart data={TREND_DATA} />
          <DonutChart data={SEVERITY_DATA} />
        </div>

        {/* Recent activity */}
        <div className="card">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-xl font-medium text-text">Recent activity</h2>
            <a href="/triage" className="text-[10px] font-medium text-accent hover:text-accent/90 uppercase tracking-tighter">
              View all
            </a>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[10px]">
              <thead>
                <tr className="border-b border-border text-text-muted">
                  <th className="pb-3 font-medium">PR</th>
                  <th className="pb-3 font-medium">Repository</th>
                  <th className="pb-3 font-medium">Author</th>
                  <th className="pb-3 font-medium">Verdict</th>
                  <th className="pb-3 font-medium">Findings</th>
                  <th className="pb-3 font-medium">Time</th>
                </tr>
              </thead>
              <tbody>
                {filteredActivity.map((item) => (
                  <tr key={item.id} className="border-b border-border/50 hover:bg-surface/30 transition-colors">
                    <td className="py-3 text-text">{item.pr}</td>
                    <td className="py-3 text-text-muted">{item.repo}</td>
                    <td className="py-3 text-text-muted">{item.author}</td>
                    <td className="py-3">
                      <span
                        className={`badge ${
                          item.verdict === "pass"
                            ? "badge-pass"
                            : item.verdict === "fail"
                              ? "badge-fail"
                              : "badge-pending"
                        }`}
                      >
                        {item.verdict}
                      </span>
                    </td>
                    <td className="py-3 text-text">{item.findings}</td>
                    <td className="py-3 text-text-muted">{item.time}</td>
                  </tr>
                ))}
                {filteredActivity.length === 0 && (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-text-muted">
                      No activity matches the current filters.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    );
  }, [viewState, repoFilter, statusFilter, handleRetry, filteredActivity]);

  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-7xl mx-auto">{content}</div>
    </div>
  );
}
