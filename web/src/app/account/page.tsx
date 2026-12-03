import { Suspense } from "react";
import { AppHeader } from "@/components/app-header";
import { Badge, card, ErrorNote, humanize, Section } from "@/components/ui";
import { getMe } from "@/lib/api";

const DESCRIPTIONS: Record<string, string> = {
  "research.write": "Create research, run agents, record evidence and claims, approve agent proposals",
  "editorial.decide": "Verify claims, accept dossier text and plans, save dossiers, shortlist ideas",
  "projects.write": "Create projects and assign research to them",
  "projects.status": "Change a project's status",
  "users.manage": "Add people and change their roles",
  "audit.view": "See the audit trail",
  "system.view": "See system status and AI usage",
  "settings.manage": "Test and configure AI and settings",
};

export default function AccountPage() {
  return (
    <div className="mx-auto max-w-3xl px-4 py-8">
      <AppHeader />
      <h1 className="text-2xl font-semibold">My account</h1>
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}><Account /></Suspense>
    </div>
  );
}

async function Account() {
  const me = await getMe();
  if (!me.ok) return <ErrorNote>{me.error.message}</ErrorNote>;
  const m = me.data;
  return (
    <>
      <Section title="Profile">
        <dl className={`space-y-1 p-4 text-sm ${card}`}>
          <div>Name: <b>{m.display_name}</b></div>
          <div>Email: <b>{m.email}</b></div>
          <div>Role: <Badge>{humanize(m.role)}</Badge></div>
          <div>Last sign-in: {m.last_login_at ? new Date(m.last_login_at).toLocaleString() : "–"}</div>
          <div>AI assistance: {m.ai.message}</div>
        </dl>
      </Section>
      <Section title="What your role allows">
        <ul className="ml-5 list-disc text-sm">
          {m.permissions.map((p) => <li key={p}>{DESCRIPTIONS[p] ?? p}</li>)}
        </ul>
        <p className="mt-2 text-xs text-zinc-500">Ask an admin if you need more access.</p>
      </Section>
    </>
  );
}
