"use client";

import Link from "next/link";
import { priorityBadgeClass, priorityLabel, PullRequest, TriageItem, users } from "../data";
import { ReviewerPicker, reviewerAvatar } from "./reviewer-picker";

export interface PrCardProps {
  item: TriageItem;
  pr: PullRequest;
  onReviewerChange?: (userId: string | null) => void;
  skipBotComments?: boolean;
  onSkipBotCommentsChange?: (checked: boolean) => void;
  className?: string;
}

export function PrCard({ item, pr, onReviewerChange, skipBotComments, onSkipBotCommentsChange, className }: PrCardProps) {
  const suggestedReviewer = item.suggested_reviewer_id;

  const stale = item.staleness_flag ? (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm text-[10px] font-medium text-warning bg-warning/10 border border-warning/20">
      Stale
    </span>
  ) : null;

  const overlap = item.overlap_flag ? (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm text-[10px] font-medium text-danger bg-danger/10 border border-danger/20">
      Overlap
    </span>
  ) : null;

  const skipBot = item.skipBotComments ? (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm text-[10px] font-medium text-info bg-info/10 border border-info/20">
      Skip bot comments
    </span>
  ) : null;

  const ciColor =
    pr.ci_status === "passing"
      ? "text-[#19d59e]"
      : pr.ci_status === "failing"
        ? "text-[#fb540c]"
        : "text-[#f59e0b]";

  return (
    <article
      className={`
        card flex flex-col gap-4 group cursor-pointer
        hover:border-[#fb540c]/50 transition-colors
        ${className ?? ""}
      `}
    >
      <Link
        href={`/org/acme/demo-repo/pr/${pr.number}`}
        className="flex flex-col gap-3"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex-1">
            <h3 className="text-lg font-medium text-text leading-[1.17]">{pr.title}</h3>
            <p className="text-[10px] text-text-muted truncate leading-relaxed">
              #{pr.number} • {pr.author_login} → {pr.base_branch}
            </p>
          </div>
          <div className="flex flex-col items-end gap-2">
            <span
              className={`inline-flex items-center justify-center rounded-full px-2 py-0.5 text-[10px] font-bold border ${priorityBadgeClass(item.priority_score)}`}
            >
              {priorityLabel(item.priority_score)}
            </span>
            {stale}
            {overlap}
            {skipBot}
          </div>
        </div>

        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-2">
            <span className="text-[10px] font-medium text-text-muted uppercase tracking-tighter">
              CI
            </span>
            <span className={`text-xs font-medium ${ciColor}`}>
              {pr.ci_status === "running" ? "Running" : pr.ci_status.charAt(0).toUpperCase() + pr.ci_status.slice(1)}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <span className="text-[10px] font-medium text-text-muted uppercase tracking-tighter">
              Review
            </span>
            <span className="text-xs font-medium text-text-muted">
              {pr.review_verdict.charAt(0).toUpperCase() + pr.review_verdict.slice(1)}
            </span>
          </div>
        </div>
      </Link>

      <div className="border-t border-border/50 pt-4 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 flex-shrink-0">
          {suggestedReviewer ? reviewerAvatar(findReviewer(suggestedReviewer), "sm") : (
            <span className="w-8 h-8 rounded-full bg-surface flex items-center justify-center text-[10px] text-text-muted">?</span>
          )}
          <span className="text-[10px] text-text-muted truncate max-w-[120px] leading-none">
            {suggestedReviewer ? findReviewer(suggestedReviewer)?.name ?? "Unassigned" : "Unassigned"}
          </span>
        </div>
        {onReviewerChange ? (
          <ReviewerPicker value={item.suggested_reviewer_id ?? null} onChange={onReviewerChange} size="sm" />
        ) : null}
        {onSkipBotCommentsChange ? (
          <button
            type="button"
            onClick={() => onSkipBotCommentsChange(!skipBotComments)}
            className="btn-ghost btn-sm text-[10px] font-medium rounded border border-border px-3 py-1 hover:bg-surface/50"
            aria-pressed={skipBotComments}
          >
            {skipBotComments ? "Skip bot comments: on" : "Skip bot comments: off"}
          </button>
        ) : null}
      </div>
    </article>
  );
}

function findReviewer(id: string) {
  return users.find((u) => u.id === id);
}
