"use strict";

import type { LogLine } from "../runs";

const LEVEL_COLOR: Record<LogLine["level"], string> = {
  info: "text-text-muted",
  warn: "text-warning",
  error: "text-danger",
};

interface LogViewerProps {
  lines: LogLine[];
}

export function LogViewer({ lines }: LogViewerProps) {
  return (
    <div className="card rounded-lg overflow-hidden">
      <div className="bg-surface-elevated border-b border-border px-4 py-2 text-xs font-medium text-text-muted flex justify-between items-center">
        <span>Console output</span>
        <span>{lines.length} line{lines.length !== 1 ? "s" : ""}</span>
      </div>
      <div className="p-4 font-mono text-xs overflow-x-auto max-h-[60vh] overflow-y-auto">
        <table className="w-full text-left">
          <tbody>
            {lines.map((line) => (
              <tr key={line.n} className="border-b border-border/50 hover:bg-surface/30 transition-colors">
                <td className="w-10 pr-3 text-right select-none text-text-muted">
                  {line.n}
                </td>
                <td className={LEVEL_COLOR[line.level]}>{line.text}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
