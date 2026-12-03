import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { AppHeader } from "@/components/app-header";
import { Badge, card, Empty, ErrorNote, humanize, Section } from "@/components/ui";
import { apiGet, getMe, type SessionDetail, type SourceItems } from "@/lib/api";
import { ClassifyForm, DependencyForm, QualityForm, RemoveDependency } from "./forms";

type Params = Promise<{ id: string }>;

export default function SourcesPage({ params }: { params: Params }) {
  return (
    <div className="mx-auto max-w-5xl px-4 py-8">
      <AppHeader />
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}><Sources params={params} /></Suspense>
    </div>
  );
}

async function Sources({ params }: { params: Params }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const sid = Number(id);
  const [me, detail, data] = await Promise.all([
    getMe(), apiGet<{ session: SessionDetail }>(`/research/sessions/${sid}`), apiGet<SourceItems>(`/research/sessions/${sid}/source-items`),
  ]);
  if (!detail.ok) {
    if (detail.error.status === 404) notFound();
    return <ErrorNote>{detail.error.message}</ErrorNote>;
  }
  if (!data.ok) return <ErrorNote>{data.error.message}</ErrorNote>;
  const canWrite = me.ok && me.data.permissions.includes("research.write");
  const { sources, dependencies } = data.data;
  return (
    <main>
      <Link href={`/research/${sid}/evidence`} className="text-sm text-zinc-600 hover:underline dark:text-zinc-400">← Evidence Centre</Link>
      <h1 className="mt-3 text-2xl font-semibold">Sources &amp; quality</h1>
      <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">{detail.data.session.title}</p>
      <Section title={`Sources (${sources.length})`}>
        {sources.length === 0 ? <Empty>No sources registered yet.</Empty> : (
          <ul className="space-y-3">
            {sources.map((s) => (
              <li key={s.id} className={`p-4 text-sm ${card}`}>
                <div className="flex flex-wrap items-center gap-2">
                  <b>{s.title}</b>
                  <Badge>{humanize(s.source_type)}</Badge>
                  <Badge tone={s.access_status === "full_text_accessible" ? "good" : "neutral"}>{humanize(s.access_status)}</Badge>
                  {s.quality && <Badge tone="info">quality {s.quality.total}/100</Badge>}
                  <span className="text-xs text-zinc-500">{s.evidence_count} evidence</span>
                </div>
                <p className="text-xs text-zinc-500">{[s.author, s.publication_date, s.doi && `DOI ${s.doi}`].filter(Boolean).join(" · ")}</p>
                {s.quality && <p className="mt-1 text-xs">Quality rationale: {s.quality.rationale}</p>}
                {canWrite && (
                  <details className="mt-2"><summary className="cursor-pointer text-xs font-medium">Classify or assess</summary>
                    <div className="mt-2 space-y-3">
                      <ClassifyForm sourceId={s.id} sourceType={s.source_type} access={s.access_status} />
                      <QualityForm sessionId={sid} sourceId={s.id} />
                    </div>
                  </details>
                )}
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section title={`Shared origins (${dependencies.length})`}>
        <p className="mb-2 text-xs text-zinc-500">Sources that repeat or derive from each other don&apos;t count as independent corroboration.</p>
        {dependencies.length > 0 && (
          <ul className={`mb-3 divide-y divide-zinc-200 text-sm dark:divide-zinc-800 ${card}`}>
            {dependencies.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                <span>{d.source_title} <b>{humanize(d.dependency_type)}</b> {d.depends_on_title}{d.notes && <span className="text-xs text-zinc-500"> · {d.notes}</span>}</span>
                {canWrite && <RemoveDependency id={d.id} />}
              </li>
            ))}
          </ul>
        )}
        {canWrite && <DependencyForm sessionId={sid} sources={sources.map((s) => ({ id: s.id, title: s.title }))} />}
      </Section>
    </main>
  );
}
