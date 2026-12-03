"use client";

import { useState, useTransition } from "react";
import type { ActionState } from "@/app/actions";
import { buttonClass } from "./ui";

/** Runs a server action (already bound to its arguments) and shows its error or message. */
export function ActionButton({
  action,
  label,
  pendingLabel,
  variant = "secondary",
  confirmText,
}: {
  action: () => Promise<(ActionState & { message?: string }) | null>;
  label: string;
  pendingLabel?: string;
  variant?: keyof typeof buttonClass;
  confirmText?: string;
}) {
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  return (
    <span className="inline-flex flex-col items-start gap-1">
      <button
        type="button"
        className={buttonClass[variant]}
        disabled={pending}
        onClick={() => {
          if (confirmText && !window.confirm(confirmText)) return;
          start(async () => {
            setError(null);
            setMessage(null);
            const res = await action();
            if (res?.error) setError(res.error);
            if (res?.message) setMessage(res.message);
          });
        }}
      >
        {pending ? (pendingLabel ?? "Working…") : label}
      </button>
      {error && <span role="alert" className="max-w-xs text-xs text-red-700 dark:text-red-300">{error}</span>}
      {message && <span role="status" className="max-w-xs text-xs text-emerald-700 dark:text-emerald-400">{message}</span>}
    </span>
  );
}
