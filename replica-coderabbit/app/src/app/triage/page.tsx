"use client";

import { useCallback, useState } from "react";
import { COLUMN_ORDER, COLUMN_TITLES, TriageColumn, triageItems, pullRequests, findPr } from "./data";
import { PrCard } from "./components/pr-card";

const EMPTY_MESSAGE = "No PRs";

export default function TriageBoard() {
  const [reviewerOverrides, setReviewerOverrides] = useState<Record<string, string | null>>({});
  const [skipBotComments, setSkipBotComments] = useState<Record<string, boolean>>(
    Object.fromEntries(triageItems.map((ti) => [ti.id, !!ti.skipBotComments]))
  );

  const handleSkipBotCommentsChange = useCallback(
    async (itemId: string, checked: boolean) => {
      setSkipBotComments((prev) => ({ ...prev, [itemId]: checked }));
      try {
        const res = await fetch(`/api/triage/${itemId}/skip-bot-comments`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ skipBotComments: checked }),
        });
        if (!res.ok) {
          setSkipBotComments((prev) => ({ ...prev, [itemId]: !checked }));
        }
      } catch {
        setSkipBotComments((prev) => ({ ...prev, [itemId]: !checked }));
      }
    },
    []
  );

  const itemsByColumn = COLUMN_ORDER.reduce<Record<TriageColumn, string[]>>((acc, col) => {
    acc[col] = triageItems.filter((ti) => ti.column === col).map((ti) => ti.id);
    return acc;
  }, {} as Record<TriageColumn, string[]>);

  const handleReviewerChange = (itemId: string, userId: string | null) => {
    setReviewerOverrides((prev) => ({ ...prev, [itemId]: userId }));
  };

  const effectiveReviewer = (itemId: string): string | null =>
    reviewerOverrides[itemId] ?? triageItems.find((ti) => ti.id === itemId)?.suggested_reviewer_id ?? null;

  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-7xl mx-auto">
        <div className="flex flex-col md:flex-row md:items-start justify-between gap-[30px] mb-[48px]">
          <div>
            <h1 className="text-3xl font-medium text-text">Triage board</h1>
            <p className="text-base text-text-muted mt-2 leading-relaxed">
              Prioritize PRs by value &amp; risk. Change reviewer assignment per card.
            </p>
          </div>
          <div className="flex items-center gap-[16px]">
            <button className="btn-ghost btn-sm text-text-muted hover:text-text">Filter</button>
            <button className="btn-primary btn-sm">New review</button>
          </div>
        </div>

        <div className="flex flex-col gap-[48px]">
          {COLUMN_ORDER.map((column) => {
            const items = itemsByColumn[column];
            return (
              <div key={column} className="card">
                <div className="flex items-center justify-between px-4 py-4 border-b border-border">
                  <h2 className="text-lg font-medium text-text">{COLUMN_TITLES[column]}</h2>
                  <span className="text-[10px] font-medium text-text-muted uppercase tracking-tighter">
                    {items.length}
                  </span>
                </div>
                <div className="p-4 space-y-4">
                  {items.length === 0 ? (
                    <div className="text-center py-8">
                      <p className="text-base text-text-muted">No PRs</p>
                    </div>
                  ) : (
                    items.map((itemId) => {
                      const item = triageItems.find((ti) => ti.id === itemId)!;
                      const pr = findPr(item.pr_id);
                      if (!pr) return null;
                      return (
                        <PrCard
                          key={itemId}
                          item={item}
                          pr={pr}
                          onReviewerChange={(userId) => handleReviewerChange(itemId, userId)}
                          skipBotComments={skipBotComments[itemId] ?? item.skipBotComments ?? false}
                          onSkipBotCommentsChange={(checked: boolean) =>
                            handleSkipBotCommentsChange(itemId, checked)
                          }
                        />
                      );
                    })
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
