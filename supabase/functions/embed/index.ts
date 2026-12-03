// Research Room: text embeddings with Supabase's built-in gte-small model (AI-native Phase 6).
//
// POST { "inputs": ["text", ...] }  →  { "embeddings": [[...384 numbers], ...], "model": "gte-small" }
//
// Called only by the Research Room API. Deploy with --no-verify-jwt: the gateway's JWT check
// is replaced by a shared secret, sent in the `x-embed-secret` header and set on the function
// with `supabase secrets set EMBED_SECRET=...`. Requests without it are refused.
// gte-small is English-only and truncates each input at 512 tokens. Each request gets ~2 s of
// CPU, so the API sends small batches.

import "jsr:@supabase/functions-js/edge-runtime.d.ts";

const MAX_INPUTS = 16;
const MAX_CHARS = 4000;
const session = new Supabase.ai.Session("gte-small");

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function sameSecret(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

Deno.serve(async (req) => {
  const secret = Deno.env.get("EMBED_SECRET");
  if (!secret) return json({ error: "EMBED_SECRET is not set on the function." }, 503);
  if (req.method !== "POST") return json({ error: "Use POST." }, 405);
  if (!sameSecret(req.headers.get("x-embed-secret") ?? "", secret)) return json({ error: "Forbidden." }, 403);

  let inputs: unknown;
  try {
    inputs = (await req.json()).inputs;
  } catch {
    return json({ error: "Body must be JSON: {\"inputs\": [\"text\", ...]}." }, 400);
  }
  if (!Array.isArray(inputs) || inputs.length === 0 || inputs.length > MAX_INPUTS ||
      !inputs.every((t) => typeof t === "string")) {
    return json({ error: `inputs must be 1-${MAX_INPUTS} strings.` }, 400);
  }

  const embeddings: number[][] = [];
  for (const text of inputs as string[]) {
    const vector = await session.run(text.slice(0, MAX_CHARS), { mean_pool: true, normalize: true });
    embeddings.push(Array.from(vector as ArrayLike<number>));
  }
  return json({ embeddings, model: "gte-small" });
});
