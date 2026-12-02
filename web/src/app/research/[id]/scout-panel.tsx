"use client";

import { startResearch } from "@/app/actions";
import { AgentPanel } from "@/components/agent-panel";
import type { RunView } from "@/lib/api";

/** One-click Run research: plan if needed, then the Scout (see AgentPanel). */
export function ScoutPanel({
  sessionId,
  canRun,
  activeRunId,
  lastRun,
}: {
  sessionId: number;
  canRun: boolean;
  activeRunId: number | null;
  lastRun: RunView | null;
}) {
  return (
    <AgentPanel
      start={() => startResearch(sessionId)}
      label="Run research"
      description={
        <>
          Drafts a research plan if there isn&apos;t a usable one, then the Scout searches OpenAlex and proposes
          sources for you to review. Nothing is added or verified without a person.
        </>
      }
      canRun={canRun}
      activeRunId={activeRunId}
      lastRun={lastRun}
    />
  );
}
