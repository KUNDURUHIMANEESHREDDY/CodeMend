"use client";

import { useEffect, useState } from "react";
import {
  repairAttempts,
  type RepairAttempt,
  type DiffResponse,
  type RepairTask,
} from "@/lib/api";

const stageIcons: Record<string, string> = {
  review: "🔍",
  propose: "💡",
  apply: "🔧",
  "re-verify": "♻️",
};

const stageLabels: Record<string, string> = {
  review: "Review",
  propose: "Propose Fixes",
  apply: "Apply Patches",
  "re-verify": "Re-Verify",
};

const STAGE_ORDER: string[] = ["review", "propose", "apply", "re-verify"];

const stageColors: Record<string, string> = {
  pending: "#94a3b8",
  running: "#0ea5e9",
  completed: "#22c55e",
  failed: "#ef4444",
};

export default function AgentView({
  task,
  attempts,
  taskId,
}: {
  task: RepairTask;
  attempts: RepairAttempt[];
  taskId: string;
}) {
  const [localAttempts, setLocalAttempts] = useState<RepairAttempt[]>(attempts);
  const [diffs, setDiffs] = useState<Record<string, DiffResponse>>({});
  const [diffLoading, setDiffLoading] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);

  const currentStage = task.current_stage || "review";
  const currentStageIndex = STAGE_ORDER.indexOf(currentStage);
  const completedAttempts = localAttempts.filter(
    (a) => a.status === "completed"
  );
  const allCompleted =
    localAttempts.length > 0 &&
    localAttempts.every((a) => a.status === "completed");

  useEffect(() => {
    setLocalAttempts(attempts);
  }, [attempts]);

  async function loadDiff(attemptId: string) {
    if (diffs[attemptId]) return;
    setDiffLoading((prev) => ({ ...prev, [attemptId]: true }));
    try {
      const diff = await repairAttempts.getDiff(attemptId);
      setDiffs((prev) => ({ ...prev, [attemptId]: diff }));
    } catch (e) {
      setError(
        e instanceof Error ? e.message : "Failed to load attempt diff"
      );
    } finally {
      setDiffLoading((prev) => {
        const next = { ...prev };
        delete next[attemptId];
        return next;
      });
    }
  }

  async function acceptAttempt(attemptId: string) {
    try {
      await repairAttempts.acceptAttempt(attemptId);
      setLocalAttempts((prev) =>
        prev.map((a) =>
          a.id === attemptId ? { ...a, status: "completed" } : a
        )
      );
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to accept attempt");
    }
  }

  async function discardAttempt(attemptId: string) {
    try {
      await repairAttempts.discardAttempt(attemptId);
      setLocalAttempts((prev) =>
        prev.map((a) =>
          a.id === attemptId ? { ...a, status: "discarded" } : a
        )
      );
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to discard attempt");
    }
  }

  if (error) {
    return (
      <div className="min-h-screen bg-surface-page text-slate-900 p-6 flex flex-col items-center justify-center">
        <div className="card p-8 text-center">
          <p className="text-red-600 mb-4">{error}</p>
          <button
            onClick={() => setError(null)}
            className="button button-secondary"
          >
            Dismiss
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-surface-page text-slate-900 p-6">
      <div className="max-w-5xl mx-auto">
        {/* Header */}
        <div className="flex flex-col md:flex-row md:items-center justify-between mb-8 gap-4">
          <div>
            <h1 className="text-3xl font-bold text-slate-900">Agent Loop</h1>
            <p className="text-slate-600 mt-2">
              Task {task.id} • {task.status} • Finding {task.finding_id}
            </p>
          </div>
          <div className="flex gap-3">
            <button
              disabled={allCompleted}
              onClick={() => {
                // No-op placeholder: stage advancement is driven by the backend
              }}
              className={`button button-secondary ${allCompleted ? "opacity-50 cursor-not-allowed" : ""}`}
            >
              Advance Stage
            </button>
            <button
              onClick={() => {
                setLocalAttempts(attempts);
                setError(null);
              }}
              className="button button-secondary"
            >
              Refresh
            </button>
          </div>
        </div>

        {/* Progress overview */}
        <div className="grid grid-cols-1 md:grid-cols-5 gap-4 mb-8">
          {[
            {
              label: "Status",
              value: task.status,
              color: "text-slate-900",
            },
            {
              label: "Stage",
              value:
                stageLabels[currentStage] ||
                currentStage.charAt(0).toUpperCase() +
                  currentStage.slice(1),
              color: "#0ea5e9",
            },
            {
              label: "Attempts",
              value: `${completedAttempts.length} / ${localAttempts.length}`,
              color: "#ef4444",
            },
            {
              label: "Base Commit",
              value: task.base_commit_sha.slice(0, 7),
              color: "#22c55e",
            },
            {
              label: "Outcome",
              value: task.outcome_reason || "—",
              color: "#94a3b8",
            },
          ].map((item) => (
            <div key={item.label} className="card p-4">
              <p className="text-xs text-slate-500 uppercase tracking-wider mb-1">
                {item.label}
              </p>
              <p className={`text-2xl font-bold ${item.color}`}>
                {item.value}
              </p>
            </div>
          ))}
        </div>

        {/* Attempt timeline */}
        <div className="card mb-8">
          <h2 className="text-lg font-bold text-slate-900 mb-4">
            Attempt timeline
          </h2>
          <div className="relative">
            <div className="absolute left-3 top-3 bottom-3 w-[1px] bg-border-default" />
            <div className="relative z-10 flex flex-col gap-4">
              {STAGE_ORDER.map((stageType) => {
                const stageAttempts = localAttempts.filter(
                  (a) => a.attempt_number - 1 === STAGE_ORDER.indexOf(stageType)
                );
                const stageAttempt = stageAttempts[0];
                const isCompleted = stageAttempt?.status === "completed";
                const isRunning = stageAttempt?.status === "running";
                const color =
                  stageColors[stageAttempt?.status || "pending"];
                return (
                  <div key={stageType} className="flex items-start gap-3">
                    <div className="relative flex-shrink-0 mt-1">
                      <div className="w-8 h-8 rounded-full flex items-center justify-center" style={{ backgroundColor: color, color: "#ffffff" }}>
                        {stageIcons[stageType]}
                      </div>
                      {isCompleted && (
                        <div className="absolute -right-1 -top-1 w-2 h-2 rounded-full bg-[#22c55e]" />
                      )}
                    </div>
                    <div className="flex-1">
                      <div className="flex items-center gap-2 mb-1">
                        <span className={`font-bold text-slate-900 ${isCompleted ? "text-[#22c55e]" : ""}`}>
                          {stageLabels[stageType]}
                        </span>
                        <span
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium border ${isRunning ? "bg-[#0ea5e9]/10 text-[#0ea5e9] border-[#0ea5e9] animate-pulse" : isCompleted ? "bg-[#22c55e]/10 text-[#22c55e] border-[#22c55e]" : "bg-[#94a3b8]/10 text-[#94a3b8] border-[#94a3b8]"}`}
                        >
                          {(stageAttempt?.status ||
                            "pending").charAt(0).toUpperCase() +
                            (stageAttempt?.status || "pending").slice(1) ||
                            "Pending"}
                        </span>
                      </div>
                      {stageAttempt?.result_summary && (
                        <p className="text-sm text-slate-600 pl-8">
                          {stageAttempt.result_summary}
                        </p>
                      )}
                      {stageAttempt && !isCompleted && (
                        <div className="mt-3 flex gap-2">
                          <button
                            onClick={() => loadDiff(stageAttempt.id)}
                            disabled={diffLoading[stageAttempt.id]}
                            className="button button-sm button-secondary text-center"
                          >
                            {diffLoading[stageAttempt.id]
                              ? "Loading diff..."
                              : "View diff"}
                          </button>
                          <button
                            onClick={() => acceptAttempt(stageAttempt.id)}
                            disabled={isRunning || isCompleted}
                            className="flex-1 button button-sm button-secondary text-center"
                          >
                            Accept
                          </button>
                          <button
                            onClick={() => discardAttempt(stageAttempt.id)}
                            disabled={isRunning || isCompleted}
                            className="flex-1 button button-sm button-secondary text-center"
                          >
                            Discard
                          </button>
                        </div>
                      )}
                      {stageAttempt && isCompleted && stageAttempt.id && diffs[stageAttempt.id] && (
                        <div className="mt-3">
                          <p className="text-xs text-slate-500 mb-1">
                            Changed files:
                            {diffs[stageAttempt.id].changed_files.join(", ")}
                          </p>
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
              {localAttempts.length === 0 && (
                <div className="card p-8 text-center">
                  <p className="text-slate-600">No attempts yet.</p>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Diff detail */}
        {Object.entries(diffs).map(([attemptId, diff]) => {
          const attempt = localAttempts.find((a) => a.id === attemptId);
          return (
            <div key={attemptId} className="card mb-8">
              <div className="flex items-center justify-between mb-4">
                <h2 className="text-lg font-bold text-slate-900">
                  Diff for attempt #{attempt?.attempt_number ?? attemptId}
                </h2>
                <button
                  onClick={() => setDiffs((prev) => {
                    const next = { ...prev };
                    delete next[attemptId];
                    return next;
                  })}
                  className="button button-sm button-ghost"
                >
                  Close
                </button>
              </div>
              <div className="flex gap-2 mb-4">
                <span className="text-xs font-medium text-slate-500">
                  Attempt {attempt?.attempt_number ?? "?"}
                </span>
                <span className="text-xs font-medium text-slate-500">
                  Status: {attempt?.status ?? "—"}
                </span>
                <span className="text-xs font-medium text-slate-500">
                  {diff.changed_files.length} file{diff.changed_files.length !== 1 ? "s" : ""}
                </span>
              </div>
              <pre className="p-4 bg-surface-card border border-border-default rounded-md text-sm text-slate-600 overflow-x-auto font-mono">
                {diff.diff}
              </pre>
              <div className="mt-4 flex gap-2">
                <button
                  onClick={() => acceptAttempt(attemptId)}
                  disabled={attempt?.status === "completed"}
                  className="flex-1 button button-sm button-secondary text-center"
                >
                  Accept Attempt
                </button>
                <button
                  onClick={() => discardAttempt(attemptId)}
                  disabled={attempt?.status === "completed"}
                  className="flex-1 button button-sm button-secondary text-center"
                >
                  Discard Attempt
                </button>
              </div>
            </div>
          );
        })}

        {/* Completion */}
        {allCompleted && localAttempts.length > 0 && (
          <div className="card p-6 text-center">
            <div className="text-4xl mb-3">✅</div>
            <h2 className="text-2xl font-bold text-slate-900 mb-2">
              Agent loop complete
            </h2>
            <p className="text-slate-600">
              All attempts finished. {completedAttempts.length} completed,
              {localAttempts.length - completedAttempts.length} not completed.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
