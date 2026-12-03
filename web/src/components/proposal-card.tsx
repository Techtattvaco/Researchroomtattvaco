import Link from "next/link";
import { ProposalActions } from "@/app/research/[id]/proposal-actions";
import type { InboxProposal } from "@/lib/api";
import { Badge, humanize } from "./ui";

const KIND_LABEL: Record<string, string> = {
  source: "Source (Scout)",
  evidence: "Quote (Reader)",
  claim: "Claim (Analyst)",
  contradiction: "Contradiction (Analyst)",
  dossier_section: "Dossier section (Writer)",
};

type DraftSentence = { text: string; claim_ids: number[] };

type Side = { evidence_id: number; basis: string; source_title: string };
type Link_ = { evidence_id: number; relationship: string; basis: string };

/** One agent proposal of any kind, with Approve / Reject for people who may decide. */
export function ProposalCard({ p, canDecide, showSession = false }: { p: InboxProposal; canDecide: boolean; showSession?: boolean }) {
  const d = p.payload as Record<string, unknown>;
  return (
    <li className="flex flex-wrap items-start justify-between gap-3 px-4 py-3 text-sm">
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone="info">{KIND_LABEL[p.kind] ?? humanize(p.kind)}</Badge>
          {showSession && p.research_session_id && (
            <Link href={`/research/${p.research_session_id}`} className="text-xs text-zinc-500 hover:underline">
              {p.session_title ?? `Research #${p.research_session_id}`}
            </Link>
          )}
        </div>

        {p.kind === "evidence" ? (
          <>
            <blockquote className="border-l-2 border-zinc-300 pl-3 italic dark:border-zinc-700">“{String(d.excerpt ?? "")}”</blockquote>
            <p className="text-xs text-zinc-500">{p.title}</p>
          </>
        ) : p.kind === "claim" ? (
          <>
            <p className="font-medium">{String(d.claim_text ?? p.title)}</p>
            <ul className="ml-4 list-disc text-xs text-zinc-600 dark:text-zinc-400">
              {((d.links as Link_[] | undefined) ?? []).map((l) => (
                <li key={l.evidence_id}>
                  {humanize(l.relationship)} · evidence #{l.evidence_id}: “{l.basis}”
                </li>
              ))}
            </ul>
          </>
        ) : p.kind === "dossier_section" ? (
          <>
            <p className="font-medium">{String(d.heading ?? p.title)}</p>
            <p className="leading-relaxed">
              {((d.sentences as DraftSentence[] | undefined) ?? []).map((s, i) => (
                <span key={i}>
                  {s.text} <span className="text-xs text-zinc-500">(claims {s.claim_ids.join(", ")})</span>{" "}
                </span>
              ))}
            </p>
          </>
        ) : p.kind === "contradiction" ? (
          <ul className="space-y-1">
            {((d.sides as Side[] | undefined) ?? []).map((s) => (
              <li key={s.evidence_id}>
                <span className="italic">“{s.basis}”</span>{" "}
                <span className="text-xs text-zinc-500">evidence #{s.evidence_id}, {s.source_title}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="font-medium">{p.title}</p>
        )}

        <p className="text-zinc-700 dark:text-zinc-300">
          <span className="text-xs font-medium uppercase tracking-wide text-zinc-500">
            {p.kind === "contradiction" ? "Disagreement: " : "Why: "}
          </span>
          {p.rationale}
        </p>
      </div>
      {canDecide && p.status === "unreviewed" && <ProposalActions proposalId={p.id} />}
    </li>
  );
}
