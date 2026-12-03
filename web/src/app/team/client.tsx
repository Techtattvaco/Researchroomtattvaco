"use client";

import { useActionState, useTransition, useState } from "react";
import { addUser, changeRole, type ActionState } from "@/app/actions";
import { buttonClass, ErrorNote, humanize } from "@/components/ui";

const ROLES = ["viewer", "researcher", "editor", "admin", "owner"];
const input = "rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-900";

export function AddPersonForm() {
  const [state, action, pending] = useActionState<ActionState, FormData>(addUser, null);
  return (
    <form action={action} className="flex flex-wrap items-end gap-2 text-sm">
      <label className="flex flex-col gap-1"><span className="font-medium">Email</span>
        <input name="email" type="email" required className={`${input} w-64`} /></label>
      <label className="flex flex-col gap-1"><span className="font-medium">Name</span>
        <input name="display_name" className={`${input} w-48`} /></label>
      <label className="flex flex-col gap-1"><span className="font-medium">Role</span>
        <select name="role" defaultValue="viewer" className={input}>{ROLES.map((r) => <option key={r} value={r}>{humanize(r)}</option>)}</select></label>
      <button className={buttonClass.primary} disabled={pending}>{pending ? "Adding…" : "Add person"}</button>
      {state?.error && <div className="w-full"><ErrorNote>{state.error}</ErrorNote></div>}
    </form>
  );
}

export function RoleSelect({ userId, role }: { userId: number; role: string }) {
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);
  return (
    <span className="inline-flex flex-col">
      <select
        aria-label="Role"
        defaultValue={role}
        disabled={pending}
        className={input}
        onChange={(e) => {
          const next = e.target.value;
          start(async () => {
            setError(null);
            const res = await changeRole(userId, next);
            if (res?.error) { setError(res.error); e.target.value = role; }
          });
        }}
      >
        {ROLES.map((r) => <option key={r} value={r}>{humanize(r)}</option>)}
      </select>
      {error && <span role="alert" className="max-w-xs text-xs text-red-700 dark:text-red-300">{error}</span>}
    </span>
  );
}
