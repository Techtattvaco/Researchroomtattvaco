import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { AppHeader } from "@/components/app-header";
import { ProposalCard } from "@/components/proposal-card";
import { Badge, buttonClass, card, Empty, ErrorNote, humanize, Section, statusTone } from "@/components/ui";
import {
  apiGet,
  getMe,
  type ClaimDetail,
  type DocumentItem,
  type EvidenceItem,
  type InboxProposal,
  type RunView,
  type SessionDetail,
  type SessionSource,
} from "@/lib/api";
import { AnalystPanel, ReaderPanel } from "./agent-panels";
import { AddClaimForm, AddEvidenceForm, ClaimControls, SuggestClaims } from "./manage";
import { UploadForm } from "./upload-form";

type Params = Promise<{ id: string }>;

export default function EvidenceCentrePage({ params }: { params: Params }) {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <AppHeader />
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}>
        <EvidenceCentre params={params} />
      </Suspense>
    </div>
  );
}

const ACTIVE = new Set(["queued", "running", "stop_requested"]);
const KINDS = new Set(["evidence", "claim", "contradiction"]);

async function EvidenceCentre({ params }: { params: Params }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const sid = Number(id);

  const [me, detail, sources, documents, evidence, claims, proposals, runs] = await Promise.all([
    getMe(),
    apiGet<{ session: SessionDetail }>(`/research/sessions/${sid}`),
    apiGet<SessionSource[]>(`/research/sessions/${sid}/sources`),
    apiGet<DocumentItem[]>(`/research/sessions/${sid}/documents`),
    apiGet<EvidenceItem[]>(`/research/sessions/${sid}/evidence`),
    apiGet<ClaimDetail[]>(`/research/sessions/${sid}/claims`),
    apiGet<InboxProposal[]>(`/research/sessions/${sid}/proposals`),
    apiGet<RunView[]>(`/agent-runs?session_id=${sid}`),
  ]);
  if (!detail.ok) {
    if (detail.error.status === 404) notFound();
    return <ErrorNote>{detail.error.message}</ErrorNote>;
  }
  const session = detail.data.session;
  const canWrite = me.ok && me.data.permissions.includes("research.write");
  const canEditorial = me.ok && me.data.permissions.includes("editorial.decide");
  const sourceOptions = sources.ok ? sources.data.map((s) => ({ id: s.source_id, title: s.title })) : [];
  const runList = runs.ok ? runs.data : [];
  const runsOf = (agent: string) => runList.filter((r) => r.agent === agent);
  const activeOf = (agent: string) => runsOf(agent).find((r) => ACTIVE.has(r.status))?.id ?? null;
  const lastOf = (agent: string) => runsOf(agent).find((r) => !ACTIVE.has(r.status)) ?? null;
  const mine = proposals.ok ? proposals.data.filter((p) => KINDS.has(p.kind)) : [];
  const pending = mine.filter((p) => p.status === "unreviewed");
  const conflicts = mine.filter((p) => p.kind === "contradiction" && p.status === "approved");

  return (
    <main>
      <Link href={`/research/${sid}`} className="text-sm text-zinc-600 hover:underline dark:text-zinc-400">
        ← {session.title}
      </Link>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <h1 className="text-2xl font-semibold">Evidence Centre</h1>
        <Link href={`/research/${sid}/sources`} className={`ml-auto ${buttonClass.secondary}`}>Sources &amp; quality</Link>
        <Link href={`/research/${sid}/audit`} className={buttonClass.secondary}>Citation audit</Link>
      </div>
      <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">{session.research_question}</p>

      <Section title={`Documents${documents.ok ? ` (${documents.data.length})` : ""}`}>
        {canWrite && (
          <div className={`mb-4 p-4 ${card}`}>
            <UploadForm
              sessionId={sid}
              sources={sourceOptions}
            />
          </div>
        )}
        {!documents.ok ? (
          <ErrorNote>{documents.error.message}</ErrorNote>
        ) : documents.data.length === 0 ? (
          <Empty>No documents yet. Upload the full text of a source to let the Reader quote from it.</Empty>
        ) : (
          <ul className={`divide-y divide-zinc-200 dark:divide-zinc-800 ${card}`}>
            {documents.data.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-sm">
                <div className="min-w-0">
                  <a href={`/api/documents/${d.id}/file`} className="font-medium hover:underline">
                    {d.filename}
                  </a>
                  <p className="text-xs text-zinc-500">
                    {d.source_title} · {d.kind}
                    {d.page_count ? ` · ${d.page_count} pages` : ""} · {d.chunk_count} passages
                  </p>
                  {d.error && <p className="text-xs text-red-700 dark:text-red-300">{d.error}</p>}
                </div>
                <Badge tone={statusTone(d.status)}>{humanize(d.status)}</Badge>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Reader">
        <ReaderPanel sessionId={sid} canRun={canWrite} activeRunId={activeOf("reader")} lastRun={lastOf("reader")} />
      </Section>

      <Section title={`Proposals to review${pending.length ? ` (${pending.length})` : ""}`}>
        {pending.length === 0 ? (
          <Empty>Nothing waiting. Quotes from the Reader and claims from the Analyst appear here.</Empty>
        ) : (
          <ul className={`divide-y divide-zinc-200 dark:divide-zinc-800 ${card}`}>
            {pending.map((p) => (
              <ProposalCard key={p.id} p={p} canDecide={canWrite} />
            ))}
          </ul>
        )}
      </Section>

      <Section title={`Evidence${evidence.ok ? ` (${evidence.data.length})` : ""}`}>
        {canWrite && <div className="mb-3"><AddEvidenceForm sessionId={sid} sources={sourceOptions} /></div>}
        {!evidence.ok ? (
          <ErrorNote>{evidence.error.message}</ErrorNote>
        ) : evidence.data.length === 0 ? (
          <Empty>No evidence recorded yet.</Empty>
        ) : (
          <ul className="space-y-3">
            {evidence.data.map((e) => (
              <li key={e.id} className={`p-4 text-sm ${card}`}>
                <blockquote className="border-l-2 border-zinc-300 pl-3 italic dark:border-zinc-700">“{e.excerpt}”</blockquote>
                <p className="mt-2 text-xs text-zinc-500">
                  #{e.id} · {e.source_title}
                  {e.locator_value && ` · ${e.locator_type === "page" ? "p." : ""} ${e.locator_value}`}
                  {e.source_retracted && " · source retracted"}
                </p>
                {e.notes && <p className="mt-1 text-xs text-zinc-600 dark:text-zinc-400">{e.notes}</p>}
                {canWrite && <div className="mt-1"><SuggestClaims sessionId={sid} evidenceId={e.id} /></div>}
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Analyst">
        <AnalystPanel sessionId={sid} canRun={canWrite} activeRunId={activeOf("analyst")} lastRun={lastOf("analyst")} />
      </Section>

      <Section title={`Claims${claims.ok ? ` (${claims.data.length})` : ""}`}>
        {canWrite && <div className="mb-3"><AddClaimForm sessionId={sid} /></div>}
        {!claims.ok ? (
          <ErrorNote>{claims.error.message}</ErrorNote>
        ) : claims.data.length === 0 ? (
          <Empty>No claims yet.</Empty>
        ) : (
          <ul className={`divide-y divide-zinc-200 dark:divide-zinc-800 ${card}`}>
            {claims.data.map((c) => (
              <li key={c.id} className="px-4 py-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={statusTone(c.verification_status === "supported" ? "approved" : c.verification_status)}>
                    {humanize(c.verification_status)}
                  </Badge>
                  {c.origin === "ai_extracted" && <Badge tone="info">AI-proposed</Badge>}
                  <span className="text-xs text-zinc-500">{humanize(c.claim_type)}</span>
                </div>
                <p className="mt-1">{c.claim_text}</p>
                <p className="mt-0.5 text-xs text-zinc-500">
                  Confidence: {humanize(c.confidence_level)}
                  {" · "}
                  {c.links.length
                    ? c.links.map((l) => `${humanize(l.relationship)}: evidence #${l.evidence.id}`).join(" · ")
                    : "No evidence linked"}
                </p>
                {canWrite && <ClaimControls claim={c} evidence={evidence.ok ? evidence.data : []} canEditorial={canEditorial} />}
              </li>
            ))}
          </ul>
        )}
        <p className="mt-2 text-xs text-zinc-500">
          Marking a claim supported, disputed or contradicted is an editor&apos;s decision. Supported needs supporting
          evidence with an exact locator, and contradicting evidence can&apos;t be hidden behind supported.
        </p>
      </Section>

      {conflicts.length > 0 && (
        <Section title={`Known contradictions (${conflicts.length})`}>
          <ul className="space-y-3">
            {conflicts.map((p) => (
              <ProposalCard key={p.id} p={p} canDecide={false} />
            ))}
          </ul>
        </Section>
      )}
    </main>
  );
}
