import { apiStream } from "@/lib/api";

/**
 * Same-origin relay for an agent run's live progress. The browser's EventSource can't send
 * an Authorization header, so this route attaches the signed-in person's token server-side
 * and passes the API's event stream through unchanged.
 */
export async function GET(request: Request, ctx: RouteContext<"/api/runs/[id]/events">) {
  const { id } = await ctx.params;
  if (!/^\d+$/.test(id)) return Response.json({ message: "Invalid run id." }, { status: 400 });

  const upstream = await apiStream(`/agent-runs/${id}/events`, request.signal);
  if (!(upstream instanceof Response)) {
    return Response.json({ message: upstream.message }, { status: upstream.status });
  }
  if (!upstream.ok || !upstream.body) {
    const body = await upstream.json().catch(() => ({}));
    return Response.json({ message: body?.message ?? "Could not follow this run." }, { status: upstream.status });
  }
  return new Response(upstream.body, {
    headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no" },
  });
}
