import Link from "next/link";
import { AppHeader } from "@/components/app-header";
import { NewSessionForm } from "./new-session-form";

export default function NewSessionPage() {
  return (
    <div className="mx-auto max-w-2xl px-4 py-8">
      <AppHeader />
      <Link href="/" className="text-sm text-zinc-600 hover:underline dark:text-zinc-400">
        ← All research
      </Link>
      <h1 className="mt-3 text-2xl font-semibold">New research session</h1>
      <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">
        Start with a clear question. You can generate a research plan and run the Scout next.
      </p>
      <NewSessionForm />
    </div>
  );
}
