"use client";

import { useActionState, useState, useTransition } from "react";
import {
  addClaim,
  addEvidence,
  editClaimText,
  extractClaims,
  importClaims,
  linkEvidence,
  setVerification,
  supportCheck,
  unlinkEvidence,
  type ActionState,
} from "@/app/actions";
import { ActionButton } from "@/components/action-button";
import { buttonClass, ErrorNote, humanize } from "@/components/ui";
import type { ClaimDetail, EvidenceItem, ExtractedClaim } from "@/lib/api";

const input = "rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-900";
const LOCATORS = ["page", "section", "paragraph", "timestamp", "archival_reference", "url_fragment", "other"];
const RELATIONSHIPS = ["supports", "partially_supports", "contextualizes", "contradicts"];
const EDITORIAL = ["supported", "disputed", "contradicted"];
const STATUSES = ["unsupported", "pending_review", "supported", "disputed", "contradicted", "withdrawn"];
const CONFIDENCE = ["unassessed", "low", "medium", "high"];

function Form({ action, children, submit }: { action: (s: ActionState, f: FormData) => Promise<ActionState>; children: React.ReactNode; submit: string }) {
  const [state, formAction, pending] = useActionState<ActionState, FormData>(action, null);
  return (
    <form action={formAction} className="flex flex-wrap items-end gap-2 text-sm">
      {children}
      <button className={buttonClass.secondary} disabled={pending}>{pending ? "Saving…" : submit}</button>
      {state?.error && <div className="w-full"><ErrorNote>{state.error}</ErrorNote></div>}
    </form>
  );
}

export function AddEvidenceForm({ sessionId, sources }: { sessionId: number; sources: { id: number; title: string }[] }) {
  if (!sources.length) return null;
  return (
    <details className="text-sm">
      <summary className="cursor-pointer font-medium">Add evidence by hand</summary>
      <div className="mt-2">
        <Form action={addEvidence.bind(null, sessionId)} submit="Add evidence">
          <label className="flex flex-col gap-1">Source
            <select name="source_id" className={`${input} max-w-xs`}>{sources.map((s) => <option key={s.id} value={s.id}>{s.title.slice(0, 70)}</option>)}</select></label>
          <label className="flex w-full flex-col gap-1">Excerpt (exact words from the source)
            <textarea name="excerpt" required minLength={10} rows={3} className={input} /></label>
          <label className="flex flex-col gap-1">Locator
            <select name="locator_type" className={input}>{LOCATORS.map((l) => <option key={l} value={l}>{humanize(l)}</option>)}</select></label>
          <label className="flex flex-col gap-1">Where (e.g. page 214)
            <input name="locator_value" required className={input} /></label>
          <label className="flex flex-col gap-1">Notes
            <input name="notes" className={`${input} w-64`} /></label>
        </Form>
      </div>
    </details>
  );
}

export function AddClaimForm({ sessionId }: { sessionId: number }) {
  return (
    <details className="text-sm">
      <summary className="cursor-pointer font-medium">Add a claim by hand</summary>
      <div className="mt-2">
        <Form action={addClaim.bind(null, sessionId)} submit="Add claim">
          <label className="flex w-full flex-col gap-1">Claim
            <textarea name="claim_text" required minLength={10} maxLength={2000} rows={2} className={input} /></label>
          <label className="flex flex-col gap-1">Type
            <select name="claim_type" className={input}><option value="factual">Factual</option><option value="interpretation">Interpretation</option><option value="contextual">Contextual</option></select></label>
        </Form>
      </div>
    </details>
  );
}

/** AI-suggested claims from one excerpt; a person chooses which to import (as pending review). */
export function SuggestClaims({ sessionId, evidenceId }: { sessionId: number; evidenceId: number }) {
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ suggestionId: number; candidates: ExtractedClaim[] } | null>(null);
  const [chosen, setChosen] = useState<number[]>([]);
  const [done, setDone] = useState(false);

  if (done) return <p role="status" className="text-xs text-emerald-700 dark:text-emerald-400">Imported as pending review.</p>;
  if (!result) {
    return (
      <span>
        <button type="button" className="text-xs text-sky-700 hover:underline disabled:opacity-50 dark:text-sky-400" disabled={pending}
          onClick={() => start(async () => {
            setError(null);
            const res = await extractClaims(evidenceId);
            if (res.error) setError(res.error);
            else if (res.candidates && res.suggestionId) {
              setResult({ suggestionId: res.suggestionId, candidates: res.candidates });
              setChosen(res.candidates.map((c, i) => (c.basis_found ? i : -1)).filter((i) => i >= 0));
            }
          })}>
          {pending ? "Asking AI…" : "Suggest claims (AI)"}
        </button>
        {error && <span role="alert" className="ml-2 text-xs text-red-700 dark:text-red-300">{error}</span>}
      </span>
    );
  }
  return (
    <div className="mt-2 rounded-md border border-sky-200 p-2 text-xs dark:border-sky-900">
      <p className="mb-1 text-zinc-500">AI suggestions. Choose which to import; each starts as pending review.</p>
      {result.candidates.length === 0 && <p>No claims suggested.</p>}
      {result.candidates.map((c, i) => (
        <label key={i} className="flex items-start gap-2 py-0.5">
          <input type="checkbox" disabled={!c.basis_found} checked={chosen.includes(i)}
            onChange={(e) => setChosen((x) => (e.target.checked ? [...x, i] : x.filter((y) => y !== i)))} />
          <span>
            {c.claim_text} <span className="text-zinc-500">({humanize(c.relationship)}; basis “{c.excerpt_basis}”)</span>
            {!c.basis_found && <span className="block text-amber-700 dark:text-amber-300">Its quoted basis isn&apos;t copied exactly from the excerpt, or is too short to show what the claim rests on, so it can&apos;t be imported.</span>}
          </span>
        </label>
      ))}
      {chosen.length > 0 && (
        <ActionButton label={`Import ${chosen.length}`} action={async () => {
          const res = await importClaims(sessionId, evidenceId, result.suggestionId, chosen.map((i) => result.candidates[i].index));
          if (!res?.error) setDone(true);
          return res;
        }} />
      )}
    </div>
  );
}

export function ClaimControls({ claim, evidence, canEditorial }: { claim: ClaimDetail; evidence: EvidenceItem[]; canEditorial: boolean }) {
  const [open, setOpen] = useState<null | "verify" | "link" | "edit">(null);
  const linked = new Set(claim.links.map((l) => l.evidence.id));
  const statuses = STATUSES.filter((s) => canEditorial || !EDITORIAL.includes(s));
  return (
    <div className="mt-2 space-y-2 text-xs">
      {claim.links.length > 0 && (
        <ul className="space-y-1">
          {claim.links.map((l) => (
            <li key={l.id} className="flex flex-wrap items-center gap-2">
              <span className="text-zinc-600 dark:text-zinc-400">{humanize(l.relationship)}: evidence #{l.evidence.id} “{l.evidence.excerpt.slice(0, 90)}{l.evidence.excerpt.length > 90 ? "…" : ""}”</span>
              <ActionButton label="AI check" pendingLabel="Checking…" action={supportCheck.bind(null, l.id)} />
              <ActionButton label="Unlink" variant="danger" action={async () => {
                const reason = window.prompt("Why remove this link? (the evidence itself is kept)");
                return reason ? unlinkEvidence(l.id, reason) : null;
              }} />
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap gap-2">
        {(["verify", "link", "edit"] as const).map((k) => (
          <button key={k} type="button" className={buttonClass.secondary} onClick={() => setOpen(open === k ? null : k)}>
            {{ verify: "Set status", link: "Link evidence", edit: "Edit wording" }[k]}
          </button>
        ))}
      </div>
      {open === "verify" && (
        <Form action={setVerification.bind(null, claim.id)} submit="Save status">
          <label className="flex flex-col gap-1">Status
            <select name="status" defaultValue={claim.verification_status} className={input}>{statuses.map((s) => <option key={s} value={s}>{humanize(s)}</option>)}</select></label>
          <label className="flex flex-col gap-1">Confidence
            <select name="confidence" defaultValue={claim.confidence_level} className={input}>{CONFIDENCE.map((c) => <option key={c} value={c}>{humanize(c)}</option>)}</select></label>
          <label className="flex flex-col gap-1">Rationale (needed for a confidence level)
            <input name="rationale" className={`${input} w-72`} /></label>
          {!canEditorial && <p className="w-full text-zinc-500">Supported, disputed and contradicted are editorial decisions (editor, admin or owner).</p>}
        </Form>
      )}
      {open === "link" && (
        <Form action={linkEvidence.bind(null, claim.id)} submit="Link">
          <label className="flex flex-col gap-1">Evidence
            <select name="evidence_id" className={`${input} max-w-sm`}>
              {evidence.filter((e) => !linked.has(e.id)).map((e) => <option key={e.id} value={e.id}>#{e.id} {e.excerpt.slice(0, 60)}</option>)}
            </select></label>
          <label className="flex flex-col gap-1">Relationship
            <select name="relationship" className={input}>{RELATIONSHIPS.map((r) => <option key={r} value={r}>{humanize(r)}</option>)}</select></label>
          <label className="flex flex-col gap-1">Note
            <input name="reviewer_notes" className={`${input} w-56`} /></label>
        </Form>
      )}
      {open === "edit" && (
        <Form action={editClaimText.bind(null, claim.id)} submit="Save wording">
          <label className="flex w-full flex-col gap-1">New wording
            <textarea name="new_text" defaultValue={claim.claim_text} required minLength={10} rows={2} className={input} /></label>
          <label className="flex flex-col gap-1">Reason
            <input name="reason" required minLength={3} className={`${input} w-72`} /></label>
          <p className="w-full text-zinc-500">Changing the wording of a verified claim sends it back for review.</p>
        </Form>
      )}
    </div>
  );
}
