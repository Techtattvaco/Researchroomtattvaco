import { Suspense } from "react";
import { setUserActive } from "@/app/actions";
import { ActionButton } from "@/components/action-button";
import { AppHeader } from "@/components/app-header";
import { Badge, card, ErrorNote, humanize, Section } from "@/components/ui";
import { apiGet, getMe, type AuditRow, type UserRow } from "@/lib/api";
import { AddPersonForm, RoleSelect } from "./client";

export default function TeamPage() {
  return (
    <div className="mx-auto max-w-5xl px-4 py-8">
      <AppHeader />
      <h1 className="text-2xl font-semibold">Team &amp; access</h1>
      <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">Only people added here can sign in; their role decides what they can do.</p>
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}><Team /></Suspense>
    </div>
  );
}

async function Team() {
  const [me, users, audit] = await Promise.all([getMe(), apiGet<UserRow[]>("/users"), apiGet<AuditRow[]>("/audit?limit=100")]);
  if (!users.ok) return <ErrorNote>{users.error.message}</ErrorNote>;
  const myId = me.ok ? me.data.user_id : null;
  return (
    <>
      <Section title="Add a person"><AddPersonForm /></Section>
      <Section title={`People (${users.data.length})`}>
        <div className={`overflow-x-auto ${card}`}>
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-zinc-500"><tr><th className="px-3 py-2">Person</th><th className="px-3 py-2">Role</th><th className="px-3 py-2">Last sign-in</th><th className="px-3 py-2">Access</th></tr></thead>
            <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
              {users.data.map((u) => (
                <tr key={u.id} className={u.is_active ? "" : "opacity-60"}>
                  <td className="px-3 py-2">{u.display_name}<div className="text-xs text-zinc-500">{u.email}</div></td>
                  <td className="px-3 py-2">{u.id === myId ? <Badge>{humanize(u.role)} (you)</Badge> : <RoleSelect userId={u.id} role={u.role} />}</td>
                  <td className="px-3 py-2 text-xs">{u.last_login_at ? new Date(u.last_login_at).toLocaleString() : "Never"}</td>
                  <td className="px-3 py-2">
                    {u.id === myId ? null : u.is_active
                      ? <ActionButton action={setUserActive.bind(null, u.id, false)} label="Remove access" variant="danger" confirmText={`Remove ${u.email}'s access?`} />
                      : <ActionButton action={setUserActive.bind(null, u.id, true)} label="Restore access" />}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>
      {audit.ok && (
        <Section title="Audit trail (latest 100)">
          <ul className={`max-h-96 divide-y divide-zinc-200 overflow-auto text-xs dark:divide-zinc-800 ${card}`}>
            {audit.data.map((a) => (
              <li key={a.id} className="px-3 py-1.5">
                <span className="text-zinc-500">{new Date(a.created_at).toLocaleString()}</span> · {a.actor} · <code>{a.action}</code> · {a.entity_type}{a.entity_id ? ` #${a.entity_id}` : ""}
              </li>
            ))}
          </ul>
        </Section>
      )}
    </>
  );
}
