"use client";

import { useEffect, useState } from "react";
import AgentView from "./agent-view";

export default function AgentPage({ params }: { params: Promise<{ id: string }> }) {
  const [id, setId] = useState<string | null>(null);
  const [session, setSession] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const load = async () => {
      const { id: pid } = await params;
      setId(pid);
      const res = await fetch(`/api/agent/sessions/${pid}`);
      const json = await res.json();
      setSession(json.session || null);
      setLoading(false);
    };
    load();
  }, []);

  if (loading) return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-4xl mx-auto">
        <h1 className="text-4xl font-bold text-text">Agent loop</h1>
        <div className="card animate-pulse h-64" />
      </div>
    </div>
  );

  if (!session) return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-4xl mx-auto">
        <h1 className="text-4xl font-bold text-text">Agent loop</h1>
        <div className="card text-center py-16">
          <p className="text-text-muted">Session not found</p>
        </div>
      </div>
    </div>
  );

  return <AgentView session={session} sessionId={id || ""} />;
}
