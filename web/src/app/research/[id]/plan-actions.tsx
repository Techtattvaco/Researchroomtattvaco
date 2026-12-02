"use client";

import { useState, useTransition } from "react";
import { generatePlan, reviewPlan, type ActionState } from "@/app/actions";
import { buttonClass } from "@/components/ui";

export function PlanActions({
  sessionId,
  planId,
  reviewStatus,
  canGenerate,
  canReview,
}: {
  sessionId: number;
  planId: number | null;
  reviewStatus: string | null;
  canGenerate: boolean;
  canReview: boolean;
}) {
  const [pending, start] = useTransition();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const run = (label: string, fn: () => Promise<ActionState>) =>
    start(async () => {
      setBusy(label);
      setError(null);
      const res = await fn();
      if (res?.error) setError(res.error);
      setBusy(null);
    });

  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex flex-wrap gap-2">
        {canReview && planId && reviewStatus === "unreviewed" && (
          <>
            <button className={buttonClass.secondary} disabled={pending} onClick={() => run("accept", () => reviewPlan(planId, "accepted"))}>
              {busy === "accept" ? "Accepting…" : "Accept plan"}
            </button>
            <button className={buttonClass.danger} disabled={pending} onClick={() => run("reject", () => reviewPlan(planId, "rejected"))}>
              {busy === "reject" ? "Rejecting…" : "Reject"}
            </button>
          </>
        )}
        {canGenerate && (
          <button className={buttonClass.primary} disabled={pending} onClick={() => run("generate", () => generatePlan(sessionId))}>
            {busy === "generate" ? "Generating… (up to a minute)" : planId ? "Generate new version" : "Generate plan"}
          </button>
        )}
      </div>
      {error && (
        <p role="alert" className="max-w-sm text-right text-sm text-red-700 dark:text-red-300">
          {error}
        </p>
      )}
    </div>
  );
}
