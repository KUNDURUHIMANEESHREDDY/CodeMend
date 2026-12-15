"use client";

import { findUser, initials, User } from "../data";

export interface ReviewerPickerProps {
  value: string | null;
  onChange: (userId: string | null) => void;
  disabled?: boolean;
  className?: string;
  size?: "sm" | "md";
}

export function ReviewerPicker({
  value,
  onChange,
  disabled = false,
  className,
  size = "md",
}: ReviewerPickerProps) {
  const selected = value ? findUser(value) : undefined;

  const padding = size === "sm" ? "px-2 py-1" : "px-3 py-1.5";
  const text = size === "sm" ? "text-[10px]" : "text-xs";

  return (
    <button
      className={`
        flex items-center gap-2 w-full ${padding} ${text} font-medium rounded-sm border
        transition-colors
        ${disabled
          ? "border-border-input bg-surface text-text-muted cursor-not-allowed"
          : "border-border bg-surface text-text hover:bg-surface/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"}
        ${className ?? ""}
      `}
      onClick={(e) => {
        e.preventDefault();
        const next = selected ? null : "u-1"; // cycle: empty -> first reviewer -> empty
        onChange(next);
      }}
      aria-label={selected ? `Reviewer: ${selected.name}` : "No reviewer assigned"}
    >
      {selected ? (
        <>
          <span className="flex-shrink-0 rounded-full bg-accent text-on-accent text-[10px] font-bold leading-none w-5 h-5 items-center justify-center">
            {initials(selected.name)}
          </span>
          <span className="truncate">{selected.name}</span>
        </>
      ) : (
        <>
          <span className="flex-shrink-0 text-[10px] text-text-muted">?</span>
          <span className="truncate text-text-muted">Unassigned</span>
        </>
      )}
      <span className="ml-auto flex-shrink-0 text-[10px] text-text-muted">
        {selected ? "change" : "assign"}
      </span>
    </button>
  );
}

export function reviewerAvatar(user: User | undefined, size: "sm" | "md" = "md") {
  const dim = size === "sm" ? "w-5 h-5" : "w-6 h-6";
  const text = size === "sm" ? "text-[10px]" : "text-xs";
  return (
    <span className={`flex-shrink-0 rounded-full bg-accent text-on-accent font-bold leading-none ${dim} ${text} items-center justify-center`}>
      {user ? initials(user.name) : "?"}
    </span>
  );
}
