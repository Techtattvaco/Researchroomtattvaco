"use client";

import { useActionState } from "react";
import { assignSession, createProject, type ActionState } from "@/app/actions";
import { buttonClass, ErrorNote, humanize } from "@/components/ui";

const input = "rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-900";
const TYPES = ["undecided", "feature_film", "limited_series", "multi_season_series", "documentary", "docuseries", "anthology", "short_film"];

export function NewProjectForm() {
  const [state, action, pending] = useActionState<ActionState, FormData>(createProject, null);
  return (
    <form action={action} className="flex flex-wrap items-end gap-2 text-sm">
      <label className="flex flex-col gap-1"><span className="font-medium">Title</span>
        <input name="title" required minLength={2} maxLength={300} className={`${input} w-64`} /></label>
      <label className="flex flex-col gap-1"><span className="font-medium">Format</span>
        <select name="project_type" defaultValue="undecided" className={input}>
          {TYPES.map((t) => <option key={t} value={t}>{humanize(t)}</option>)}
        </select></label>
      <label className="flex flex-col gap-1"><span className="font-medium">Description</span>
        <input name="description" maxLength={5000} className={`${input} w-72`} /></label>
      <button className={buttonClass.primary} disabled={pending}>{pending ? "Creating…" : "Create project"}</button>
      {state?.error && <div className="w-full"><ErrorNote>{state.error}</ErrorNote></div>}
    </form>
  );
}

export function AssignForm({ projectId, sessions }: { projectId: number; sessions: { id: number; title: string }[] }) {
  const [state, action, pending] = useActionState<ActionState, FormData>(assignSession.bind(null, projectId), null);
  if (sessions.length === 0) return null;
  return (
    <form action={action} className="flex flex-wrap items-end gap-2 text-sm">
      <label className="flex flex-col gap-1"><span className="font-medium">Add research to this project</span>
        <select name="research_session_id" className={`${input} max-w-xs`}>
          {sessions.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
        </select></label>
      <button className={buttonClass.secondary} disabled={pending}>{pending ? "Adding…" : "Add"}</button>
      {state?.error && <div className="w-full"><ErrorNote>{state.error}</ErrorNote></div>}
    </form>
  );
}
