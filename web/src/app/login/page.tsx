import { Suspense } from "react";
import { SignInButton } from "./sign-in-button";

const ERRORS: Record<string, string> = {
  signin_failed: "Sign-in didn't complete. Please try again.",
};

type Params = Promise<{ next?: string; error?: string }>;

export default function LoginPage({ searchParams }: { searchParams: Params }) {
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm rounded-xl border border-zinc-200 bg-white p-8 shadow-sm dark:border-zinc-800 dark:bg-zinc-900">
        <h1 className="text-2xl font-semibold">Research Room</h1>
        <p className="mt-2 text-sm text-zinc-600 dark:text-zinc-400">
          Sign in with the Google account your admin added to the workspace.
        </p>
        <Suspense fallback={<SignInButton />}>
          <SignInArea searchParams={searchParams} />
        </Suspense>
      </div>
    </main>
  );
}

async function SignInArea({ searchParams }: { searchParams: Params }) {
  const { next, error } = await searchParams;
  return (
    <>
      {error && (
        <p role="alert" className="mt-4 rounded-md bg-red-50 p-3 text-sm text-red-800 dark:bg-red-950 dark:text-red-200">
          {ERRORS[error] ?? "Sign-in failed."}
        </p>
      )}
      <SignInButton next={next} />
    </>
  );
}
