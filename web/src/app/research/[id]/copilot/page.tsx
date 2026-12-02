import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { AppHeader } from "@/components/app-header";
import { ErrorNote } from "@/components/ui";
import { apiGet, getMe, type CopilotConversation, type SessionDetail } from "@/lib/api";
import { CopilotChat } from "./copilot-chat";

type Params = Promise<{ id: string }>;

export default function CopilotPage({ params }: { params: Params }) {
  return (
    <div className="mx-auto max-w-3xl px-4 py-8">
      <AppHeader />
      <Suspense fallback={<p className="mt-4 text-sm text-zinc-500">Loading…</p>}>
        <Copilot params={params} />
      </Suspense>
    </div>
  );
}

async function Copilot({ params }: { params: Params }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const sid = Number(id);

  const [me, detail, convo] = await Promise.all([
    getMe(),
    apiGet<{ session: SessionDetail }>(`/research/sessions/${sid}`),
    apiGet<CopilotConversation>(`/research/sessions/${sid}/copilot`),
  ]);
  if (!detail.ok) {
    if (detail.error.status === 404) notFound();
    return <ErrorNote>{detail.error.message}</ErrorNote>;
  }
  const session = detail.data.session;
  const canAsk = me.ok && me.data.permissions.includes("research.write");
  const aiNote = me.ok && me.data.ai.state !== "available" ? me.data.ai.message : null;

  return (
    <main>
      <Link href={`/research/${sid}`} className="text-sm text-zinc-600 hover:underline dark:text-zinc-400">
        ← {session.title}
      </Link>
      <h1 className="mt-3 text-2xl font-semibold">Copilot</h1>
      <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">
        Answers come only from this session&apos;s recorded evidence and claims. Every sentence cites what it rests on,
        or says it wasn&apos;t found. Sentences that can&apos;t be tied to a record are removed before you see them.
        {convo.ok && (
          <>
            {" "}
            It can draw on <strong>{convo.data.corpus.evidence}</strong> evidence record
            {convo.data.corpus.evidence === 1 ? "" : "s"} and <strong>{convo.data.corpus.claims}</strong> claim
            {convo.data.corpus.claims === 1 ? "" : "s"}.
          </>
        )}
      </p>
      {!convo.ok ? (
        <ErrorNote>{convo.error.message}</ErrorNote>
      ) : (
        <CopilotChat
          sessionId={sid}
          initial={convo.data.messages}
          canAsk={canAsk}
          blockedReason={!canAsk ? "Your role can read research but not ask the Copilot." : aiNote}
          emptyCorpus={convo.data.corpus.evidence + convo.data.corpus.claims === 0}
        />
      )}
    </main>
  );
}
