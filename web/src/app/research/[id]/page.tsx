import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { AppHeader } from "@/components/app-header";
import { Badge, buttonClass, card, Empty, ErrorNote, humanize, Section, statusTone } from "@/components/ui";
import {
  apiGet,
  getMe,
  type PlanView,
  type ResearchBrief,
  type Proposal,
  type RunView,
  type SessionDetail,
  type SessionSource,
} from "@/lib/api";
import { PlanActions } from "./plan-actions";
import { ProposalActions } from "./proposal-actions";
import { FullTextStatus } from "@/components/fulltext-status";
import { ResearchBriefView } from "@/components/research-brief";
import { DeepResearchPanel } from "./deep-research-panel";
import { ScoutPanel } from "./scout-panel";

type Params = Promise<{ id: string }>;

export default function SessionPage({ params }: { params: Params }) {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <AppHeader />
      <Link href="/" className="text-sm text-zinc-600 hover:underline dark:text-zinc-400">
        ← All research
      </Link>
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}>
        <Studio params={params} />
      </Suspense>
    </div>
  );
}

const ACTIVE = new Set(["queued", "running", "stop_requested"]);

async function Studio({ params }: { params: Params }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const sid = Number(id);

  const [me, detail, sources, proposals, runs, briefs] = await Promise.all([
    getMe(),
    apiGet<{ session: SessionDetail; plan: PlanView | null }>(`/research/sessions/${sid}`),
    apiGet<SessionSource[]>(`/research/sessions/${sid}/sources`),
    apiGet<Proposal[]>(`/research/sessions/${sid}/proposals`),
    apiGet<RunView[]>(`/agent-runs?session_id=${sid}`),
    apiGet<ResearchBrief[]>(`/research/sessions/${sid}/briefs`),
  ]);
  if (!detail.ok) {
    if (detail.error.status === 404) notFound();
    return <ErrorNote>{detail.error.message}</ErrorNote>;
  }
  const { session, plan } = detail.data;
  const can = (p: string) => me.ok && me.data.permissions.includes(p);
  const runList = runs.ok ? runs.data : [];
  // Deep research runs its own Scout and Reader: those child runs show on its timeline, not here.
  const deepRuns = runList.filter((r) => r.agent === "deep_research");
  const scoutRuns = runList.filter((r) => r.agent === "scout" && !r.goal.startsWith("Deep research"));
  const active = scoutRuns.find((r) => ACTIVE.has(r.status));
  const latestBrief = briefs.ok ? briefs.data[0] : undefined;
  // Quotes, claims and contradictions are reviewed in the Evidence Centre; sources here.
  const sourceProposals = proposals.ok ? proposals.data.filter((p) => (p as { kind?: string }).kind === "source") : [];
  const unreviewed = sourceProposals.filter((p) => p.status === "unreviewed");
  const decided = sourceProposals.filter((p) => p.status !== "unreviewed");

  return (
    <main>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <h1 className="text-2xl font-semibold">{session.title}</h1>
        <Badge>{humanize(session.status)}</Badge>
        <Link href={`/research/${sid}/evidence`} className={`ml-auto ${buttonClass.secondary}`}>
          Evidence Centre
        </Link>
        <Link href={`/research/${sid}/dossier`} className={buttonClass.secondary}>
          Dossier
        </Link>
        <Link href={`/research/${sid}/ideas`} className={buttonClass.secondary}>
          Idea Lab
        </Link>
        <Link href={`/research/${sid}/copilot`} className={buttonClass.secondary}>
          Ask the Copilot
        </Link>
      </div>
      <p className="mt-2 text-zinc-700 dark:text-zinc-300">{session.research_question}</p>
      <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm text-zinc-600 dark:text-zinc-400">
        {session.geographic_scope && <Meta label="Where" value={session.geographic_scope} />}
        {session.historical_period && <Meta label="When" value={session.historical_period} />}
        <Meta label="Depth" value={humanize(session.desired_depth)} />
        {session.project_title && <Meta label="Project" value={session.project_title} />}
      </dl>

      <Section title="Deep research">
        <DeepResearchPanel
          sessionId={sid}
          canRun={can("research.write")}
          activeRunId={deepRuns.find((r) => ACTIVE.has(r.status))?.id ?? null}
          lastRun={deepRuns.find((r) => !ACTIVE.has(r.status)) ?? null}
        />
      </Section>

      {latestBrief && (
        <Section title="Research brief">
          <ResearchBriefView brief={latestBrief} />
        </Section>
      )}

      <Section
        title="Research plan"
        action={
          <PlanActions
            sessionId={sid}
            planId={plan?.id ?? null}
            reviewStatus={plan?.review_status ?? null}
            canGenerate={can("research.write")}
            canReview={can("editorial.decide")}
          />
        }
      >
        {plan ? <PlanBody plan={plan} /> : <Empty>No plan yet. Generate one here, or click Run research below to draft one and search in one go.</Empty>}
      </Section>

      <Section title="Find sources only">
        <ScoutPanel
          sessionId={sid}
          canRun={can("research.write")}
          activeRunId={active?.id ?? null}
          lastRun={scoutRuns.find((r) => !ACTIVE.has(r.status)) ?? null}
        />
      </Section>

      <Section title={`Proposals to review${unreviewed.length ? ` (${unreviewed.length})` : ""}`}>
        {!proposals.ok ? (
          <ErrorNote>{proposals.error.message}</ErrorNote>
        ) : unreviewed.length === 0 ? (
          <Empty>Nothing waiting. The Scout&apos;s proposals appear here for you to approve or reject.</Empty>
        ) : (
          <ul className={`divide-y divide-zinc-200 dark:divide-zinc-800 ${card}`}>
            {unreviewed.map((p) => (
              <ProposalRow key={p.id} p={p} canDecide={can("research.write")} />
            ))}
          </ul>
        )}
        {decided.length > 0 && (
          <details className="mt-3 text-sm">
            <summary className="cursor-pointer text-zinc-600 dark:text-zinc-400">Reviewed ({decided.length})</summary>
            <ul className="mt-2 space-y-1">
              {decided.map((p) => (
                <li key={p.id} className="flex items-center gap-2">
                  <Badge tone={statusTone(p.status)}>{p.status}</Badge> {p.title}
                </li>
              ))}
            </ul>
          </details>
        )}
      </Section>

      <Section title={`Sources${sources.ok ? ` (${sources.data.length})` : ""}`}>
        {!sources.ok ? (
          <ErrorNote>{sources.error.message}</ErrorNote>
        ) : sources.data.length === 0 ? (
          <Empty>No sources registered yet.</Empty>
        ) : (
          <ul className={`divide-y divide-zinc-200 dark:divide-zinc-800 ${card}`}>
            {sources.data.map((s) => (
              <li key={s.source_id} className="px-4 py-3 text-sm">
                <SourceTitle title={s.title} url={s.source_url ?? (s.doi ? `https://doi.org/${s.doi}` : null)} />
                <p className="mt-0.5 text-xs text-zinc-500">
                  {[s.author, s.publication_date, s.provider && `via ${s.provider}`].filter(Boolean).join(" · ")}
                  {s.discovery_query && ` · found with "${s.discovery_query}"`}
                </p>
                <FullTextStatus sessionId={sid} source={s} canWrite={can("research.write")} />
              </li>
            ))}
          </ul>
        )}
      </Section>
    </main>
  );
}

function Meta({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-1">
      <dt className="font-medium">{label}:</dt>
      <dd>{value}</dd>
    </div>
  );
}

function SourceTitle({ title, url }: { title: string; url: string | null }) {
  return url ? (
    <a href={url} target="_blank" rel="noopener noreferrer" className="font-medium hover:underline">
      {title}
    </a>
  ) : (
    <span className="font-medium">{title}</span>
  );
}

function ProposalRow({ p, canDecide }: { p: Proposal; canDecide: boolean }) {
  const url = typeof p.payload.source_url === "string" ? p.payload.source_url : null;
  const meta = [p.payload.author, p.payload.publication_date].filter((v) => typeof v === "string" && v).join(" · ");
  return (
    <li className="flex flex-wrap items-start justify-between gap-3 px-4 py-3 text-sm">
      <div className="min-w-0 flex-1">
        <SourceTitle title={p.title} url={url} />
        {meta && <p className="mt-0.5 text-xs text-zinc-500">{meta}</p>}
        <p className="mt-1 text-zinc-700 dark:text-zinc-300">
          <span className="text-xs font-medium uppercase tracking-wide text-zinc-500">Why: </span>
          {p.rationale}
        </p>
      </div>
      {canDecide && <ProposalActions proposalId={p.id} />}
    </li>
  );
}

const PLAN_SECTIONS: [string, string][] = [
  ["objectives", "Objectives"],
  ["supporting_questions", "Supporting questions"],
  ["search_themes", "Search themes"],
  ["source_priorities", "Source priorities"],
  ["known_uncertainties", "Known uncertainties"],
  ["sensitivity_notes", "Sensitivity notes"],
  ["suggested_workflow", "Suggested workflow"],
];

function PlanBody({ plan }: { plan: PlanView }) {
  const p = plan.plan;
  return (
    <div className={`${card} p-4 text-sm`}>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Badge tone={statusTone(plan.review_status)}>{humanize(plan.review_status)}</Badge>
        <span className="text-xs text-zinc-500">
          Version {plan.version}
          {plan.is_ai_generated && " · AI-generated: a starting point, not findings"}
        </span>
      </div>
      {typeof p.main_question === "string" && <p className="mb-3 font-medium">{p.main_question}</p>}
      {plan.integrity_warnings.length > 0 && (
        <div className="mb-3 rounded-md bg-amber-50 p-3 text-amber-900 dark:bg-amber-950 dark:text-amber-200">
          <p className="font-medium">Check before relying on this plan:</p>
          <ul className="ml-5 list-disc">
            {plan.integrity_warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        {PLAN_SECTIONS.map(([key, label]) => {
          const items = Array.isArray(p[key]) ? (p[key] as unknown[]) : [];
          if (items.length === 0) return null;
          return (
            <div key={key}>
              <h3 className="text-xs font-medium uppercase tracking-wide text-zinc-500">{label}</h3>
              <ul className="ml-5 mt-1 list-disc space-y-0.5">
                {items.map((item, i) => (
                  <li key={i}>{planItem(item)}</li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function planItem(item: unknown): string {
  if (typeof item === "string") return item;
  if (item && typeof item === "object") {
    return Object.values(item as Record<string, unknown>)
      .filter((v) => typeof v === "string" || typeof v === "number")
      .join(": ");
  }
  return String(item);
}
