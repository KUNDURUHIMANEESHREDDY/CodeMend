"use client";

import { useEffect, useState } from "react";

type Session = {
  id: string;
  pr_id: string;
  status: string;
  current_step: number;
  total_steps: number;
  findings_resolved: number;
  findings_total: number;
  patches_applied: number;
  patches_rejected: number;
  steps?: Step[];
  created_at: string;
  updated_at: string;
};

type Step = {
  id: string;
  session_id: string;
  step_type: string;
  input_summary?: string | null;
  output_summary?: string | null;
  status: string;
  created_at: string;
  updated_at: string;
  patches: Patch[];
};

type Patch = {
  id: string;
  session_id: string;
  step_id: string;
  file_path: string;
  original_code?: string | null;
  proposed_code?: string | null;
  status: string;
  created_at: string;
  updated_at: string;
};

const stepIcons: Record<string, string> = {
  review: "🔍",
  propose: "💡",
  apply: "🔧",
  "re-verify": "♻️",
};

const stepLabels: Record<string, string> = {
  review: "Review",
  propose: "Propose Fixes",
  apply: "Apply Patches",
  "re-verify": "Re-Verify",
};

const STEP_ORDER: string[] = ["review", "propose", "apply", "re-verify"];

const stepColors: Record<string, string> = {
  pending: "#94a3b8",
  running: "#687FF5",
  completed: "#25E2A8",
  failed: "#FF570A",
};

export default function AgentView({
  session,
  sessionId,
}: {
  session: Session;
  sessionId: string;
}) {
  const [localSession, setLocalSession] = useState(session);
  const [localSteps, setLocalSteps] = useState<Step[]>(session.steps || []);
  const [error, setError] = useState<string | null>(null);

  const allCompleted = localSteps.every((s) => s.status === "completed");
  const pendingPatches = localSteps
    .flatMap((s) => s.patches || [])
    .filter((p) => p.status === "pending");

  async function refresh() {
    try {
      const res = await fetch(`/api/agent/sessions/${sessionId}`);
      if (!res.ok) throw new Error("failed to refresh");
      const data = await res.json();
      setLocalSession(data.session);
      setLocalSteps(data.steps || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "refresh failed");
    }
  }

  async function setSessionStatus(status: string) {
    try {
      const res = await fetch(`/api/agent/sessions/${sessionId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      });
      if (!res.ok) throw new Error("failed to update session");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "failed to update session");
    }
  }

  async function togglePatch(patchId: string, newStatus: string) {
    try {
      const res = await fetch(
        `/api/agent/sessions/${sessionId}/patches/${patchId}`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: newStatus }),
        }
      );
      if (!res.ok) throw new Error("failed to update patch");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "failed to update patch");
    }
  }

  async function advanceStep(stepType: string) {
    try {
      const res = await fetch(`/api/agent/sessions/${sessionId}/advance`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ step_type: stepType }),
      });
      if (!res.ok) throw new Error("failed to advance");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "failed to advance step");
    }
  }

  if (error) {
    return (
      <div className="min-h-screen bg-bg text-text p-6 flex flex-col items-center justify-center">
        <div className="card p-8 text-center">
          <p className="text-text-muted mb-4">{error}</p>
          <button
            onClick={() => setSessionStatus("stopped")}
            className="btn-secondary"
          >
            Stop Session
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-5xl mx-auto">
        {/* Header */}
        <div className="flex flex-col md:flex-row md:items-center justify-between mb-8 gap-4">
          <div>
            <h1 className="text-4xl font-bold text-text">Agent Loop</h1>
            <p className="text-text-muted mt-2">
              PR {localSession.pr_id} • {localSession.status}
            </p>
          </div>
          <div className="flex gap-3">
            <button
              onClick={() => setSessionStatus("paused")}
              disabled={localSession.status !== "running"}
              className={`flex-1 btn-secondary text-center ${localSession.status !== "running" ? "opacity-50 cursor-not-allowed" : ""}`}
            >
              Pause
            </button>
            <button
              onClick={() => setSessionStatus("completed")}
              className="flex-1 btn-secondary text-center"
            >
              Mark Complete
            </button>
            <button
              onClick={() => setSessionStatus("stopped")}
              className="flex-1 btn-secondary text-center"
            >
              Stop
            </button>
          </div>
        </div>

        {/* Progress overview */}
        <div className="grid grid-cols-1 md:grid-cols-5 gap-4 mb-8">
          {[
            { label: "Status", value: localSession.status, color: "text" },
            { label: "Step", value: `${localSession.current_step} / ${localSession.total_steps}`, color: "#687FF5" },
            { label: "Findings", value: `${localSession.findings_resolved} / ${localSession.findings_total}`, color: "#FF570A" },
            { label: "Applied", value: localSession.patches_applied, color: "#25E2A8" },
            { label: "Rejected", value: localSession.patches_rejected, color: "#94a3b8" },
          ].map((item) => (
            <div key={item.label} className="card p-4">
              <p className="text-xs text-text-muted uppercase tracking-wider mb-1">{item.label}</p>
              <p className={`text-2xl font-bold text-${item.color}`}>{item.value}</p>
            </div>
          ))}
        </div>

        {/* Step timeline */}
        <div className="card mb-8">
          <h2 className="text-lg font-bold text-text mb-4">Step timeline</h2>
          <div className="relative">
            <div className="absolute left-3 top-3 bottom-3 w-0.5 bg-border" />
            <div className="relative z-10 flex flex-col gap-4">
              {STEP_ORDER.map((stepType) => {
                const step = localSteps.find((s) => s.step_type === stepType);
                const isCompleted = step?.status === "completed";
                const isRunning = step?.status === "running";
                const color = stepColors[step?.status || "pending"];
                return (
                  <div key={stepType} className="flex items-start gap-3">
                    <div className="relative flex-shrink-0 mt-1">
                      <div className="w-8 h-8 rounded-full flex items-center justify-center" style={{ backgroundColor: color, color: "#ffffff" }}>
                        {stepIcons[stepType]}
                      </div>
                      {isCompleted && (
                        <div className="absolute -right-1 -top-1 w-2 h-2 rounded-full bg-[#25E2A8]" />
                      )}
                    </div>
                    <div className="flex-1">
                      <div className="flex items-center gap-2 mb-1">
                        <span className={`font-bold text-text ${isCompleted ? "text-[#25E2A8]" : ""}`}>
                          {stepLabels[stepType]}
                        </span>
                        <span
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium border ${isRunning ? "bg-[#687FF5]/10 text-[#687FF5] border-[#687FF5] animate-pulse" : isCompleted ? "bg-[#25E2A8]/10 text-[#25E2A8] border-[#25E2A8]" : "bg-[#94a3b8]/10 text-[#94a3b8] border-[#94a3b8]"}`}
                        >
                          {(step?.status || "pending").charAt(0).toUpperCase() + (step?.status || "pending").slice(1) || "Pending"}
                        </span>
                      </div>
                      {step?.output_summary && (
                        <p className="text-sm text-text-muted pl-8">{step.output_summary}</p>
                      )}
                      {!isCompleted && step?.step_type && (
                        <button
                          onClick={() => advanceStep(step.step_type)}
                          disabled={isRunning}
                          className="mt-3 btn-sm btn-secondary text-center"
                        >
                          {isRunning ? "Running..." : `Start ${stepLabels[stepType]}`}
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        {/* Pending patches */}
        {pendingPatches.length > 0 && (
          <div className="card mb-8">
            <h2 className="text-lg font-bold text-text mb-4">Pending patches</h2>
            <div className="space-y-3">
              {pendingPatches.map((patch) => (
                <div key={patch.id} className="card p-4">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex-1">
                      <p className="text-sm font-mono text-text">{patch.file_path}</p>
                      {patch.original_code && (
                        <details className="mt-3">
                          <summary className="cursor-pointer text-sm text-[#687FF5]">View original</summary>
                          <pre className="mt-2 p-3 bg-surface border border-border rounded-md text-xs overflow-x-auto">{patch.original_code}</pre>
                        </details>
                      )}
                      {patch.proposed_code && (
                        <details className="mt-3">
                          <summary className="cursor-pointer text-sm text-[#25E2A8]">View proposed</summary>
                          <pre className="mt-2 p-3 bg-surface border border-border rounded-md text-xs overflow-x-auto">{patch.proposed_code}</pre>
                        </details>
                      )}
                    </div>
                    <div className="flex gap-2">
                      <button
                        onClick={() => togglePatch(patch.id, "applied")}
                        className="flex-1 btn-sm btn-secondary text-center"
                      >
                        Apply
                      </button>
                      <button
                        onClick={() => togglePatch(patch.id, "rejected")}
                        className="flex-1 btn-sm btn-secondary text-center"
                      >
                        Reject
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Completion */}
        {allCompleted && (
          <div className="card p-6 text-center">
            <div className="text-4xl mb-3">✅</div>
            <h2 className="text-2xl font-bold text-text mb-2">Agent loop complete</h2>
            <p className="text-text-muted">
              All steps finished. {localSession.patches_applied} patches applied,
              {localSession.patches_rejected} rejected.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
