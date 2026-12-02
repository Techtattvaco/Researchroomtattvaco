import { apiStream } from "@/lib/api";

/**
 * Same-origin relay for a Copilot answer. The browser posts its question here; this route
 * attaches the signed-in person's token server-side and passes the API's event stream through
 * unchanged. Every sentence in that stream has already passed the API's grounding check.
 */
export async function POST(request: Request, ctx: RouteContext<"/api/copilot/[id]">) {
  const { id } = await ctx.params;
  if (!/^\d+$/.test(id)) return Response.json({ message: "Invalid session id." }, { status: 400 });

  const body = await request.json().catch(() => null);
  const message = typeof body?.message === "string" ? body.message : "";
  const upstream = await apiStream(`/research/sessions/${id}/copilot/messages`, request.signal, { message });
  if (!(upstream instanceof Response)) {
    return Response.json({ message: upstream.message }, { status: upstream.status });
  }
  if (!upstream.ok || !upstream.body) {
    const json = await upstream.json().catch(() => ({}));
    const text = json?.message ?? (Array.isArray(json?.detail) ? "That question can't be sent." : "The Copilot couldn't answer.");
    return Response.json({ message: text }, { status: upstream.status });
  }
  return new Response(upstream.body, {
    headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no" },
  });
}
