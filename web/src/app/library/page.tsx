import Link from "next/link";
import { Suspense } from "react";
import { AppHeader } from "@/components/app-header";
import { Badge, card, Empty, ErrorNote, humanize, Section, statusTone } from "@/components/ui";
import { apiGet, type Library, type LibraryHit, type LibrarySearch } from "@/lib/api";

type Search = Promise<{ q?: string }>;

export default function LibraryPage({ searchParams }: { searchParams: Search }) {
  return (
    <div className="mx-auto max-w-5xl px-4 py-8">
      <AppHeader />
      <h1 className="text-2xl font-semibold">Knowledge library</h1>
      <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">Everything the workspace has recorded, across all research.</p>
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}><Lib searchParams={searchParams} /></Suspense>
    </div>
  );
}

const KIND_LABEL: Record<LibraryHit["kind"], string> = {
  source: "Source", claim: "Claim", evidence: "Evidence", passage: "Document passage", dossier: "Dossier",
  idea: "Idea", project: "Project",
};

function SearchBox({ q }: { q: string }) {
  return (
    <form action="/library" className="mt-4 flex gap-2" role="search">
      <label htmlFor="library-q" className="sr-only">Search the library</label>
      <input id="library-q" name="q" defaultValue={q} minLength={2} maxLength={200} placeholder="Search sources, claims, evidence and documents…"
        className="w-full rounded-md border border-zinc-300 bg-transparent px-3 py-2 text-sm dark:border-zinc-700" />
      <button className="rounded-md bg-zinc-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-zinc-700 dark:bg-zinc-100 dark:text-zinc-900">Search</button>
    </form>
  );
}

async function Results({ q }: { q: string }) {
  const r = await apiGet<LibrarySearch>(`/library/search?q=${encodeURIComponent(q)}`);
  if (!r.ok) return <ErrorNote>{r.error.message}</ErrorNote>;
  const { hits, meaning_enabled } = r.data;
  return (
    <Section title={`Results for “${q}” (${hits.length})`}>
      {!meaning_enabled && (
        <p className="mb-2 text-xs text-zinc-500">Matching words only: search by meaning is not switched on for this workspace.</p>
      )}
      {hits.length === 0 ? <Empty>Nothing matches. Try other words, or fewer of them.</Empty> : (
        <ul className={`divide-y divide-zinc-200 text-sm dark:divide-zinc-800 ${card}`}>
          {hits.map((h) => (
            <li key={`${h.kind}-${h.id}`} className="px-3 py-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge>{KIND_LABEL[h.kind]}</Badge>
                {h.match !== "words" && (
                  <Badge tone="info">{h.match === "both" ? "words and meaning" : "similar meaning"}</Badge>
                )}
                {h.research_session_id ? (
                  <Link href={h.kind === "evidence" || h.kind === "claim" || h.kind === "passage" ? `/research/${h.research_session_id}/evidence` : `/research/${h.research_session_id}`}
                    className="font-medium hover:underline">{h.title}</Link>
                ) : <span className="font-medium">{h.title}</span>}
              </div>
              {h.snippet && <p className="mt-0.5 text-zinc-700 dark:text-zinc-300">{h.snippet}</p>}
              <p className="mt-0.5 text-xs text-zinc-500">{[h.session_title, h.locator].filter(Boolean).join(" · ")}</p>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

async function Lib({ searchParams }: { searchParams: Search }) {
  const q = ((await searchParams).q ?? "").trim();
  if (q.length >= 2) {
    return (
      <>
        <SearchBox q={q} />
        <Results q={q} />
        <p className="mt-6 text-xs text-zinc-500"><Link href="/library" className="hover:underline">← Whole library</Link></p>
      </>
    );
  }
  const lib = await apiGet<Library>("/library");
  if (!lib.ok) return <ErrorNote>{lib.error.message}</ErrorNote>;
  const { counts, dossiers, sources, claims, ideas } = lib.data;
  return (
    <>
      <SearchBox q="" />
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
