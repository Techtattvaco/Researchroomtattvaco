"use client";

import { useState, useTransition } from "react";
import { decideProposal } from "@/app/actions";
import { buttonClass } from "@/components/ui";

export function ProposalActions({ proposalId }: { proposalId: number }) {
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);

  const decide = (decision: "approve" | "reject") =>
    start(async () => {
      setError(null);
      const res = await decideProposal(proposalId, decision);
      if (res?.error) setError(res.error);
    });

  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex gap-2">
        <button className={buttonClass.primary} disabled={pending} onClick={() => decide("approve")}>
          Approve
        </button>
        <button className={buttonClass.secondary} disabled={pending} onClick={() => decide("reject")}>
          Reject
        </button>
      </div>
      {error && <p role="alert" className="max-w-xs text-right text-xs text-red-700 dark:text-red-300">{error}</p>}
    </div>
  );
}
