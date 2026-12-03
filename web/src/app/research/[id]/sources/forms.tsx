"use client";

import { useActionState } from "react";
import { addDependency, assessQuality, classifySource, removeDependency, type ActionState } from "@/app/actions";
import { ActionButton } from "@/components/action-button";
import { buttonClass, ErrorNote, humanize } from "@/components/ui";

const input = "rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-900";
const TYPES = ["primary", "secondary", "tertiary", "community_oral", "unclassified"];
const ACCESS = ["discovered", "metadata_available", "full_text_accessible", "restricted", "inaccessible", "removed", "access_unknown"];
const RUBRIC: [string, number][] = [["authority", 25], ["methodology", 25], ["relevance", 20], ["corroboration", 20], ["context", 10]];
const DEPENDENCY = ["derived_from", "repeats", "same_original"];

function Form({ action, submit, children }: { action: (s: ActionState, f: FormData) => Promise<ActionState>; submit: string; children: React.ReactNode }) {
  const [state, formAction, pending] = useActionState<ActionState, FormData>(action, null);
  return (
    <form action={formAction} className="flex flex-wrap items-end gap-2 text-xs">
      {children}
      <button className={buttonClass.secondary} disabled={pending}>{pending ? "Saving…" : submit}</button>
      {state?.error && <div className="w-full"><ErrorNote>{state.error}</ErrorNote></div>}
    </form>
  );
}

export function ClassifyForm({ sourceId, sourceType, access }: { sourceId: number; sourceType: string; access: string }) {
  return (
    <Form action={classifySource.bind(null, sourceId)} submit="Save classification">
      <label className="flex flex-col gap-1">Type<select name="source_type" defaultValue={sourceType} className={input}>{TYPES.map((t) => <option key={t} value={t}>{humanize(t)}</option>)}</select></label>
      <label className="flex flex-col gap-1">Access<select name="access_status" defaultValue={access} className={input}>{ACCESS.map((a) => <option key={a} value={a}>{humanize(a)}</option>)}</select></label>
      <label className="flex flex-col gap-1">Why<input name="note" required minLength={3} className={`${input} w-56`} /></label>
    </Form>
  );
}

export function QualityForm({ sessionId, sourceId }: { sessionId: number; sourceId: number }) {
  return (
    <Form action={assessQuality.bind(null, sessionId, sourceId)} submit="Save assessment">
      {RUBRIC.map(([k, max]) => (
        <label key={k} className="flex flex-col gap-1">{humanize(k)} (0–{max})
          <input name={k} type="number" min={0} max={max} required defaultValue={0} className={`${input} w-20`} /></label>
      ))}
      <label className="flex flex-col gap-1">Rationale<input name="rationale" required minLength={10} className={`${input} w-64`} /></label>
    </Form>
  );
}

export function DependencyForm({ sessionId, sources }: { sessionId: number; sources: { id: number; title: string }[] }) {
  if (sources.length < 2) return <p className="text-xs text-zinc-500">Shared origins need at least two sources.</p>;
  const opts = sources.map((s) => <option key={s.id} value={s.id}>{s.title.slice(0, 60)}</option>);
  return (
    <Form action={addDependency.bind(null, sessionId)} submit="Record shared origin">
      <label className="flex flex-col gap-1">Source<select name="source_id" className={`${input} max-w-xs`}>{opts}</select></label>
      <label className="flex flex-col gap-1">Relationship<select name="dependency_type" className={input}>{DEPENDENCY.map((d) => <option key={d} value={d}>{humanize(d)}</option>)}</select></label>
      <label className="flex flex-col gap-1">Of<select name="depends_on_source_id" className={`${input} max-w-xs`} defaultValue={sources[1].id}>{opts}</select></label>
      <label className="flex flex-col gap-1">Note<input name="notes" className={`${input} w-48`} /></label>
    </Form>
  );
}

export function RemoveDependency({ id }: { id: number }) {
  return <ActionButton label="Remove" variant="danger" action={async () => {
    const reason = window.prompt("Why remove this shared-origin record?");
    return reason ? removeDependency(id, reason) : null;
  }} />;
}
