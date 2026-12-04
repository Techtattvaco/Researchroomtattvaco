import Link from "next/link";
import type { ResearchBrief } from "@/lib/api";
import { Badge, card, statusTone } from "./ui";

/** A Deep research brief: sections, each sentence with the quotes it rests on, and the quotes with
 *  their source, locator and review status. A draft until the quotes are reviewed. */
export function ResearchBriefView({ brief }: { brief: ResearchBrief }) {
  const quotes = Object.values(brief.quotes);
  const unreviewed = quotes.filter((q) => q.status === "unreviewed").length;
  const anchor = (key: string) => `brief-${brief.id}-${key}`;
  return (
    <article className={`${card} p-4 text-sm`}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-medium">{brief.title}</h3>
        <Badge tone="warn">Draft from unreviewed quotes</Badge>
        <span className="text-xs text-zinc-500">{new Date(brief.created_at).toLocaleString()}</span>
      </div>
      <p className="mt-1 text-xs text-zinc-500">
        Every sentence cites quotes copied word for word from the sources, or says what wasn&apos;t found.{" "}
        {brief.support_check === "done" && "Each cited sentence was checked against its quotes."}
        {brief.support_check === "partial" && "Some sentences couldn't be checked against their quotes; they are marked “not checked”."}
        {brief.support_check === "unavailable" && "The sentences couldn't be checked against their quotes (the check was unavailable); read them against the quotes yourself."}
        {brief.removed > 0 && ` ${brief.removed} sentence${brief.removed === 1 ? " was" : "s were"} removed for citing nothing.`}
        {unreviewed > 0 && (
          <>
            {" "}
            {unreviewed} quote{unreviewed === 1 ? " is" : "s are"} waiting for review in the{" "}
            <Link href="/review" className="underline">review inbox</Link>.
          </>
        )}
      </p>
      {brief.sections.map((sec, i) => (
        <section key={i} className="mt-4">
          <h4 className="font-medium">{sec.heading}</h4>
          <p className="mt-1 leading-relaxed">
            {sec.sentences.map((s, j) => (
              <span key={j} className={s.status === "not_found" ? "italic text-amber-800 dark:text-amber-300" : undefined}>
                {s.text}
                {s.support === "partially_supports" && (
                  <span tabIndex={0} title={s.support_note ?? undefined}
                    className="ml-1 rounded border border-amber-300 px-1 text-[11px] text-amber-800 dark:border-amber-700 dark:text-amber-300">
                    partly supported{s.support_note ? `: ${s.support_note}` : ""}
                  </span>
                )}
                {s.support === "unchecked" && (
                  <span className="ml-1 rounded border border-zinc-300 px-1 text-[11px] text-zinc-600 dark:border-zinc-700 dark:text-zinc-400">
                    not checked
                  </span>
                )}
                {s.citations.map((k) => (
                  <a key={k} href={`#${anchor(k)}`} aria-label={`cites quote ${k}`}
                    className="ml-1 rounded bg-sky-50 px-1 font-mono text-[11px] text-sky-800 no-underline hover:bg-sky-100 dark:bg-sky-950 dark:text-sky-300">
                    {k}
                  </a>
                ))}{" "}
              </span>
            ))}
          </p>
        </section>
      ))}
      {brief.unsupported.length > 0 && (
        <details className="mt-4 border-t border-zinc-200 pt-3 dark:border-zinc-800">
          <summary className="cursor-pointer text-xs font-medium uppercase tracking-wide text-zinc-500">
            Removed by the support check ({brief.unsupported.length})
          </summary>
          <p className="mt-1 text-xs text-zinc-500">These sentences cited real quotes, but the quotes don&apos;t say what the sentence said.</p>
          <ul className="mt-2 space-y-2">
            {brief.unsupported.map((u, i) => (
              <li key={i} className="rounded-md bg-zinc-50 p-2 dark:bg-zinc-900">
                <s className="text-zinc-600 dark:text-zinc-400">{u.text}</s>{" "}
                {u.citations.map((k) => (
                  <a key={k} href={`#${anchor(k)}`} className="ml-1 font-mono text-[11px] text-sky-800 dark:text-sky-300">{k}</a>
                ))}
                <span className="mt-0.5 block text-xs text-zinc-600 dark:text-zinc-400">
                  {u.assessment === "contradicts" ? "Contradicted by its quote" : "Not supported by its quote"}: {u.reason}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {quotes.length > 0 && (
        <details className="mt-4 border-t border-zinc-200 pt-3 dark:border-zinc-800" open>
          <summary className="cursor-pointer text-xs font-medium uppercase tracking-wide text-zinc-500">Quotes cited ({quotes.length})</summary>
          <ul className="mt-2 space-y-2">
            {quotes.map((q) => (
              <li key={q.key} id={anchor(q.key)} className="scroll-mt-24 rounded-md p-2 target:bg-sky-50 dark:target:bg-sky-950">
                <span className="mr-2 font-mono text-xs text-zinc-500">{q.key}</span>
                <q>{q.excerpt}</q>{" "}
                <Badge tone={statusTone(q.status)}>{q.status}</Badge>
                <span className="mt-0.5 block text-xs text-zinc-500">{[q.source_title, q.locator].filter(Boolean).join(" · ")}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </article>
  );
}
