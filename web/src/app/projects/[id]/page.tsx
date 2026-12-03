import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { setProjectStatus } from "@/app/actions";
import { ActionButton } from "@/components/action-button";
import { AppHeader } from "@/components/app-header";
import { Badge, card, Empty, ErrorNote, humanize, Section } from "@/components/ui";
import { apiGet, getMe, type ProjectDetail, type SessionChoice } from "@/lib/api";
import { AssignForm } from "../forms";

type Params = Promise<{ id: string }>;
const STATUSES = ["active", "on_hold", "completed", "archived"];

export default function ProjectPage({ params }: { params: Params }) {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <AppHeader />
      <Link href="/projects" className="text-sm text-zinc-600 hover:underline dark:text-zinc-400">← All projects</Link>
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}><Project params={params} /></Suspense>
    </div>
  );
}

async function Project({ params }: { params: Params }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const [me, project, sessions] = await Promise.all([
    getMe(), apiGet<ProjectDetail>(`/projects/${id}`), apiGet<SessionChoice[]>("/research/sessions"),
  ]);
  if (!project.ok) {
    if (project.error.status === 404) notFound();
    return <ErrorNote>{project.error.message}</ErrorNote>;
  }
  const p = project.data;
  const can = (perm: string) => me.ok && me.data.permissions.includes(perm);
  const inProject = new Set(p.sessions.map((s) => s.id));
  return (
    <main>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <h1 className="text-2xl font-semibold">{p.title}</h1>
        <Badge>{humanize(p.status)}</Badge>
        <span className="text-sm text-zinc-500">{humanize(p.project_type)} · {p.idea_count} ideas</span>
      </div>
      {p.description && <p className="mt-2 text-zinc-700 dark:text-zinc-300">{p.description}</p>}
      {can("projects.status") && (
        <div className="mt-3 flex flex-wrap gap-2">
          {STATUSES.filter((s) => s !== p.status).map((s) => (
            <ActionButton key={s} action={setProjectStatus.bind(null, p.id, s)} label={`Mark ${humanize(s)}`} />
          ))}
        </div>
      )}
      <Section title={`Research (${p.sessions.length})`}>
        {p.sessions.length === 0 ? <Empty>No research in this project yet.</Empty> : (
          <ul className={`divide-y divide-zinc-200 dark:divide-zinc-800 ${card}`}>
            {p.sessions.map((s) => (
              <li key={s.id}><Link href={`/research/${s.id}`} className="flex justify-between px-4 py-3 text-sm hover:bg-zinc-50 dark:hover:bg-zinc-900">{s.title}<Badge>{humanize(s.status)}</Badge></Link></li>
            ))}
          </ul>
        )}
        {can("projects.write") && sessions.ok && (
          <div className="mt-3"><AssignForm projectId={p.id} sessions={sessions.data.filter((s) => !inProject.has(s.id))} /></div>
        )}
      </Section>
    </main>
  );
}
