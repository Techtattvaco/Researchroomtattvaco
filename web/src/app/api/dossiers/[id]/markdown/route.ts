import { apiDownload } from "@/lib/api";

/** Same-origin download of a saved dossier version (Markdown). */
export async function GET(_request: Request, ctx: RouteContext<"/api/dossiers/[id]/markdown">) {
  const { id } = await ctx.params;
  if (!/^\d+$/.test(id)) return Response.json({ message: "Invalid dossier id." }, { status: 400 });
  const upstream = await apiDownload(`/dossiers/${id}/markdown`);
  if (!(upstream instanceof Response)) return Response.json({ message: upstream.message }, { status: upstream.status });
  if (!upstream.ok || !upstream.body) return Response.json({ message: "Could not download this dossier." }, { status: upstream.status });
  const headers = new Headers({ "Cache-Control": "private, no-store" });
  for (const name of ["content-type", "content-disposition"]) {
    const value = upstream.headers.get(name);
    if (value) headers.set(name, value);
  }
  return new Response(upstream.body, { headers });
}
