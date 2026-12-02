"use client";

import { startAnalyst, startReader } from "@/app/actions";
import { AgentPanel } from "@/components/agent-panel";
import type { RunView } from "@/lib/api";

type Props = { sessionId: number; canRun: boolean; activeRunId: number | null; lastRun: RunView | null };

export function ReaderPanel({ sessionId, ...rest }: Props) {
  return (
    <AgentPanel
      start={() => startReader(sessionId)}
      label="Run the Reader"
      description="Reads the uploaded documents and proposes exact quotes, with page references, for you to review. Quotes are checked word for word against the document."
      {...rest}
    />
  );
}

export function AnalystPanel({ sessionId, ...rest }: Props) {
  return (
    <AgentPanel
      start={() => startAnalyst(sessionId)}
      label="Run the Analyst"
      description="Studies the recorded evidence, proposes claims it supports and flags contradictions. Approved claims start as pending review; only a person can verify them."
      {...rest}
    />
  );
}
