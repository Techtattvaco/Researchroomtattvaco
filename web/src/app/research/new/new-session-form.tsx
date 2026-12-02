"use client";

import { useActionState } from "react";
import { createSession, type ActionState } from "@/app/actions";
import { buttonClass, ErrorNote } from "@/components/ui";

const input =
  "mt-1 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-900";

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="text-sm font-medium">{label}</span>
      {hint && <span className="ml-2 text-xs text-zinc-500">{hint}</span>}
      {children}
    </label>
  );
}

export function NewSessionForm() {
  const [state, action, pending] = useActionState<ActionState, FormData>(createSession, null);
  return (
    <form action={action} className="mt-6 space-y-4">
      <Field label="Title">
        <input name="title" required minLength={3} maxLength={300} className={input} />
      </Field>
      <Field label="Research question">
        <textarea name="research_question" required minLength={10} maxLength={5000} rows={3} className={input} />
      </Field>
      <Field label="Purpose" hint="optional">
        <textarea name="purpose" maxLength={5000} rows={2} className={input} />
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Geographic scope" hint="optional">
          <input name="geographic_scope" maxLength={300} className={input} />
        </Field>
        <Field label="Historical period" hint="optional">
          <input name="historical_period" maxLength={300} className={input} />
        </Field>
      </div>
      <Field label="Subject categories" hint="comma-separated, optional">
        <input name="subject_categories" className={input} />
      </Field>
      <Field label="Depth">
        <select name="desired_depth" defaultValue="standard" className={input}>
          <option value="quick_scan">Quick scan</option>
          <option value="standard">Standard</option>
          <option value="deep_investigation">Deep investigation</option>
        </select>
      </Field>
      {state?.error && <ErrorNote>{state.error}</ErrorNote>}
      <button type="submit" disabled={pending} className={buttonClass.primary}>
        {pending ? "Creating…" : "Create research session"}
      </button>
    </form>
  );
}
