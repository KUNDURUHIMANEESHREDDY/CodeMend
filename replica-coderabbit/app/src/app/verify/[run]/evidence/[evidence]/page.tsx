import Link from "next/link";
import { findEvidence, findRun } from "../../../runs";
import { LogViewer } from "../../../components/log-viewer";

export const instant = false;

interface PageParams {
  run: string;
  evidence: string;
}

export default async function EvidencePage({ params }: { params: Promise<PageParams> }) {
  const { run: runId, evidence: evidenceId } = await params;
  const run = findRun(runId);
  const evidence = run ? findEvidence(runId, evidenceId) : undefined;

  if (!run || !evidence) {
    return (
      <div className="min-h-screen bg-bg text-text p-6">
        <div className="max-w-4xl mx-auto">
          <h1 className="text-2xl font-bold mb-6">Evidence not found</h1>
          <p className="text-sm text-text-muted">The requested evidence item does not exist.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-5xl mx-auto">
        <nav className="flex items-center gap-2 mb-6">
          <Link href="/verify" className="text-xs text-text-muted hover:text-text">
            Verify runs
          </Link>
          <span className="text-xs text-text-muted">/</span>
          <Link href={`/verify/${runId}`} className="text-xs text-text-muted hover:text-text">
            {run.pr}
          </Link>
          <span className="text-xs text-text-muted">/</span>
          <span className="text-xs font-medium text-text">{evidence.name}</span>
        </nav>

        <div className="flex items-start justify-between mb-8">
          <div>
            <h1 className="text-2xl font-bold">{evidence.name}</h1>
            <p className="text-sm text-text-muted">
              {evidence.scenario} • Run #{run.prNumber} ({run.pr})
            </p>
          </div>
          <span className={`badge ${evidence.status === "passed" ? "badge-pass" : "badge-fail"}`} style={{ marginTop: "auto" }}>
            {evidence.status}
          </span>
        </div>

        <div className="grid lg:grid-cols-3 gap-8">
          <div className="lg:col-span-2">
            <div className="card">
              {evidence.type === "video" && (
                <>
                  <div className="aspect-video bg-surface rounded-lg border border-border flex items-center justify-center mb-4">
                    <div className="text-center">
                      <span className="text-4xl">▶</span>
                      <p className="mt-2 text-text-muted text-sm">Video evidence — {evidence.duration}</p>
                    </div>
                  </div>
                  <p className="text-xs text-text-muted">
                    Video playback: {evidence.name} ({evidence.duration})
                  </p>
                </>
              )}
              {evidence.type === "screenshot" && (
                <>
                  <div className="aspect-[4/3] bg-surface rounded-lg border border-border flex items-center justify-center mb-4">
                    <div className="text-center">
                      <span className="text-4xl">🖼</span>
                      <p className="mt-2 text-text-muted text-sm">Screenshot evidence — {evidence.size}</p>
                    </div>
                  </div>
                  <p className="text-xs text-text-muted">
                    Screenshot: {evidence.name} ({evidence.size})
                  </p>
                </>
              )}
              {evidence.type === "log" && (
                <LogViewer lines={evidence.lines ?? []} />
              )}
            </div>
          </div>

          <div className="lg:col-span-1 space-y-4">
            <div className="card p-4">
              <h2 className="font-semibold mb-3">Details</h2>
              <dl className="space-y-3 text-sm">
                <div className="flex justify-between border-b border-border pb-2">
                  <dt className="text-text-muted">Type</dt>
                  <dd className="text-text">{evidence.type}</dd>
                </div>
                <div className="flex justify-between border-b border-border pb-2">
                  <dt className="text-text-muted">Scenario</dt>
                  <dd className="text-text">{evidence.scenario}</dd>
                </div>
                <div className="flex justify-between border-b border-border pb-2">
                  <dt className="text-text-muted">Status</dt>
                  <dd className={`text-text ${evidence.status === "passed" ? "text-review-pass" : "text-review-fail"}`}>
                    {evidence.status}
                  </dd>
                </div>
                {evidence.size && (
                  <div className="flex justify-between border-b border-border pb-2">
                    <dt className="text-text-muted">Size</dt>
                    <dd className="text-text">{evidence.size}</dd>
                  </div>
                )}
                {evidence.duration && (
                  <div className="flex justify-between border-b border-border pb-2">
                    <dt className="text-text-muted">Duration</dt>
                    <dd className="text-text">{evidence.duration}</dd>
                  </div>
                )}
              </dl>
            </div>

            <div className="card p-4">
              <h2 className="font-semibold mb-3">Actions</h2>
              <Link
                href={`/verify/${runId}`}
                className="w-full btn-secondary btn-sm mb-2"
              >
                Back to run
              </Link>
              <Link
                href="/verify"
                className="w-full btn-ghost btn-sm"
              >
                All runs
              </Link>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
