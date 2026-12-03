import Link from "next/link";
import { Suspense } from "react";
import { getMe, type Me } from "@/lib/api";
import { NavLinks, type NavItem } from "./nav-links";

/** The Streamlit app, for the few features not yet moved (claim verification). Optional. */
const CLASSIC_APP_URL = process.env.NEXT_PUBLIC_CLASSIC_APP_URL;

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

function navItems(me?: Me): NavItem[] {
  const can = (p: string) => Boolean(me?.permissions.includes(p));
  const items: NavItem[] = [{ href: "/", label: "Research" }];
  if (can("research.write")) items.push({ href: "/research/new", label: "New session" });
  if (me) items.push({ href: "/projects", label: "Projects" }, { href: "/library", label: "Library" }, { href: "/review", label: "Review" },
    { href: "/discovery", label: "Discovery" });
  if (can("users.manage")) items.push({ href: "/team", label: "Team" });
  if (can("system.view")) items.push({ href: "/admin", label: "Admin" });
  if (me) items.push({ href: "/account", label: "Account" });
  // Verifying claims is still done in the Streamlit app until it is moved too.
  if (CLASSIC_APP_URL) items.push({ href: CLASSIC_APP_URL, label: "Classic app", external: true });
  return items;
}

function Header({ me }: { me?: Me }) {
  return (
    <header className="mb-6 flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200 pb-4 dark:border-zinc-800">
      <div className="flex flex-wrap items-center gap-4">
        <Link href="/" className="text-xl font-semibold">
          Research Room
        </Link>
        {/* NavLinks reads the URL, which is only known at request time. */}
        <Suspense fallback={null}>
          <NavLinks items={navItems(me)} />
        </Suspense>
      </div>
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
