"use strict";

export function Header() {
  return (
    <header className="header h-16 border-b border-border bg-bg flex items-center justify-between px-5">
      <div className="flex items-center gap-4">
        <span className="text-xs font-medium text-text-muted uppercase tracking-tighter">
          PullWise
        </span>
        <span className="h-4 w-px bg-border mx-2 hidden md:block" />
        <span className="text-[11px] font-medium text-text-muted font-mono">Review queue • 3 open</span>
      </div>
      <div className="flex items-center gap-3">
        <button className="btn-ghost btn-sm text-text-muted hover:text-text">
          Notify
        </button>
        <button className="btn-primary btn-sm">
          New review
        </button>
      </div>
    </header>
  );
}
