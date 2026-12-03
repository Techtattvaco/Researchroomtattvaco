import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { AppHeader } from "@/components/app-header";
import { Badge, card, Empty, ErrorNote, Section } from "@/components/ui";
import { apiGet, type CitationAudit, type SessionDetail } from "@/lib/api";

type Params = Promise<{ id: string }>;

export default function AuditPage({ params }: { params: Params }) {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <AppHeader />
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}><Audit params={params} /></Suspense>
    </div>
  );
}

async function Audit({ params }: { params: Params }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const sid = Number(id);
  const [detail, audit] = await Promise.all([
    apiGet<{ session: SessionDetail }>(`/research/sessions/${sid}`), apiGet<CitationAudit>(`/research/sessions/${sid}/audit`),
  ]);
  if (!detail.ok) {
    if (detail.error.status === 404) notFound();
    return <ErrorNote>{detail.error.message}</ErrorNote>;
  }
  if (!audit.ok) return <ErrorNote>{audit.error.message}</ErrorNote>;
  const { report, passed, gaps } = audit.data;
  return (
    <main>
      <Link href={`/research/${sid}/evidence`} className="text-sm text-zinc-600 hover:underline dark:text-zinc-400">← Evidence Centre</Link>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <h1 className="text-2xl font-semibold">Citation audit</h1>
        {passed ? <Badge tone="good">no critical issues</Badge> : <Badge tone="bad">critical issues</Badge>}
      </div>
      <p className="mt-2 text-sm">
        {report.claims_total} claims · {report.claims_supported} supported · {report.claims_unverified} unverified · {report.citations_total} citations ·
        AI support checks on {report.links_ai_checked} of {report.links_total} evidence links.
      </p>
      <Section title={`Issues (${report.issues.length})`}>
        {report.issues.length === 0 ? <Empty>No issues found.</Empty> : (
          <ul className={`divide-y divide-zinc-200 text-sm dark:divide-zinc-800 ${card}`}>
            {report.issues.map((i, n) => (
              <li key={n} className="px-3 py-2">
                <Badge tone={i.severity === "critical" ? "bad" : i.severity === "warning" ? "warn" : "neutral"}>{i.severity}</Badge> {i.message}
                <div className="text-xs text-zinc-500">Claim #{i.claim_id}: {i.claim_text.slice(0, 140)}</div>
              </li>
            ))}
          </ul>
        )}
        {report.notes.map((n, i) => <p key={i} className="mt-2 text-xs text-zinc-500">{n}</p>)}
      </Section>
      <Section title="Research gaps">
        {gaps.claims_without_evidence.length > 0 && (
          <><h3 className="text-sm font-medium">Claims with no evidence ({gaps.claims_without_evidence.length})</h3>
            <ul className="ml-5 list-disc text-sm">{gaps.claims_without_evidence.map((c) => <li key={c.id}>{c.text}</li>)}</ul></>
        )}
        {gaps.uncertainties.length > 0 && (
          <><h3 className="mt-3 text-sm font-medium">Uncertainties from the accepted plan</h3>
            <ul className="ml-5 list-disc text-sm">{gaps.uncertainties.map((u, i) => <li key={i}>{u}</li>)}</ul></>
        )}
        {gaps.supporting_questions.length > 0 && (
          <><h3 className="mt-3 text-sm font-medium">Supporting questions to answer</h3>
            <ul className="ml-5 list-disc text-sm">{gaps.supporting_questions.map((q, i) => <li key={i}>{q}</li>)}</ul></>
        )}
        {!gaps.claims_without_evidence.length && !gaps.uncertainties.length && !gaps.supporting_questions.length && <Empty>No gaps recorded.</Empty>}
      </Section>
    </main>
  );
}
