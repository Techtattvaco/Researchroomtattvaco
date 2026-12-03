import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { setIdeaStatus } from "@/app/actions";
import { ActionButton } from "@/components/action-button";
import { AppHeader } from "@/components/app-header";
import { Badge, card, Empty, ErrorNote, humanize, Section, type Tone } from "@/components/ui";
import { apiGet, getMe, type Idea, type IdeaLab, type RunView, type SessionDetail } from "@/lib/api";
import { IdeationPanel } from "./client";

type Params = Promise<{ id: string }>;
const ACTIVE = new Set(["queued", "running", "stop_requested"]);
const LABELS: [string, string, Tone][] = [
  ["verified_fact", "Grounded in verified research", "good"],
  ["supported_interpretation", "Interpretation of verified research", "info"],
  ["unverified_claim", "Not established", "warn"],
  ["creative_hypothesis", "Creative hypothesis", "neutral"],
  ["fictional_invention", "Fictional invention", "neutral"],
];
const STATUS_ACTIONS: [string, string][] = [
  ["shortlisted", "Shortlist"], ["in_development", "In development"], ["parked", "Park"], ["rejected", "Reject"],
];

export default function IdeaLabPage({ params }: { params: Params }) {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <AppHeader />
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}>
        <Lab params={params} />
      </Suspense>
    </div>
  );
}

async function Lab({ params }: { params: Params }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const sid = Number(id);
  const [me, detail, lab, runs] = await Promise.all([
    getMe(),
    apiGet<{ session: SessionDetail }>(`/research/sessions/${sid}`),
    apiGet<IdeaLab>(`/research/sessions/${sid}/ideas`),
    apiGet<RunView[]>(`/agent-runs?session_id=${sid}`),
  ]);
  if (!detail.ok) {
    if (detail.error.status === 404) notFound();
    return <ErrorNote>{detail.error.message}</ErrorNote>;
  }
  const can = (p: string) => me.ok && me.data.permissions.includes(p);
  const ideationRuns = (runs.ok ? runs.data : []).filter((r) => r.agent === "ideation");

  return (
    <main>
      <Link href={`/research/${sid}`} className="text-sm text-zinc-600 hover:underline dark:text-zinc-400">
        ← {detail.data.session.title}
      </Link>
      <h1 className="mt-3 text-2xl font-semibold">Idea Lab</h1>
      <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">
        Creative content, not historical record. Only elements marked as grounded in verified research rest on supported claims.
      </p>

      <Section title="Ideation">
        {lab.ok && lab.data.supported_claims === 0 ? (
          <Empty>Verify at least one claim as supported first; Ideation works only from verified research.</Empty>
        ) : (
          <IdeationPanel
            sessionId={sid}
            formats={lab.ok ? lab.data.formats : []}
            canRun={can("research.write")}
            activeRunId={ideationRuns.find((r) => ACTIVE.has(r.status))?.id ?? null}
            lastRun={ideationRuns.find((r) => !ACTIVE.has(r.status)) ?? null}
          />
        )}
      </Section>

      <Section title={`Concepts${lab.ok ? ` (${lab.data.ideas.length})` : ""}`}>
        {!lab.ok ? (
          <ErrorNote>{lab.error.message}</ErrorNote>
        ) : lab.data.ideas.length === 0 ? (
          <Empty>No concepts yet.</Empty>
        ) : (
          <ul className="space-y-4">
            {lab.data.ideas.map((idea) => (
              <IdeaCard key={idea.id} idea={idea} canDecide={can("editorial.decide")} />
            ))}
          </ul>
        )}
      </Section>
    </main>
  );
}

function IdeaCard({ idea, canDecide }: { idea: Idea; canDecide: boolean }) {
  return (
    <li className={`p-4 text-sm ${card}`}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-base font-semibold">{idea.title}</h3>
        <Badge>{humanize(idea.creative_status)}</Badge>
        <span className="text-xs text-zinc-500">
          {humanize(idea.format)} · story opportunity {idea.score ?? "?"}/100 ({idea.band})
        </span>
      </div>
      {idea.logline && <p className="mt-1 italic">{idea.logline}</p>}
      {idea.synopsis && <p className="mt-2 text-zinc-700 dark:text-zinc-300">{idea.synopsis}</p>}
      <div className="mt-3 space-y-2">
        {LABELS.map(([label, heading, tone]) => {
          const items = idea.elements.filter((e) => e.effective_label === label);
          if (!items.length) return null;
          return (
            <div key={label}>
              <Badge tone={tone}>{heading}</Badge>
              <ul className="ml-5 mt-1 list-disc">
                {items.map((e, i) => (
                  <li key={i}>
                    {e.text}
                    {e.claims.length > 0 && <span className="text-xs text-zinc-500"> (claims {e.claims.map((c) => c.id).join(", ")})</span>}
                    {e.problem && <span className="block text-xs text-amber-700 dark:text-amber-300">{e.problem}</span>}
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
      {idea.integrity_warnings.length > 0 && (
        <ul className="mt-2 text-xs text-amber-700 dark:text-amber-300">
          {idea.integrity_warnings.map((w, i) => <li key={i}>⚠ {w}</li>)}
        </ul>
      )}
      {idea.sensitivity_notes.length > 0 && <p className="mt-2 text-xs">Sensitivity: {idea.sensitivity_notes.join(" · ")}</p>}
      {idea.editorial_note && <p className="mt-2 text-xs">Editorial note: {idea.editorial_note}</p>}
      {canDecide && (
        <div className="mt-3 flex flex-wrap gap-2">
          {STATUS_ACTIONS.filter(([s]) => s !== idea.creative_status).map(([status, label]) => (
            <ActionButton key={status} action={setIdeaStatus.bind(null, idea.id, status)} label={label} />
          ))}
        </div>
      )}
    </li>
  );
}
