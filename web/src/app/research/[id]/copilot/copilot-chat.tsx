"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Badge, buttonClass, card, ErrorNote, humanize, type Tone } from "@/components/ui";
import type { CopilotMessage, CopilotRecord, CopilotSentence } from "@/lib/api";

type Pending = {
  question: string;
  sentences: CopilotSentence[];
  records: Record<string, CopilotRecord>;
  searching: boolean;
};

/**
 * The Copilot conversation. A question is posted to /api/copilot/{id} (a same-origin relay that
 * adds the person's token); the answer arrives as server-sent events, one checked sentence at a
 * time. The server never sends a sentence that failed the grounding check.
 */
export function CopilotChat({
  sessionId,
  initial,
  canAsk,
  blockedReason,
  emptyCorpus,
}: {
  sessionId: number;
  initial: CopilotMessage[];
  canAsk: boolean;
  blockedReason: string | null;
  emptyCorpus: boolean;
}) {
  const [messages, setMessages] = useState<CopilotMessage[]>(initial);
  const [pending, setPending] = useState<Pending | null>(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [messages.length, pending?.sentences.length]);

  async function ask() {
    const question = draft.trim();
    if (question.length < 3 || pending) return;
    setError(null);
    setPending({ question, sentences: [], records: {}, searching: true });
    setDraft("");
    let res: Response;
    try {
      res = await fetch(`/api/copilot/${sessionId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: question }),
      });
    } catch {
      return fail("Couldn't reach Research Room. Check your connection and try again.", question);
    }
    if (!res.ok || !res.body) {
      const body = await res.json().catch(() => ({}));
      return fail(body?.message ?? "The Copilot couldn't answer.", question);
    }

    const stored: CopilotMessage[] = [];
    let finished = false;
    try {
      for await (const [event, data] of readEvents(res.body)) {
        if (event === "question") stored.push(data as CopilotMessage);
        else if (event === "retrieval") {
          const records = (data as { records: Record<string, CopilotRecord> }).records;
          setPending((p) => p && { ...p, records, searching: false });
        } else if (event === "sentence") {
          const s = data as CopilotSentence;
          setPending((p) => p && { ...p, searching: false, sentences: [...p.sentences, s] });
        } else if (event === "done") {
          stored.push((data as { message: CopilotMessage }).message);
          finished = true;
        } else if (event === "error") {
          const d = data as { message: string; answer?: CopilotMessage };
          if (d.answer) stored.push(d.answer);
          setError(d.message);
          finished = true;
        }
      }
    } catch {
      finished = true;
      setError("The connection dropped. The answer is still saved; reload the page to see it.");
    }
    if (!finished) setError("The answer was cut off. Reload the page to see what was saved.");
    setMessages((m) => [...m, ...stored]);
    setPending(null);
  }

  function fail(message: string, question: string) {
    setError(message);
    setPending(null);
    setDraft(question); // give the question back so it isn't lost
  }

  return (
    <div className="mt-6">
      {emptyCorpus && (
        <p className="mb-4 rounded-md bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">
          Nothing has been recorded in this session yet, so every answer will be &ldquo;not found&rdquo;. Record evidence
          from your sources first (for now, in the Evidence Centre of the classic app).
        </p>
      )}

      <ol className="space-y-6">
        {messages.length === 0 && !pending && (
          <li className="text-sm text-zinc-600 dark:text-zinc-400">
            Try: &ldquo;What do we know about …?&rdquo;, &ldquo;Which evidence disagrees about …?&rdquo; or &ldquo;What
            is still unverified?&rdquo;
          </li>
        )}
        {messages.map((m) =>
          m.role === "person" ? (
            <Question key={m.id} text={m.content} />
          ) : (
            <Answer key={m.id} id={`m${m.id}`} sessionId={sessionId} message={m} />
          ),
        )}
        {pending && (
          <>
            <Question text={pending.question} />
            <li className={`${card} p-4`} aria-live="polite" aria-busy="true">
              {pending.searching && <p className="text-sm text-zinc-500">Searching this session&apos;s records…</p>}
              {!pending.searching && pending.sentences.length === 0 && (
                <p className="text-sm text-zinc-500">Writing an answer and checking every sentence…</p>
              )}
              <Sentences id="pending" sentences={pending.sentences} />
              {pending.sentences.length > 0 && (
                <span className="mt-2 inline-block h-2 w-2 animate-pulse rounded-full bg-sky-500" aria-label="still answering" />
              )}
            </li>
          </>
        )}
      </ol>
      <div ref={bottom} />
      {error && <ErrorNote>{error}</ErrorNote>}

      {canAsk && !blockedReason ? (
        <form
          className="mt-6 flex flex-col gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void ask();
          }}
        >
          <label htmlFor="copilot-question" className="sr-only">
            Your question
          </label>
          <textarea
            id="copilot-question"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void ask();
              }
            }}
            rows={2}
            maxLength={1000}
            placeholder="Ask about this session's evidence and claims…"
            className="w-full rounded-md border border-zinc-300 bg-transparent p-3 text-sm dark:border-zinc-700"
            disabled={pending !== null}
          />
          <div className="flex items-center justify-between gap-2 text-xs text-zinc-500">
            <span>Enter to send · Shift+Enter for a new line</span>
            <button type="submit" className={buttonClass.primary} disabled={pending !== null || draft.trim().length < 3}>
              {pending ? "Answering…" : "Ask"}
            </button>
          </div>
        </form>
      ) : (
        <p className="mt-6 text-sm text-zinc-600 dark:text-zinc-400">{blockedReason}</p>
      )}
    </div>
  );
}

function Question({ text }: { text: string }) {
  return (
    <li className="ml-auto max-w-[85%] whitespace-pre-wrap rounded-lg bg-zinc-100 px-4 py-2 text-sm dark:bg-zinc-800">
      {text}
    </li>
  );
}

function Answer({ id, sessionId, message }: { id: string; sessionId: number; message: CopilotMessage }) {
  const cited = orderedCitations(message.sentences, message.records);
  const notFound = message.sentences.some((s) => s.status === "not_found");
  return (
    <li className={`${card} p-4`}>
      <Sentences id={id} sentences={message.sentences} />
      {message.status === "failed" && (
        <p className="mt-2 text-xs text-red-700 dark:text-red-300">
          The answer stopped early{message.error ? `: ${message.error}` : "."}
        </p>
      )}
      {message.removed > 0 && (
        <p className="mt-2 text-xs text-zinc-500">
          {message.removed} sentence{message.removed === 1 ? " was" : "s were"} removed because{" "}
          {message.removed === 1 ? "it" : "they"} didn&apos;t cite a record from this session.
        </p>
      )}
      {notFound && (
        <p className="mt-2 text-xs text-zinc-500">
          Missing something? <Link href={`/research/${sessionId}`} className="underline">Run research</Link> to find
          new sources, then record evidence from them.
        </p>
      )}
      {cited.length > 0 && (
        <details className="mt-3 border-t border-zinc-200 pt-3 dark:border-zinc-800" open>
          <summary className="cursor-pointer text-xs font-medium uppercase tracking-wide text-zinc-500">
            Records cited ({cited.length})
          </summary>
          <ul className="mt-2 space-y-2">
            {cited.map((k) => (
              <RecordItem key={k} id={`${id}-${k}`} record={message.records[k]} />
            ))}
          </ul>
        </details>
      )}
    </li>
  );
}

function Sentences({ id, sentences }: { id: string; sentences: CopilotSentence[] }) {
  if (sentences.length === 0) return null;
  return (
    <p className="text-sm leading-relaxed">
      {sentences.map((s, i) => (
        <span key={i} className={s.status === "not_found" ? "italic text-amber-800 dark:text-amber-300" : undefined}>
          {s.text}
          {s.citations.map((k) => (
            <a
              key={k}
              href={`#${id}-${k}`}
              className="ml-1 rounded bg-sky-50 px-1 align-baseline font-mono text-[11px] text-sky-800 no-underline hover:bg-sky-100 dark:bg-sky-950 dark:text-sky-300"
              aria-label={`cites ${k}`}
            >
              {k}
            </a>
          ))}{" "}
        </span>
      ))}
    </p>
  );
}

const CLAIM_TONE: Record<string, Tone> = { supported: "good", disputed: "warn", contradicted: "bad" };

function RecordItem({ id, record }: { id: string; record: CopilotRecord }) {
  return (
    <li id={id} className="scroll-mt-24 rounded-md p-2 text-sm target:bg-sky-50 dark:target:bg-sky-950">
      <span className="mr-2 font-mono text-xs text-zinc-500">{record.key}</span>
      {record.kind === "evidence" ? (
        <>
          <q className="text-zinc-800 dark:text-zinc-200">{record.excerpt}</q>
          <span className="mt-0.5 block text-xs text-zinc-500">
            {record.source_title}
            {record.locator ? ` · ${record.locator}` : " · no locator recorded"}
            {record.retracted && <span className="ml-1 font-medium text-red-700 dark:text-red-300">· retracted source</span>}
          </span>
        </>
      ) : (
        <>
          <span>{record.text}</span>{" "}
          <Badge tone={CLAIM_TONE[record.status] ?? "neutral"}>claim · {humanize(record.status)}</Badge>
          {record.evidence.length > 0 && (
            <span className="mt-0.5 block text-xs text-zinc-500">
              Evidence: {record.evidence.map((e) => `${e.key} ${humanize(e.relationship)}`).join(", ")}
            </span>
          )}
        </>
      )}
    </li>
  );
}

/** Cited records in order of first use; a cited claim's evidence follows it. */
function orderedCitations(sentences: CopilotSentence[], records: Record<string, CopilotRecord>): string[] {
  const keys: string[] = [];
  const add = (k: string) => {
    if (keys.includes(k) || !records[k]) return;
    keys.push(k);
    const r = records[k];
    if (r.kind === "claim") r.evidence.forEach((e) => add(e.key));
  };
  for (const s of sentences) s.citations.forEach(add);
  return keys;
}

/** Parses a server-sent events body into [event, data] pairs. */
async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<[string, unknown]> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let end: number;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data.push(line.slice(6));
      }
      if (data.length) yield [event, JSON.parse(data.join("\n"))];
    }
  }
}
