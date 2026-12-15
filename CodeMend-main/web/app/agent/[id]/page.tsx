"use client";

import { useEffect, useState } from "react";
import { repairTasks, type RepairTask, type RepairAttempt } from "@/lib/api";
import AgentView from "./agent-view";

export default function AgentPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const [task, setTask] = useState<RepairTask | null>(null);
  const [attempts, setAttempts] = useState<RepairAttempt[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const { id: taskId } = await params;
        setLoading(true);
        setError(null);
        const [t, as] = await Promise.all([
          repairTasks.getRepairTask(taskId),
          repairTasks.listAttempts(taskId),
        ]);
        if (cancelled) return;
        setTask(t);
        setAttempts(as);
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : "Failed to load agent task");
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    load();
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) return (
    <div className="min-h-screen bg-surface-page text-slate-900 p-6">
      <div className="max-w-4xl mx-auto">
        <h1 className="text-3xl font-bold text-slate-900">Agent Loop</h1>
        <div className="card animate-pulse h-64" />
      </div>
    </div>
  );

  if (error) return (
    <div className="min-h-screen bg-surface-page text-slate-900 p-6">
      <div className="max-w-4xl mx-auto">
        <h1 className="text-3xl font-bold text-slate-900">Agent Loop</h1>
        <div className="card text-center py-16">
          <p className="text-red-600">{error}</p>
          <button
            onClick={() => {
              setError(null);
              setLoading(true);
            }}
            className="button button-secondary mt-4"
          >
            Retry
          </button>
        </div>
      </div>
    </div>
  );

  if (!task) return (
    <div className="min-h-screen bg-surface-page text-slate-900 p-6">
      <div className="max-w-4xl mx-auto">
        <h1 className="text-3xl font-bold text-slate-900">Agent Loop</h1>
        <div className="card text-center py-16">
          <p className="text-slate-600">Task not found</p>
        </div>
      </div>
    </div>
  );

  return <AgentView task={task} attempts={attempts} taskId={task.id} />;
}
