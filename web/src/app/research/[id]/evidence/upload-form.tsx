"use client";

import { useRef, useState } from "react";
import { refreshPage } from "@/app/actions";
import { buttonClass, ErrorNote } from "@/components/ui";
import { createClient } from "@/lib/supabase/client";

/**
 * Uploads a PDF or Word file to one of the session's sources.
 *
 * The file goes straight from the browser to the Research Room API with the person's Supabase
 * token: hosting platforms cap request bodies through the web server (Vercel: 4.5 MB), far below
 * the app's upload limit. The API checks the token, the role, the file type and the size.
 */
export function UploadForm({ sessionId, sources }: { sessionId: number; sources: { id: number; title: string }[] }) {
  const form = useRef<HTMLFormElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const api = process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "");

  if (!api) {
    return <ErrorNote>Uploads need NEXT_PUBLIC_API_URL (the Research Room API address) in the web app&apos;s settings.</ErrorNote>;
  }
  if (sources.length === 0) {
    return <p className="text-sm text-zinc-600 dark:text-zinc-400">Register a source first (Run research, then approve a proposal); documents attach to a source.</p>;
  }

  async function upload(data: FormData) {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const file = data.get("file");
      if (!(file instanceof File) || file.size === 0) throw new Error("Choose a PDF or Word file.");
      const { data: auth } = await createClient().auth.getSession();
      const token = auth.session?.access_token;
      if (!token) throw new Error("Your sign-in has expired. Reload the page.");
      const res = await fetch(`${api}/api/v1/research/sessions/${sessionId}/documents`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: data,
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) throw new Error(body?.message ?? `Upload failed (HTTP ${res.status}).`);
      setDone(
        body.duplicate
          ? "This file was already uploaded for that source."
          : body.status === "completed"
            ? `Uploaded: ${body.chunk_count} passages extracted.`
            : `Uploaded, but text extraction failed: ${body.error ?? "unknown reason"}`,
      );
      form.current?.reset();
      await refreshPage();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form ref={form} action={upload} className="flex flex-wrap items-end gap-3 text-sm">
      <label className="flex flex-col gap-1">
        <span className="font-medium">Source</span>
        <select name="source_id" required className="max-w-xs rounded-md border border-zinc-300 bg-white px-2 py-1.5 dark:border-zinc-700 dark:bg-zinc-900">
          {sources.map((s) => (
            <option key={s.id} value={s.id}>
              {s.title.length > 70 ? `${s.title.slice(0, 70)}…` : s.title}
            </option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1">
        <span className="font-medium">File (PDF or Word)</span>
        <input name="file" type="file" required accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" />
      </label>
      <button type="submit" disabled={busy} className={buttonClass.primary}>
        {busy ? "Uploading and extracting…" : "Upload"}
      </button>
      {error && <div className="w-full"><ErrorNote>{error}</ErrorNote></div>}
      {done && <p role="status" className="w-full text-emerald-700 dark:text-emerald-400">{done}</p>}
    </form>
  );
}
