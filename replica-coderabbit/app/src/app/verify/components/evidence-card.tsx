"use client";

import Link from "next/link";
import type { Evidence } from "../runs";

interface EvidenceCardProps {
  runId: string;
  evidence: Evidence;
}

export function EvidenceCard({ runId, evidence }: EvidenceCardProps) {
  const iconByType: Record<Evidence["type"], string> = {
    video: "▶",
    screenshot: "🖼",
    log: "📄",
  };

  return (
    <Link
      href={`/verify/${runId}/evidence/${evidence.id}`}
      className="card group cursor-pointer"
    >
      <div className="flex items-start justify-between mb-3">
        <span className="text-xs font-medium text-text-muted uppercase tracking-wider">{evidence.type}</span>
        <span className={`text-xs font-semibold border px-2 py-0.5 rounded-full ${
          evidence.status === "passed"
            ? "bg-review-pass/10 text-review-pass border-review-pass/30"
            : evidence.status === "failed"
              ? "bg-review-fail/10 text-review-fail border-review-fail/30"
              : "bg-review-pending/10 text-review-pending border-review-pending/30"
        }`}>
          {evidence.status}
        </span>
      </div>
      <h3 className="font-semibold text-text mb-1">{evidence.name}</h3>
      <p className="text-xs text-text-muted mb-3">{evidence.scenario}</p>
      <div className="flex items-center gap-4 text-xs text-text-muted">
        <span>{iconByType[evidence.type]} {evidence.type}</span>
        {evidence.size && <span>• {evidence.size}</span>}
        {evidence.duration && <span>• {evidence.duration}</span>}
      </div>
    </Link>
  );
}
