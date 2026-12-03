import { Suspense } from "react";
import { testAiConnection } from "@/app/actions";
import { ActionButton } from "@/components/action-button";
import { AppHeader } from "@/components/app-header";
import { Badge, card, ErrorNote, Section } from "@/components/ui";
import { apiGet, getMe, type AdminOverview } from "@/lib/api";

export default function AdminPage() {
  return (
    <div className="mx-auto max-w-5xl px-4 py-8">
      <AppHeader />
      <h1 className="text-2xl font-semibold">Administration</h1>
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}><Admin /></Suspense>
    </div>
  );
}

async function Admin() {
  const [me, data] = await Promise.all([getMe(), apiGet<AdminOverview>("/admin/overview")]);
  if (!data.ok) return <ErrorNote>{data.error.message}</ErrorNote>;
  const { health, checks, usage, today, recent, providers } = data.data;
  const canTest = me.ok && me.data.permissions.includes("settings.manage");
  return (
    <>
      <Section title="System">
        <dl className={`grid gap-x-6 gap-y-1 p-4 text-sm sm:grid-cols-2 ${card}`}>
          <div>Environment: <b>{health.app_env}</b></div>
          <div>Database: <b>{health.database_backend}</b> {health.database_reachable ? <Badge tone="good">reachable</Badge> : <Badge tone="bad">unreachable</Badge>}</div>
          <div>Schema: <b>{health.schema_current ?? "?"}</b> (code {health.schema_head ?? "?"}){health.schema_ahead && <Badge tone="warn">database ahead</Badge>}</div>
          <div>AI: <b>{health.ai_provider}</b> · {health.ai_model ?? "no model"} {health.ai_configured ? <Badge tone="good">configured</Badge> : <Badge tone="warn">not configured</Badge>}</div>
          {health.error && <div className="sm:col-span-2 text-red-700 dark:text-red-300">{health.error}</div>}
        </dl>
        {canTest && <div className="mt-3"><ActionButton action={testAiConnection} label="Test AI connection" pendingLabel="Testing…" /></div>}
      </Section>
      <Section title="Health checks">
        <ul className={`divide-y divide-zinc-200 text-sm dark:divide-zinc-800 ${card}`}>
          {checks.map(([status, name, detail]) => (
            <li key={name} className="flex gap-3 px-3 py-2"><Badge tone={status === "PASS" ? "good" : status === "WARN" ? "warn" : "bad"}>{status}</Badge><b>{name}</b><span className="text-zinc-600 dark:text-zinc-400">{detail}</span></li>
          ))}
        </ul>
      </Section>
      <Section title="AI usage">
        <p className="text-sm">
          Today: <b>{today.tokens.toLocaleString()}</b> tokens{today.cost_usd ? ` · $${today.cost_usd.toFixed(4)}` : ""}. All time: {usage.calls} calls ({usage.succeeded} succeeded), {(usage.input_tokens + usage.output_tokens).toLocaleString()} tokens
          {usage.cost_usd !== null ? ` · $${usage.cost_usd.toFixed(4)}` : ""}{usage.unpriced_calls ? ` (${usage.unpriced_calls} unpriced)` : ""}.
        </p>
        <div className={`mt-3 max-h-96 overflow-auto ${card}`}>
          <table className="w-full text-left text-xs">
            <thead className="text-zinc-500"><tr><th className="px-2 py-1">When</th><th className="px-2 py-1">Operation</th><th className="px-2 py-1">Prompt</th><th className="px-2 py-1">Status</th><th className="px-2 py-1">Tokens</th><th className="px-2 py-1">Latency</th></tr></thead>
            <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
              {recent.map((r, i) => (
                <tr key={i}><td className="px-2 py-1">{new Date(r.created_at).toLocaleString()}</td><td className="px-2 py-1">{r.operation}</td><td className="px-2 py-1">{r.prompt}</td>
                  <td className="px-2 py-1">{r.status}{r.error_type ? ` (${r.error_type})` : ""}</td><td className="px-2 py-1">{(r.input_tokens ?? 0) + (r.output_tokens ?? 0)}</td><td className="px-2 py-1">{r.latency_ms ?? "–"} ms</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>
      <Section title="Source providers">
        <ul className={`divide-y divide-zinc-200 text-sm dark:divide-zinc-800 ${card}`}>
          {providers.map((p) => <li key={p.name} className="px-3 py-2"><b>{p.name}</b>{p.organization && ` · ${p.organization}`} · {p.access_status} · {p.capabilities.join(", ")}</li>)}
        </ul>
      </Section>
    </>
  );
}
