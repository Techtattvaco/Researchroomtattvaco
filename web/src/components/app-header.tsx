import Link from "next/link";
import { Suspense } from "react";
import { getMe, type Me } from "@/lib/api";

export function AppHeader() {
  return (
    <Suspense fallback={<Header />}>
      <HeaderWithPerson />
    </Suspense>
  );
}

async function HeaderWithPerson() {
  const me = await getMe();
  return <Header me={me.ok ? me.data : undefined} />;
}

function Header({ me }: { me?: Me }) {
  return (
    <header className="mb-6 flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200 pb-4 dark:border-zinc-800">
      <Link href="/" className="text-xl font-semibold">
        Research Room
      </Link>
      <div className="flex items-center gap-3 text-sm">
        {me && (
          <span className="text-zinc-600 dark:text-zinc-400">
            {me.display_name} · {me.role}
          </span>
        )}
        <form action="/auth/signout" method="post">
          <button className="rounded-md border border-zinc-300 px-3 py-1.5 hover:bg-zinc-100 dark:border-zinc-700 dark:hover:bg-zinc-800">
            Sign out
          </button>
        </form>
      </div>
    </header>
  );
}
