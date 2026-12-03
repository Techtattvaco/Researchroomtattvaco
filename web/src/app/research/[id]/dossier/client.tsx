"use client";

import { useActionState } from "react";
import { saveDossier, startWriter, type ActionState } from "@/app/actions";
import { AgentPanel } from "@/components/agent-panel";
import { buttonClass, ErrorNote } from "@/components/ui";
import type { RunView } from "@/lib/api";

export function WriterPanel(props: { sessionId: number; canRun: boolean; activeRunId: number | null; lastRun: RunView | null }) {
  const { sessionId, ...rest } = props;
  return (
    <AgentPanel
      start={() => startWriter(sessionId)}
      label="Run the Writer"
      description="Drafts short narrative sections from the verified claims only; every sentence names the claims it rests on. An editor decides what goes into the dossier."
      {...rest}
    />
  );
}

export function SaveDossierForm({ sessionId }: { sessionId: number }) {
  const [state, action, pending] = useActionState<ActionState, FormData>(saveDossier.bind(null, sessionId), null);
  return (
    <form action={action} className="flex flex-wrap items-end gap-2 text-sm">
      <label className="flex flex-col gap-1">
        <span className="font-medium">What changed</span>
        <input name="change_summary" maxLength={1000} placeholder="Optional" className="w-72 rounded-md border border-zinc-300 bg-white px-2 py-1.5 dark:border-zinc-700 dark:bg-zinc-900" />
      </label>
      <button className={buttonClass.primary} disabled={pending}>{pending ? "Saving…" : "Save new version"}</button>
      {state?.error && <div className="w-full"><ErrorNote>{state.error}</ErrorNote></div>}
    </form>
  );
}
