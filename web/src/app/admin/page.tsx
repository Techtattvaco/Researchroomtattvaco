import { Suspense } from "react";
import { indexSearchNow, testAiConnection } from "@/app/actions";
import { ActionButton } from "@/components/action-button";
import { AppHeader } from "@/components/app-header";
import { Badge, card, ErrorNote, Section } from "@/components/ui";
import { apiGet, getMe, type AdminOverview, type EvalRun, type SearchIndexStatus, type UsageReport, type UsageRow } from "@/lib/api";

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
  const [me, data, report, evals, index] = await Promise.all([
    getMe(),
    apiGet<AdminOverview>("/admin/overview"),
    apiGet<UsageReport>("/admin/usage?days=30"),
    apiGet<EvalRun[]>("/admin/evals"),
    apiGet<SearchIndexStatus>("/admin/search-index"),
  ]);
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
      {report.ok && <UsageOverTime report={report.data} />}
      <Section title="Quality runs">
        {!evals.ok ? <ErrorNote>{evals.error.message}</ErrorNote> : evals.data.length === 0 ? (
          <p className="text-sm text-zinc-600 dark:text-zinc-400">
            No quality runs recorded yet. Before a release, run <code>python -m ops.eval_agents --record</code>: it
            scores the AI features on fixed test questions against the real model.
          </p>
        ) : (
          <div className={`overflow-auto ${card}`}>
            <table className="w-full text-left text-xs">
              <thead className="text-zinc-500"><tr><th className="px-2 py-1">When</th><th className="px-2 py-1">Suite</th><th className="px-2 py-1">Passed</th><th className="px-2 py-1">Model and prompts</th><th className="px-2 py-1">Tokens</th><th className="px-2 py-1">Cost</th><th className="px-2 py-1">Commit</th></tr></thead>
              <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                {evals.data.map((r) => (
                  <tr key={r.id} className="align-top">
                    <td className="px-2 py-1">{new Date(r.created_at).toLocaleString()}</td>
                    <td className="px-2 py-1 font-medium">{r.suite}</td>
                    <td className="px-2 py-1">
                      <Badge tone={r.passed === r.cases ? "good" : r.passed / Math.max(1, r.cases) >= 0.8 ? "warn" : "bad"}>{r.passed}/{r.cases}</Badge>
                      {r.failures.length > 0 && <div className="mt-1 text-zinc-500">Failed: {r.failures.map((f) => f.id).join(", ")}</div>}
                    </td>
                    <td className="px-2 py-1">{r.model}{Object.keys(r.prompts).length > 0 && ` · ${Object.entries(r.prompts).map(([n, v]) => `${n} v${v}`).join(", ")}`}</td>
                    <td className="px-2 py-1">{(r.input_tokens + r.output_tokens).toLocaleString()}</td>
                    <td className="px-2 py-1">{r.cost_usd !== null ? `$${r.cost_usd.toFixed(4)}` : "–"}</td>
                    <td className="px-2 py-1 font-mono">{r.git_commit?.slice(0, 7) ?? "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
      {index.ok && (
        <Section title="Search by meaning">
          <p className="text-sm">
            {index.data.enabled ? <>On ({index.data.model}). </> : <>Off: the library and the Copilot match words only. Set EMBEDDINGS_PROVIDER on the API to switch it on. </>}
            Indexed: {Object.keys(index.data.totals).map((k) => `${k} ${index.data.indexed[k] ?? 0}/${index.data.totals[k]}`).join(" · ")}.
            {index.data.enabled && " New records are indexed automatically within a few minutes."}
          </p>
          {canTest && index.data.enabled && <div className="mt-3"><ActionButton action={indexSearchNow} label="Index now" pendingLabel="Queueing…" /></div>}
        </Section>
      )}
      <Section title="Source providers">
        <ul className={`divide-y divide-zinc-200 text-sm dark:divide-zinc-800 ${card}`}>
          {providers.map((p) => <li key={p.name} className="px-3 py-2"><b>{p.name}</b>{p.organization && ` · ${p.organization}`} · {p.access_status} · {p.capabilities.join(", ")}</li>)}
        </ul>
      </Section>
    </>
  );
}

function tokens(r: UsageRow) {
  return r.input_tokens + r.output_tokens;
}

function UsageOverTime({ report }: { report: UsageReport }) {
  const peak = Math.max(1, ...report.daily.map(tokens));
  const total = report.daily.reduce((sum, r) => sum + tokens(r), 0);
  const cost = report.daily.reduce((sum, r) => sum + (r.cost_usd ?? 0), 0);
  return (
    <Section title={`AI usage, last ${report.days} days`}>
      <p className="text-sm">
        {total.toLocaleString()} tokens
        {report.pricing_configured ? ` · $${cost.toFixed(4)}` : " (cost unknown: set AI_INPUT_COST_PER_MILLION and AI_OUTPUT_COST_PER_MILLION on the API to see it)"}.
      </p>
      <div className={`mt-3 p-3 ${card}`}>
        <div className="flex h-28 items-end gap-0.5" role="img" aria-label="Tokens used per day">
          {report.daily.map((d) => (
            <div key={d.key} className="flex-1" title={`${d.key}: ${tokens(d).toLocaleString()} tokens, ${d.calls} calls${d.failures ? `, ${d.failures} failed` : ""}`}>
              <div className={`w-full rounded-t ${d.failures ? "bg-amber-500" : "bg-sky-500"}`} style={{ height: `${Math.max(tokens(d) ? 3 : 0, (tokens(d) / peak) * 100)}%` }} />
            </div>
          ))}
        </div>
        <div className="mt-1 flex justify-between text-[10px] text-zinc-500"><span>{report.daily[0]?.key}</span><span>{report.daily.at(-1)?.key}</span></div>
      </div>
      <div className={`mt-3 overflow-auto ${card}`}>
        <table className="w-full text-left text-xs">
          <thead className="text-zinc-500"><tr><th className="px-2 py-1">Feature</th><th className="px-2 py-1">Calls</th><th className="px-2 py-1">Failed</th><th className="px-2 py-1">Tokens</th><th className="px-2 py-1">Cost</th></tr></thead>
          <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
            {report.by_operation.map((r) => (
              <tr key={r.key}><td className="px-2 py-1">{r.key}</td><td className="px-2 py-1">{r.calls}</td><td className="px-2 py-1">{r.failures || "–"}</td><td className="px-2 py-1">{tokens(r).toLocaleString()}</td><td className="px-2 py-1">{r.cost_usd !== null ? `$${r.cost_usd.toFixed(4)}` : "–"}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
    </Section>
  );
}
