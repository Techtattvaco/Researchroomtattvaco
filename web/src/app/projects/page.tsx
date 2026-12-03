import Link from "next/link";
import { Suspense } from "react";
import { AppHeader } from "@/components/app-header";
import { Badge, card, Empty, ErrorNote, humanize, Section } from "@/components/ui";
import { apiGet, getMe, type ProjectRow } from "@/lib/api";
import { NewProjectForm } from "./forms";

export default function ProjectsPage() {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <AppHeader />
      <h1 className="text-2xl font-semibold">Projects</h1>
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}><Projects /></Suspense>
    </div>
  );
}

async function Projects() {
  const [me, projects] = await Promise.all([getMe(), apiGet<ProjectRow[]>("/projects")]);
  const canWrite = me.ok && me.data.permissions.includes("projects.write");
  return (
    <>
      {canWrite && <Section title="New project"><NewProjectForm /></Section>}
      <Section title="All projects">
        {!projects.ok ? <ErrorNote>{projects.error.message}</ErrorNote> : projects.data.length === 0 ? <Empty>No projects yet.</Empty> : (
          <ul className={`divide-y divide-zinc-200 dark:divide-zinc-800 ${card}`}>
            {projects.data.map((p) => (
              <li key={p.id}>
                <Link href={`/projects/${p.id}`} className="flex items-center justify-between px-4 py-3 text-sm hover:bg-zinc-50 dark:hover:bg-zinc-900">
                  {p.title} <Badge>{humanize(p.status)}</Badge>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </>
  );
}
