import Link from "next/link";
import { findRun } from "../runs";
import { ScenarioRow } from "../components/scenario-row";
import { EvidenceCard } from "../components/evidence-card";

export const instant = false;

export default async function VerifyRun({ params }: { params: Promise<{ run: string }> }) {
  const run = findRun((await params).run);

  if (!run) {
    return (
      <div className="min-h-screen bg-bg text-text p-6">
        <div className="max-w-4xl mx-auto">
          <h1 className="text-2xl font-bold mb-6">Run not found</h1>
          <p className="text-sm text-text-muted">The requested verify run does not exist.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-6xl mx-auto">
        <nav className="flex items-center gap-2 mb-6">
          <Link href="/verify" className="text-xs text-text-muted hover:text-text">
            Verify runs
          </Link>
          <span className="text-xs text-text-muted">/</span>
          <h1 className="text-xl font-bold text-text">{run.pr}</h1>
        </nav>

        <div className="grid md:grid-cols-4 gap-4 mb-8">
          <div className="card">
            <p className="text-sm text-text-muted">Repository</p>
            <p className="text-sm font-medium text-text">{run.repo}</p>
          </div>
          <div className="card">
            <p className="text-sm text-text-muted">Commit</p>
            <p className="text-sm font-mono text-text">{run.commit}</p>
          </div>
          <div className="card">
            <p className="text-sm text-text-muted">Branch</p>
            <p className="text-sm font-medium text-text">{run.branch}</p>
          </div>
          <div className="card">
            <p className="text-sm text-text-muted">Started</p>
            <p className="text-sm font-medium text-text">{new Date(run.startedAt).toLocaleString()}</p>
          </div>
        </div>

        <div className="flex items-center justify-between mb-6">
          <div>
            <h2 className="text-lg font-semibold mb-1">Run status</h2>
            <p className="text-xs text-text-muted">PR #{run.prNumber} • {run.repo}</p>
          </div>
          <span className={`badge ${run.status === "passed" ? "badge-pass" : run.status === "failed" ? "badge-fail" : run.status === "running" ? "badge-running" : "badge-pending"}`}>
            {run.status}{run.duration ? ` • ${run.duration}` : ""}
          </span>
        </div>

        <div className="card mb-8">
          <h2 className="font-semibold mb-4">Scenarios</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-border text-text-muted">
                  <th className="pb-3">Scenario</th>
                  <th className="pb-3">Duration</th>
                  <th className="pb-3 text-right">Status</th>
                </tr>
              </thead>
              <tbody>
                {run.scenarios.map((scenario) => (
                  <ScenarioRow key={scenario.id} scenario={scenario} />
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card">
          <h2 className="font-semibold mb-4">Evidence</h2>
          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
            {run.evidence.map((evidence) => (
              <EvidenceCard key={evidence.id} runId={run.id} evidence={evidence} />
            ))}
            {run.evidence.length === 0 && (
              <div className="col-span-full py-8 text-center text-text-muted">
                No evidence available for this run.
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
