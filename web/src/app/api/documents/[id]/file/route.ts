import { apiDownload } from "@/lib/api";

/** Same-origin download of an uploaded document: the server attaches the sign-in token. */
export async function GET(_request: Request, ctx: RouteContext<"/api/documents/[id]/file">) {
  const { id } = await ctx.params;
  if (!/^\d+$/.test(id)) return Response.json({ message: "Invalid document id." }, { status: 400 });
  const upstream = await apiDownload(`/documents/${id}/file`);
  if (!(upstream instanceof Response)) return Response.json({ message: upstream.message }, { status: upstream.status });
  if (!upstream.ok || !upstream.body) {
    const body = await upstream.json().catch(() => ({}));
    return Response.json({ message: body?.message ?? "Could not download this file." }, { status: upstream.status });
  }
  const headers = new Headers({ "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff" });
  for (const name of ["content-type", "content-disposition", "content-length"]) {
    const value = upstream.headers.get(name);
    if (value) headers.set(name, value);
  }
  return new Response(upstream.body, { headers });
}
