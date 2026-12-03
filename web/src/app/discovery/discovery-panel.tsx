"use client";

import { startDiscovery } from "@/app/actions";
import { AgentPanel } from "@/components/agent-panel";
import type { RunView } from "@/lib/api";

export function DiscoveryPanel({ activeRunId, lastRun }: { activeRunId: number | null; lastRun: RunView | null }) {
  return (
    <AgentPanel
      start={startDiscovery}
      label="Run Discovery"
      description="Runs tonight's search now, as you. It keeps going if you close this page."
      canRun
      activeRunId={activeRunId}
      lastRun={lastRun}
    />
  );
}
