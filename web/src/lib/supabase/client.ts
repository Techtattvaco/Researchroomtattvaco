import { createBrowserClient } from "@supabase/ssr";

/** Supabase client for Client Components. Next.js inlines NEXT_PUBLIC_* values at build time,
 *  so they must be referenced literally here. */
export function createClient() {
  return createBrowserClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY!,
  );
}
