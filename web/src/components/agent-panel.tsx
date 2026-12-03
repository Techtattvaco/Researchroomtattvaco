"use client";

import { useEffect, useState, useTransition } from "react";
import { refreshPage, stopRun } from "@/app/actions";
import { Badge, buttonClass, card, ErrorNote, humanize, statusTone } from "./ui";
import type { RunView, StepView } from "@/lib/api";

type RunPart = Omit<RunView, "steps">;

export type StartResult = { runId?: number; error?: string };

/**
 * Starts an agent and shows its timeline live. Progress comes from /api/runs/{id}/events
 * (server-sent events relayed from the API). On reload mid-run, it reattaches to the active run.
 */
export function AgentPanel({
  start: startAgent,
  label,
  description,
  canRun,
  activeRunId,
  lastRun,
}: {
  start: () => Promise<StartResult>;
  label: string;
  description: React.ReactNode;
  canRun: boolean;
  activeRunId: number | null;
  lastRun: RunView | null;
}) {
  const [runId, setRunId] = useState<number | null>(activeRunId);
  const [run, setRun] = useState<RunPart | null>(activeRunId ? null : lastRun);
  const [steps, setSteps] = useState<StepView[]>(activeRunId ? [] : (lastRun?.steps ?? []));
  const [live, setLive] = useState(activeRunId !== null);
  const [elapsed, setElapsed] = useState<number | null>(activeRunId ? 0 : null);
  const [error, setError] = useState<string | null>(null);
  const [pending, start] = useTransition();

  useEffect(() => {
    if (runId === null) return;
    const startedAt = Date.now();
    const timer = setInterval(() => setElapsed(Math.round((Date.now() - startedAt) / 1000)), 1000);
    const source = new EventSource(`/api/runs/${runId}/events`);
    source.addEventListener("step", (e) => {
      const step = JSON.parse((e as MessageEvent).data) as StepView;
      setSteps((prev) => (prev.some((s) => s.seq === step.seq) ? prev : [...prev, step]));
      if (step.data.event === "plan_ready") void refreshPage(); // show the new plan while the Scout runs
    });
    source.addEventListener("run", (e) => setRun(JSON.parse((e as MessageEvent).data)));
    source.addEventListener("done", (e) => {
      if (JSON.parse((e as MessageEvent).data).stale) {
        setError("This run was cut off (the server restarted) and won't finish. You can start it again.");
      }
      source.close();
      clearInterval(timer);
      setLive(false);
      setRunId(null);
      void refreshPage(); // show the new proposals
    });
    source.onerror = () => {
      // EventSource reconnects by itself; a closed stream after an error means the relay refused.
      if (source.readyState === EventSource.CLOSED) {
        setError("Lost the connection to this run. Reload the page to see where it got to.");
        clearInterval(timer);
        setLive(false);
      }
    };
    return () => {
      source.close();
      clearInterval(timer);
    };
  }, [runId]);

  const begin = () =>
    start(async () => {
      setError(null);
      const res = await startAgent();
      if (res.error) setError(res.error);
      else if (res.runId) {
        setRun(null);
        setSteps([]);
        setElapsed(0);
        setLive(true);
        setRunId(res.runId);
      }
    });

  const stop = () =>
    start(async () => {
      if (runId === null) return;
      const res = await stopRun(runId);
      if (res?.error) setError(res.error);
    });

  return (
    <div>
      <div className="flex flex-wrap items-center gap-3">
        {canRun && !live && (
          <button className={buttonClass.primary} disabled={pending} onClick={begin}>
            {pending ? "Starting…" : label}
          </button>
        )}
        {live && (
          <button className={buttonClass.danger} disabled={pending || run?.status === "stop_requested"} onClick={stop}>
            {run?.status === "stop_requested" ? "Stopping…" : "Stop"}
          </button>
        )}
        <p className="text-sm text-zinc-600 dark:text-zinc-400">{description}</p>
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}

      {(run || live) && (
        <div className={`mt-4 p-4 ${card}`} aria-live="polite">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            {run && <Badge tone={statusTone(run.status)}>{humanize(run.status)}</Badge>}
            <span className="text-zinc-600 dark:text-zinc-400">
              {run ? `Run #${run.id} · step ${run.steps_used}/${run.max_steps} · ${run.tokens_used.toLocaleString()} tokens` : "Starting"}
              {live && elapsed !== null && ` · ${elapsed}s`}
            </span>
            {live && <span className="h-2 w-2 animate-pulse rounded-full bg-sky-500" aria-label="live" />}
          </div>
          <ol className="mt-3 space-y-1.5 text-sm">
            {steps.map((s) => (
              <StepLine key={s.seq} step={s} />
            ))}
            {live && steps.length === 0 && <li className="text-zinc-500">Starting…</li>}
          </ol>
          {run?.summary && !live && (
            <p className="mt-3 border-t border-zinc-200 pt-3 text-sm dark:border-zinc-800">{run.summary}</p>
          )}
          {run?.error && !live && <ErrorNote>{run.error}</ErrorNote>}
        </div>
      )}
    </div>
  );
}

function StepLine({ step }: { step: StepView }) {
  const d = step.data as Record<string, unknown>;
  const args = (d.arguments ?? {}) as Record<string, unknown>;
  let icon = "•";
  let text: string;
  switch (step.kind) {
    case "model_call": {
      const calls = (d.tool_calls as string[] | undefined) ?? [];
      icon = "◆";
      text = calls.length ? `Decided: ${calls.map(humanize).join(", ")}` : "Thinking…";
      if (step.latency_ms) text += ` (${(step.latency_ms / 1000).toFixed(1)}s)`;
      break;
    }
    case "tool_call":
      if (step.tool_name === "search_sources") {
        icon = "🔎";
        text = `Searched “${String(args.query ?? "")}”`;
      } else if (step.tool_name === "propose_source") {
        icon = "＋";
        text = `${refusedResult(d) ? "Proposal refused" : "Proposed"} ${String(args.source_id ?? "")}: ${String(args.reason ?? "")}`;
      } else if (step.tool_name === "search_recent") {
        icon = "🔎";
        text = `Searched recent work for “${String(args.query ?? "")}”`;
      } else if (step.tool_name === "propose_subject") {
        icon = "💡";
        text = `${refusedResult(d) ? "Subject idea refused" : "Proposed a subject idea"}: ${clip(String(args.title ?? ""), 140)}`;
      } else if (step.tool_name === "search_passages") {
        icon = "🔎";
        text = `Searched documents for “${String(args.query ?? "")}”`;
      } else if (step.tool_name === "read_passage") {
        icon = "📖";
        text = `Read passage ${String(args.passage_id ?? "")}`;
      } else if (step.tool_name === "propose_evidence") {
        icon = "＋";
        text = `${refusedResult(d) ? "Quote refused" : "Proposed quote"}: “${clip(String(args.quote ?? ""), 140)}”`;
      } else if (step.tool_name === "list_evidence" || step.tool_name === "list_claims") {
        icon = "📋";
        text = step.tool_name === "list_evidence" ? "Reviewed the recorded evidence" : "Reviewed existing claims";
      } else if (step.tool_name === "propose_claim") {
        icon = "＋";
        text = `${refusedResult(d) ? "Claim refused" : "Proposed claim"}: ${clip(String(args.claim_text ?? ""), 160)}`;
      } else if (step.tool_name === "flag_contradiction") {
        icon = "⚠";
        text = `${refusedResult(d) ? "Contradiction refused" : "Flagged a contradiction"}: ${clip(String(args.explanation ?? ""), 160)}`;
      } else {
        text = `${humanize(step.tool_name ?? "tool")}`;
      }
      break;
    case "finish": {
      icon = "✓";
      const saved = d.recorded as { proposals?: number; candidates?: number } | undefined;
      const recorded = saved?.proposals;
      text =
        saved?.candidates !== undefined
          ? `Finished with ${saved.candidates} candidate${saved.candidates === 1 ? "" : "s"} for the Discovery Feed`
          : `Finished${recorded !== undefined ? ` with ${recorded} proposal${recorded === 1 ? "" : "s"}` : ""}`;
      const report = (d.report ?? {}) as { gaps?: string[]; open_questions?: string[] };
      const gaps = [...(report.gaps ?? []), ...(report.open_questions ?? [])].filter(Boolean);
      if (gaps.length) text += `. Gaps: ${gaps.join("; ")}`;
      break;
    }
    case "error":
      icon = "!";
      text = String(d.message ?? "Error");
      break;
    default:
      icon = "–";
      text = String(d.message ?? humanize(step.kind));
  }
  return (
    <li className={`flex gap-2 ${step.kind === "error" ? "text-red-700 dark:text-red-300" : ""}`}>
      <span aria-hidden className="w-5 shrink-0 text-center text-zinc-500">
        {icon}
      </span>
      <span>{text}</span>
    </li>
  );
}

const refusedResult = (d: Record<string, unknown>) => typeof d.result === "string" && d.result.includes('"error"');
const clip = (text: string, n: number) => (text.length > n ? `${text.slice(0, n)}…` : text);
