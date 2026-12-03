"use client";

import Link from "next/link";
import { useState, useTransition } from "react";
import { decideDiscovery } from "@/app/actions";
import { Badge, buttonClass, ErrorNote, humanize, statusTone } from "@/components/ui";
import type { DiscoveryItem, DiscoveryWork, SessionChoice } from "@/lib/api";

export function DiscoveryCard({
  item,
  canDecide,
  sessions,
}: {
  item: DiscoveryItem;
  canDecide: boolean;
  sessions: SessionChoice[];
}) {
  const [target, setTarget] = useState<string>(item.research_session_id ? String(item.research_session_id) : "");
  const [error, setError] = useState<string | null>(null);
  const [pending, start] = useTransition();
  const undecided = item.status === "candidate" || item.status === "under_review";

  const decide = (decision: "approve" | "reject") =>
    start(async () => {
      setError(null);
      const sid = decision === "approve" && item.kind === "source" && target ? Number(target) : null;
      const res = await decideDiscovery(item.id, decision, sid);
      if (res?.error) setError(res.error);
    });

  return (
    <li className="px-4 py-4 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={item.kind === "subject" ? "info" : "neutral"}>
          {item.kind === "subject" ? "Subject idea" : item.kind === "source" ? "New source" : "Discovery"}
        </Badge>
        {!undecided && <Badge tone={statusTone(item.status)}>{humanize(item.status)}</Badge>}
        <span className="text-xs text-zinc-500">{new Date(item.created_at).toLocaleDateString()}</span>
      </div>
      <h3 className="mt-1 font-medium">{item.kind === "source" ? <WorkTitle work={item.works[0]} fallback={item.title} /> : item.title}</h3>
      {item.kind === "source" && item.works[0] && <WorkMeta work={item.works[0]} />}
      {item.summary && <p className="mt-1 text-zinc-700 dark:text-zinc-300">{item.summary}</p>}
      {item.rationale && (
        <p className="mt-1 text-zinc-700 dark:text-zinc-300">
          <span className="text-xs font-medium uppercase tracking-wide text-zinc-500">Why: </span>
          {item.rationale}
        </p>
      )}
      {item.kind === "source" && item.session_title && (
        <p className="mt-1 text-xs text-zinc-500">
          For{" "}
          <Link href={`/research/${item.research_session_id}`} className="underline">
            {item.session_title}
          </Link>
        </p>
      )}
      {item.kind === "subject" && item.works.length > 0 && (
        <div className="mt-2">
          <p className="text-xs font-medium uppercase tracking-wide text-zinc-500">Backed by</p>
          <ul className="ml-5 mt-1 list-disc space-y-0.5">
            {item.works.map((w) => (
              <li key={w.external_id}>
                <WorkTitle work={w} fallback={w.title} /> <WorkMeta work={w} inline />
              </li>
            ))}
          </ul>
        </div>
      )}
      {item.review_note && <p className="mt-1 text-xs text-zinc-500">Note: {item.review_note}</p>}
      {item.result_ref?.startsWith("source:") && item.research_session_id && (
        <p className="mt-1 text-xs text-zinc-500">Added as a source to the session.</p>
      )}

      {canDecide && undecided && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {item.kind === "source" && (
            <label className="flex items-center gap-1 text-xs text-zinc-600 dark:text-zinc-400">
              Add to
              <select
                value={target}
                onChange={(e) => setTarget(e.target.value)}
                className="rounded-md border border-zinc-300 bg-transparent px-2 py-1 text-xs dark:border-zinc-700"
              >
                <option value="">don&apos;t add (just approve)</option>
                {sessions.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.title}
                  </option>
                ))}
              </select>
            </label>
          )}
          <button className={buttonClass.primary} disabled={pending} onClick={() => decide("approve")}>
            Approve
          </button>
          <button className={buttonClass.secondary} disabled={pending} onClick={() => decide("reject")}>
            Reject
          </button>
        </div>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </li>
  );
}

function WorkTitle({ work, fallback }: { work?: DiscoveryWork; fallback: string }) {
  const url = work?.landing_url ?? work?.open_access_url ?? (work?.doi ? `https://doi.org/${work.doi}` : null);
  const title = work?.title ?? fallback;
  return url ? (
    <a href={url} target="_blank" rel="noopener noreferrer" className="hover:underline">
      {title}
    </a>
  ) : (
    <span>{title}</span>
  );
}

function WorkMeta({ work, inline = false }: { work: DiscoveryWork; inline?: boolean }) {
  const text = [work.authors.slice(0, 2).join(", "), work.publication_date ?? work.publication_year, work.venue]
    .filter(Boolean)
    .join(" · ");
  if (!text) return null;
  return inline ? <span className="text-xs text-zinc-500">({text})</span> : <p className="mt-0.5 text-xs text-zinc-500">{text}</p>;
}
