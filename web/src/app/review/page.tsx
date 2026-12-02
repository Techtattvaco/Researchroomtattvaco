import { Suspense } from "react";
import { AppHeader } from "@/components/app-header";
import { ProposalCard } from "@/components/proposal-card";
import { card, Empty, ErrorNote, Section } from "@/components/ui";
import { apiGet, getMe, type InboxProposal } from "@/lib/api";

const GROUPS: [string, string][] = [
  ["evidence", "Quotes from the Reader"],
  ["claim", "Claims from the Analyst"],
  ["contradiction", "Contradictions flagged by the Analyst"],
  ["source", "Sources from the Scout"],
];

export default function ReviewInboxPage() {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <AppHeader />
      <h1 className="text-2xl font-semibold">Review inbox</h1>
      <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">
        Everything the agents have proposed, across all research, waiting for a person. Approving applies it through
        the same checks as doing it by hand; nothing is verified by an agent.
      </p>
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}>
        <Inbox />
      </Suspense>
    </div>
  );
}

async function Inbox() {
  const [me, inbox] = await Promise.all([getMe(), apiGet<InboxProposal[]>("/proposals")]);
  if (!inbox.ok) return <ErrorNote>{inbox.error.message}</ErrorNote>;
  const canDecide = me.ok && me.data.permissions.includes("research.write");
  if (inbox.data.length === 0) {
    return <div className="mt-6"><Empty>Nothing to review. Agents&apos; proposals will appear here.</Empty></div>;
  }
  return (
    <>
      {GROUPS.map(([kind, title]) => {
        const items = inbox.data.filter((p) => p.kind === kind);
        if (items.length === 0) return null;
        return (
          <Section key={kind} title={`${title} (${items.length})`}>
            <ul className={`divide-y divide-zinc-200 dark:divide-zinc-800 ${card}`}>
              {items.map((p) => (
                <ProposalCard key={p.id} p={p} canDecide={canDecide} showSession />
              ))}
            </ul>
          </Section>
        );
      })}
    </>
  );
}
