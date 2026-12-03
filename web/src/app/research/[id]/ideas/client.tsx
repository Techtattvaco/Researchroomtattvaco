"use client";

import { useState } from "react";
import { startIdeation } from "@/app/actions";
import { AgentPanel } from "@/components/agent-panel";
import { humanize } from "@/components/ui";
import type { RunView } from "@/lib/api";

export function IdeationPanel(props: { sessionId: number; formats: string[]; canRun: boolean; activeRunId: number | null; lastRun: RunView | null }) {
  const { sessionId, formats, ...rest } = props;
  const [chosen, setChosen] = useState<string[]>([]);
  return (
    <div className="space-y-3">
      {props.canRun && (
        <fieldset className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
          <legend className="mb-1 text-xs text-zinc-500">Formats (none = any)</legend>
          {formats.map((f) => (
            <label key={f} className="flex items-center gap-1">
              <input
                type="checkbox"
                checked={chosen.includes(f)}
                onChange={(e) => setChosen((c) => (e.target.checked ? [...c, f] : c.filter((x) => x !== f)))}
              />
              {humanize(f)}
            </label>
          ))}
        </fieldset>
      )}
      <AgentPanel
        start={() => startIdeation(sessionId, chosen)}
        label="Run Ideation"
        description="Develops distinct concepts from the verified claims. Every story element is labelled fact, interpretation, hypothesis or invention; code refuses facts that aren't backed by a supported claim."
        {...rest}
      />
    </div>
  );
}
