import Link from "next/link";
import { Suspense } from "react";
import { AppHeader } from "@/components/app-header";
import { buttonClass, card, Empty, ErrorNote, Section } from "@/components/ui";
import { apiGet, getMe, type Dashboard, type SessionChoice } from "@/lib/api";

export default function Home() {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <AppHeader />
      <main>
        <Suspense fallback={<p className="text-sm text-zinc-500">Loading…</p>}>
          <Dashboard />
        </Suspense>
      </main>
    </div>
  );
}

async function Dashboard() {
  const me = await getMe();
  if (!me.ok) {
    const title =
      me.error.status === 403 ? "No access yet" : me.error.status === 401 ? "Please sign in again" : "Something went wrong";
    return (
      <div role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-5 dark:border-amber-800 dark:bg-amber-950">
        <h2 className="font-medium">{title}</h2>
        <p className="mt-1 text-sm">{me.error.message}</p>
      </div>
    );
  }

  const [sessions, dash] = await Promise.all([apiGet<SessionChoice[]>("/research/sessions"), apiGet<Dashboard>("/dashboard")]);
  const canWrite = me.data.permissions.includes("research.write");
  const o = dash.ok ? dash.data.overview : null;
  return (
    <>
      {o && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {([["Active research", o.active_research_sessions, "/"], ["Claims waiting for review", o.claims_pending_review, "/library"],
             ["Active projects", o.active_projects, "/projects"], ["Saved dossiers", o.dossiers, "/library"]] as const).map(([label, n, href]) => (
            <Link key={label} href={href} className={`p-3 hover:bg-zinc-50 dark:hover:bg-zinc-900 ${card}`}>
              <div className="text-2xl font-semibold">{n}</div><div className="text-xs text-zinc-500">{label}</div>
            </Link>
          ))}
        </div>
      )}
      <Section
        title="Research sessions"
        action={
          canWrite && (
            <Link href="/research/new" className={buttonClass.primary}>
              New research session
            </Link>
          )
        }
      >
        {!sessions.ok ? (
          <ErrorNote>{sessions.error.message}</ErrorNote>
        ) : sessions.data.length === 0 ? (
          <Empty>No research sessions yet.</Empty>
        ) : (
          <ul className={`divide-y divide-zinc-200 dark:divide-zinc-800 ${card}`}>
            {sessions.data.map((s) => (
              <li key={s.id}>
                <Link href={`/research/${s.id}`} className="block px-4 py-3 text-sm hover:bg-zinc-50 dark:hover:bg-zinc-900">
                  {s.title}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Section>
      <p className="mt-8 text-xs text-zinc-500">AI: {me.data.ai.message}</p>
    </>
  );
}
