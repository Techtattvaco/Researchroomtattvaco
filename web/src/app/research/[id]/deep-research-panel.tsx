"use client";

import { startDeepResearch } from "@/app/actions";
import { AgentPanel } from "@/components/agent-panel";
import type { RunView } from "@/lib/api";

export function DeepResearchPanel({ sessionId, ...rest }: { sessionId: number; canRun: boolean; activeRunId: number | null; lastRun: RunView | null }) {
  return (
    <AgentPanel
      start={() => startDeepResearch(sessionId)}
      label="Run Deep research"
      description="Plans, finds sources, fetches their open-access full texts, reads them for exact quotes and writes a cited research brief. Takes several minutes; keeps going if you close this page. You review the quotes at the end."
      {...rest}
    />
  );
}
