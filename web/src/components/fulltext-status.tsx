"use client";

import { useEffect, useState, useTransition } from "react";
import { findFullText, refreshPage } from "@/app/actions";
import type { SessionSource } from "@/lib/api";
import { Badge, type Tone } from "./ui";

const LABEL: Record<NonNullable<SessionSource["fulltext_status"]>, [string, Tone]> = {
  queued: ["Looking for an open-access copy…", "info"],
  fetched: ["Full text attached", "good"],
  not_available: ["No open-access copy", "warn"],
  failed: ["Full-text search failed", "bad"],
};

/** A source's automatic full text: status, where the copy came from or why there is none, and a
 *  button to look again. Refreshes the page while a search is running. */
export function FullTextStatus({ sessionId, source, canWrite }: { sessionId: number; source: SessionSource; canWrite: boolean }) {
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const status = source.fulltext_status;

  useEffect(() => {
    if (status !== "queued") return;
    const timer = setInterval(() => void refreshPage(), 5000);
    return () => clearInterval(timer);
  }, [status]);

  const look = () =>
    start(async () => {
      setError(null);
      const res = await findFullText(sessionId, source.source_id);
      if (res?.error) setError(res.error);
    });

  return (
    <div className="mt-1 flex flex-wrap items-center gap-2 text-xs">
      {status && <Badge tone={LABEL[status][1]}>{LABEL[status][0]}</Badge>}
      {status === "fetched" && source.fulltext_url && (
        <a href={source.fulltext_url} target="_blank" rel="noopener noreferrer" className="text-zinc-500 hover:underline">
          copy
        </a>
      )}
      {source.fulltext_note && status !== "queued" && <span className="text-zinc-500">{source.fulltext_note}</span>}
      {canWrite && status !== "queued" && status !== "fetched" && (
        <button type="button" onClick={look} disabled={pending} className="rounded border border-zinc-300 px-2 py-0.5 hover:bg-zinc-100 disabled:opacity-50 dark:border-zinc-700 dark:hover:bg-zinc-800">
          {pending ? "Queueing…" : status ? "Look again" : "Find full text"}
        </button>
      )}
      {error && <span className="text-red-700 dark:text-red-300">{error}</span>}
    </div>
  );
}
