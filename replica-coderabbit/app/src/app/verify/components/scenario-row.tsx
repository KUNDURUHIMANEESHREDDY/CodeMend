"use client";

import type { Scenario } from "../runs";

interface ScenarioRowProps {
  scenario: Scenario;
}

export function ScenarioRow({ scenario }: ScenarioRowProps) {
  return (
    <tr className="border-b border-border/50">
      <td className="py-3 text-text font-medium">{scenario.name}</td>
      <td className="py-3 text-text-muted">{scenario.duration}</td>
      <td className="py-3">
        <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold border ${
          scenario.status === "passed"
            ? "bg-review-pass/10 text-review-pass border-review-pass/30"
            : scenario.status === "failed"
              ? "bg-review-fail/10 text-review-fail border-review-fail/30"
              : "bg-review-pending/10 text-review-pending border-review-pending/30"
        }`}>
          {scenario.status}
        </span>
      </td>
    </tr>
  );
}
