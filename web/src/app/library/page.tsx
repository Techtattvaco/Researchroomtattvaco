import Link from "next/link";
import { Suspense } from "react";
import { AppHeader } from "@/components/app-header";
import { Badge, card, Empty, ErrorNote, humanize, Section, statusTone } from "@/components/ui";
import { apiGet, type Library } from "@/lib/api";

export default function LibraryPage() {
  return (
    <div className="mx-auto max-w-5xl px-4 py-8">
      <AppHeader />
      <h1 className="text-2xl font-semibold">Knowledge library</h1>
      <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">Everything the workspace has recorded, across all research.</p>
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}><Lib /></Suspense>
    </div>
  );
}

async function Lib() {
  const lib = await apiGet<Library>("/library");
  if (!lib.ok) return <ErrorNote>{lib.error.message}</ErrorNote>;
  const { counts, dossiers, sources, claims, ideas } = lib.data;
  return (
    <>
      <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {(["dossiers", "sources", "evidence", "claims", "ideas", "projects"] as const).map((k) => (
          <div key={k} className={`p-3 ${card}`}><div className="text-2xl font-semibold">{counts[k]}</div><div className="text-xs text-zinc-500">{humanize(k)}</div></div>
        ))}
      </div>
      <Section title="Dossiers">
        {dossiers.length === 0 ? <Empty>No dossiers saved yet.</Empty> : (
          <ul className={`divide-y divide-zinc-200 text-sm dark:divide-zinc-800 ${card}`}>
            {dossiers.map((d) => <li key={d.id} className="flex justify-between px-3 py-2"><span>{d.title} <span className="text-xs text-zinc-500">v{d.version} · {d.session_title}</span></span><a href={`/api/dossiers/${d.id}/markdown`} className="text-xs hover:underline">Download</a></li>)}
          </ul>
        )}
      </Section>
      <Section title={`Claims (${claims.length})`}>
        {claims.length === 0 ? <Empty>No claims yet.</Empty> : (
          <ul className={`max-h-96 divide-y divide-zinc-200 overflow-auto text-sm dark:divide-zinc-800 ${card}`}>
            {claims.map((c) => <li key={c.id} className="px-3 py-2"><Badge tone={statusTone(c.verification_status === "supported" ? "approved" : c.verification_status)}>{humanize(c.verification_status)}</Badge> {c.claim_text} <span className="text-xs text-zinc-500">· {c.session_title}</span></li>)}
          </ul>
        )}
      </Section>
      <Section title={`Sources (${sources.length})`}>
        {sources.length === 0 ? <Empty>No sources yet.</Empty> : (
          <ul className={`max-h-96 divide-y divide-zinc-200 overflow-auto text-sm dark:divide-zinc-800 ${card}`}>
            {sources.map((s) => <li key={s.id} className="px-3 py-2">{s.source_url ? <a href={s.source_url} target="_blank" rel="noopener noreferrer" className="hover:underline">{s.title}</a> : s.title} <span className="text-xs text-zinc-500">· {[s.author, s.publication_date, humanize(s.access_status)].filter(Boolean).join(" · ")}</span></li>)}
          </ul>
        )}
      </Section>
      <Section title={`Ideas (${ideas.length})`}>
        {ideas.length === 0 ? <Empty>No ideas yet.</Empty> : (
          <ul className={`divide-y divide-zinc-200 text-sm dark:divide-zinc-800 ${card}`}>
            {ideas.map((i) => <li key={i.id} className="px-3 py-2"><b>{i.title}</b> <span className="text-xs text-zinc-500">· {humanize(i.format)} · {humanize(i.creative_status)} · {i.score ?? "?"}/100</span>{i.logline && <div className="text-xs italic">{i.logline}</div>}</li>)}
          </ul>
        )}
      </Section>
      <p className="mt-6 text-xs text-zinc-500"><Link href="/projects" className="hover:underline">Projects →</Link></p>
    </>
  );
}
