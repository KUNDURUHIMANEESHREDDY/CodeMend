import Link from "next/link";

type VerifyStatus = "passed" | "failed" | "running" | "pending";

type VerifyRun = {
  id: string;
  pr: string;
  status: VerifyStatus;
  commit: string;
  branch: string;
  duration: string | null;
};

const STATUS_COLOR: Record<VerifyStatus, string> = {
  passed: "#25E2A8",
  failed: "#FF570A",
  running: "#687FF5",
  pending: "#94a3b8",
};

const runs: VerifyRun[] = [
  { id: "1", pr: "feat/user-authentication", status: "passed", commit: "a1b2c3d", branch: "feature/auth", duration: "4.2m" },
  { id: "2", pr: "fix/api-timeout", status: "failed", commit: "e4f5g6h", branch: "fix/api-timeout", duration: "2.1m" },
  { id: "3", pr: "refactor/dashboard", status: "running", commit: "i7j8k9l", branch: "refactor/dashboard", duration: null },
  { id: "4", pr: "docs/readme", status: "pending", commit: "m0n1o2p", branch: "docs/readme", duration: null },
];

function StatusBadge({ status }: { status: VerifyStatus }) {
  const color = STATUS_COLOR[status];
  return (
    <span
      className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-md text-xs font-medium border"
      style={{ borderColor: color, color, backgroundColor: `${color}15` }}
    >
      <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: color }} />
      {status.charAt(0).toUpperCase() + status.slice(1)}
    </span>
  );
}

export default function VerifyRuns() {
  const passed = runs.filter((r) => r.status === "passed").length;
  const failed = runs.filter((r) => r.status === "failed").length;
  const running = runs.filter((r) => r.status === "running").length;
  const pending = runs.filter((r) => r.status === "pending").length;

  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-4xl mx-auto">
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-4xl font-bold text-text">Verify runs</h1>
            <p className="text-text-muted mt-2">Generated tests from PR diffs and their evidence.</p>
          </div>
          <button className="btn-secondary">Refresh</button>
        </div>

        <div className="grid md:grid-cols-4 gap-4 mb-8">
          <div className="card p-4">
            <p className="text-xs text-text-muted uppercase tracking-wider mb-1">Total</p>
            <p className="text-3xl font-bold text-text">{runs.length}</p>
          </div>
          <div className="card p-4">
            <p className="text-xs text-text-muted uppercase tracking-wider mb-1">Passed</p>
            <p className={`text-3xl font-bold text-[#25E2A8]`}>{passed}</p>
          </div>
          <div className="card p-4">
            <p className="text-xs text-text-muted uppercase tracking-wider mb-1">Failed</p>
            <p className={`text-3xl font-bold text-[#FF570A]`}>{failed}</p>
          </div>
          <div className="card p-4">
            <p className="text-xs text-text-muted uppercase tracking-wider mb-1">Running</p>
            <p className={`text-3xl font-bold text-[#687FF5]`}>{running}</p>
          </div>
        </div>

        <div className="card overflow-hidden">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-border text-text-muted">
                <th className="pb-3 pl-3 font-medium">PR</th>
                <th className="pb-3 font-medium">Status</th>
                <th className="pb-3 font-medium">Commit</th>
                <th className="pb-3 font-medium">Branch</th>
                <th className="pb-3 font-medium">Duration</th>
                <th className="pb-3 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr
                  key={run.id}
                  className="border-b border-border/50 hover:bg-surface-elevated/30 transition-colors"
                >
                  <td className="py-3 pl-3 text-text font-medium">
                    <Link href={`/verify/${run.id}`} className="hover:text-[#25E2A8] transition-colors">
                      {run.pr}
                    </Link>
                  </td>
                  <td className="py-3">{<StatusBadge status={run.status} />}</td>
                  <td className="py-3 text-text-muted font-mono">{run.commit}</td>
                  <td className="py-3 text-text-muted">{run.branch}</td>
                  <td className="py-3 text-text-muted">{run.duration ?? "—"}</td>
                  <td className="py-3 text-right">
                    <Link
                      href={`/verify/${run.id}`}
                      className="text-xs text-[#687FF5] hover:text-[#687FF5] underline decoration-1"
                    >
                      Open
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
