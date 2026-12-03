import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { AppHeader } from "@/components/app-header";
import { ProposalCard } from "@/components/proposal-card";
import { card, Empty, ErrorNote, Section } from "@/components/ui";
import { apiGet, getMe, type DossierPreview, type InboxProposal, type RunView, type SessionDetail } from "@/lib/api";
import { SaveDossierForm, WriterPanel } from "./client";

type Params = Promise<{ id: string }>;
const ACTIVE = new Set(["queued", "running", "stop_requested"]);

export default function DossierPage({ params }: { params: Params }) {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <AppHeader />
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}>
        <Dossier params={params} />
      </Suspense>
    </div>
  );
}

async function Dossier({ params }: { params: Params }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const sid = Number(id);
  const [me, detail, preview, proposals, runs] = await Promise.all([
    getMe(),
    apiGet<{ session: SessionDetail }>(`/research/sessions/${sid}`),
    apiGet<DossierPreview>(`/research/sessions/${sid}/dossier/preview`),
    apiGet<InboxProposal[]>(`/research/sessions/${sid}/proposals`),
    apiGet<RunView[]>(`/agent-runs?session_id=${sid}`),
  ]);
  if (!detail.ok) {
    if (detail.error.status === 404) notFound();
    return <ErrorNote>{detail.error.message}</ErrorNote>;
  }
  const can = (p: string) => me.ok && me.data.permissions.includes(p);
  const writerRuns = (runs.ok ? runs.data : []).filter((r) => r.agent === "writer");
  const pending = (proposals.ok ? proposals.data : []).filter((p) => p.kind === "dossier_section" && p.status === "unreviewed");

  return (
    <main>
      <Link href={`/research/${sid}`} className="text-sm text-zinc-600 hover:underline dark:text-zinc-400">
        ← {detail.data.session.title}
      </Link>
      <h1 className="mt-3 text-2xl font-semibold">Dossier</h1>
      <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">
        Compiled from the recorded claims, evidence and citations. The only AI-written prose is the labelled Narrative
        section, which an editor accepts sentence by sentence from verified claims.
      </p>

      <Section title="Writer">
        <WriterPanel
          sessionId={sid}
          canRun={can("research.write")}
          activeRunId={writerRuns.find((r) => ACTIVE.has(r.status))?.id ?? null}
          lastRun={writerRuns.find((r) => !ACTIVE.has(r.status)) ?? null}
        />
      </Section>

      <Section title={`Sections to review${pending.length ? ` (${pending.length})` : ""}`}>
        {pending.length === 0 ? (
          <Empty>Nothing waiting. The Writer&apos;s sections appear here; an editor accepts or rejects them.</Empty>
        ) : (
          <ul className={`divide-y divide-zinc-200 dark:divide-zinc-800 ${card}`}>
            {pending.map((p) => (
              <ProposalCard key={p.id} p={p} canDecide={can("editorial.decide")} />
            ))}
          </ul>
        )}
        {pending.length > 0 && !can("editorial.decide") && (
          <p className="mt-2 text-xs text-zinc-500">Accepting text for the dossier needs an editor, admin or owner.</p>
        )}
      </Section>

      <Section title="Saved versions">
        {can("editorial.decide") && <div className="mb-3"><SaveDossierForm sessionId={sid} /></div>}
        {!preview.ok ? (
          <ErrorNote>{preview.error.message}</ErrorNote>
        ) : preview.data.versions.length === 0 ? (
          <Empty>No version saved yet.</Empty>
        ) : (
          <ul className={`divide-y divide-zinc-200 dark:divide-zinc-800 ${card}`}>
            {preview.data.versions.map((v) => (
              <li key={v.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-sm">
                <span>
                  Version {v.version}
                  {v.change_summary && <span className="text-zinc-500"> · {v.change_summary}</span>}
                  <span className="text-xs text-zinc-500"> · {new Date(v.created_at).toLocaleString()}</span>
                </span>
                <a href={`/api/dossiers/${v.id}/markdown`} className="text-sm hover:underline">Download (.md)</a>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Preview">
        {preview.ok && (
          <pre className={`max-h-[70vh] overflow-auto whitespace-pre-wrap p-4 text-sm leading-relaxed ${card}`}>{preview.data.markdown}</pre>
        )}
      </Section>
    </main>
  );
}
