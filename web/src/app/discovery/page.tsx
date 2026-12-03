import Link from "next/link";
import { Suspense } from "react";
import { AppHeader } from "@/components/app-header";
import { Badge, card, Empty, ErrorNote, humanize, Section, statusTone } from "@/components/ui";
import { apiGet, getMe, type DiscoveryFeed, type RunView, type SessionChoice } from "@/lib/api";
import { DiscoveryCard } from "./discovery-card";
import { DiscoveryPanel } from "./discovery-panel";

type Search = Promise<{ status?: string }>;

export default function DiscoveryPage({ searchParams }: { searchParams: Search }) {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <AppHeader />
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}>
        <Feed searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

const ACTIVE = new Set(["queued", "running", "stop_requested"]);
const TABS: [string, string][] = [
  ["candidate", "To review"],
  ["approved", "Approved"],
  ["rejected", "Rejected"],
];

async function Feed({ searchParams }: { searchParams: Search }) {
  const { status: raw } = await searchParams;
  const status = TABS.some(([key]) => key === raw) ? raw! : "candidate";
  const [me, feed, sessions, runs] = await Promise.all([
    getMe(),
    apiGet<DiscoveryFeed>(`/discovery?status=${status}`),
    apiGet<SessionChoice[]>("/research/sessions"),
    apiGet<RunView[]>("/agent-runs"),
  ]);
  const canDecide = me.ok && me.data.permissions.includes("editorial.decide");
  const mine = (runs.ok ? runs.data : []).filter((r) => r.agent === "discovery");
  const active = mine.find((r) => ACTIVE.has(r.status));

  return (
    <main>
      <h1 className="text-2xl font-semibold">Discovery Feed</h1>
      <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">
        Each night the Discovery agent searches for newly published work on your active research and suggests new
        subjects. Every candidate rests on catalogue results it actually found; nothing is added until an editor
        approves it.
      </p>
      {feed.ok && feed.data.last_run && (
        <p className="mt-2 text-xs text-zinc-500">
          Last run {new Date(feed.data.last_run.created_at).toLocaleString()} ·{" "}
          <Badge tone={statusTone(feed.data.last_run.status)}>{humanize(feed.data.last_run.status)}</Badge>
          {feed.data.last_run.summary && ` · ${feed.data.last_run.summary}`}
          {feed.data.last_run.error && ` · ${feed.data.last_run.error}`}
        </p>
      )}

      {canDecide && (
        <Section title="Run Discovery now">
          <DiscoveryPanel activeRunId={active?.id ?? null} lastRun={mine.find((r) => !ACTIVE.has(r.status)) ?? null} />
        </Section>
      )}

      <nav aria-label="Feed status" className="mt-8 flex gap-1 border-b border-zinc-200 text-sm dark:border-zinc-800">
        {TABS.map(([key, label]) => (
          <Link
            key={key}
            href={key === "candidate" ? "/discovery" : `/discovery?status=${key}`}
            aria-current={status === key ? "page" : undefined}
            className={`-mb-px border-b-2 px-3 py-2 ${
              status === key ? "border-zinc-900 font-medium dark:border-zinc-100" : "border-transparent text-zinc-600 dark:text-zinc-400"
            }`}
          >
            {label}
            {feed.ok && feed.data.counts[key] ? ` (${feed.data.counts[key]})` : ""}
          </Link>
        ))}
      </nav>

      <div className="mt-4">
        {!feed.ok ? (
          <ErrorNote>{feed.error.message}</ErrorNote>
        ) : feed.data.items.length === 0 ? (
          <Empty>
            {status === "candidate"
              ? "Nothing waiting. New candidates appear here after the nightly run."
              : `No ${humanize(status)} candidates yet.`}
          </Empty>
        ) : (
          <ul className={`divide-y divide-zinc-200 dark:divide-zinc-800 ${card}`}>
            {feed.data.items.map((item) => (
              <DiscoveryCard key={item.id} item={item} canDecide={canDecide} sessions={sessions.ok ? sessions.data : []} />
            ))}
          </ul>
        )}
      </div>
    </main>
  );
}
