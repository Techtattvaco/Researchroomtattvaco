"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { apiPost, type RunView, type SessionDetail } from "@/lib/api";

/** Server Actions: each calls the API as the signed-in person. The API enforces roles. */

export type ActionState = { error?: string } | null;

const id = (value: number) => {
  if (!Number.isInteger(value) || value <= 0) throw new Error("Invalid id");
  return value;
};

export async function createSession(_prev: ActionState, form: FormData): Promise<ActionState> {
  const text = (name: string) => String(form.get(name) ?? "").trim();
  const categories = text("subject_categories")
    .split(",")
    .map((c) => c.trim())
    .filter(Boolean);
  const res = await apiPost<SessionDetail>("/research/sessions", {
    title: text("title"),
    research_question: text("research_question"),
    purpose: text("purpose") || null,
    geographic_scope: text("geographic_scope") || null,
    historical_period: text("historical_period") || null,
    subject_categories: categories,
    desired_depth: text("desired_depth") || "standard",
  });
  if (!res.ok) return { error: res.error.message };
  redirect(`/research/${res.data.id}`);
}

export async function generatePlan(sessionId: number): Promise<ActionState> {
  const res = await apiPost(`/research/sessions/${id(sessionId)}/plan`);
  if (!res.ok) return { error: res.error.message };
  refresh();
  return null;
}

export async function reviewPlan(planId: number, decision: "accepted" | "rejected"): Promise<ActionState> {
  if (decision !== "accepted" && decision !== "rejected") return { error: "Invalid decision." };
  const res = await apiPost(`/plans/${id(planId)}/review`, { decision });
  if (!res.ok) return { error: res.error.message };
  refresh();
  return null;
}

export async function startResearch(sessionId: number): Promise<{ runId?: number; error?: string }> {
  const res = await apiPost<{ run: RunView }>(`/research/sessions/${id(sessionId)}/agents/research`);
  if (!res.ok) return { error: res.error.message };
  return { runId: res.data.run.id };
}

export async function stopRun(runId: number): Promise<ActionState> {
  const res = await apiPost(`/agent-runs/${id(runId)}/stop`);
  return res.ok ? null : { error: res.error.message };
}

export async function decideProposal(proposalId: number, decision: "approve" | "reject"): Promise<ActionState> {
  if (decision !== "approve" && decision !== "reject") return { error: "Invalid decision." };
  const res = await apiPost(`/proposals/${id(proposalId)}/${decision}`);
  if (!res.ok) return { error: res.error.message };
  refresh();
  return null;
}

/** Called by the live run panel when a run ends, so proposals and sources re-render. */
export async function refreshPage(): Promise<void> {
  refresh();
}

export async function startReader(sessionId: number): Promise<{ runId?: number; error?: string }> {
  const res = await apiPost<{ run: RunView }>(`/research/sessions/${id(sessionId)}/agents/reader`);
  return res.ok ? { runId: res.data.run.id } : { error: res.error.message };
}

export async function startAnalyst(sessionId: number): Promise<{ runId?: number; error?: string }> {
  const res = await apiPost<{ run: RunView }>(`/research/sessions/${id(sessionId)}/agents/analyst`);
  return res.ok ? { runId: res.data.run.id } : { error: res.error.message };
}

export async function startDiscovery(): Promise<{ runId?: number; error?: string }> {
  const res = await apiPost<{ run: RunView }>("/discovery/run");
  return res.ok ? { runId: res.data.run.id } : { error: res.error.message };
}

export async function decideDiscovery(
  itemId: number,
  decision: "approve" | "reject",
  researchSessionId: number | null = null,
): Promise<ActionState> {
  if (decision !== "approve" && decision !== "reject") return { error: "Invalid decision." };
  const body = decision === "approve" && researchSessionId !== null ? { research_session_id: id(researchSessionId) } : {};
  const res = await apiPost(`/discovery/${id(itemId)}/${decision}`, body);
  if (!res.ok) return { error: res.error.message };
  refresh();
  return null;
}

// --- Phase 5 ---

type Start = Promise<{ runId?: number; error?: string }>;

export async function startWriter(sessionId: number): Start {
  const res = await apiPost<{ run: RunView }>(`/research/sessions/${id(sessionId)}/agents/writer`);
  return res.ok ? { runId: res.data.run.id } : { error: res.error.message };
}

export async function startIdeation(sessionId: number, formats: string[] = []): Start {
  const res = await apiPost<{ run: RunView }>(`/research/sessions/${id(sessionId)}/agents/ideation`, { formats });
  return res.ok ? { runId: res.data.run.id } : { error: res.error.message };
}

async function done(res: { ok: boolean; error?: { message: string } }): Promise<ActionState> {
  if (!res.ok) return { error: res.error?.message ?? "Request failed." };
  refresh();
  return null;
}

export async function saveDossier(sessionId: number, _prev: ActionState, form: FormData): Promise<ActionState> {
  const summary = String(form.get("change_summary") ?? "").trim();
  return done(await apiPost(`/research/sessions/${id(sessionId)}/dossier`, { change_summary: summary || null }));
}

export async function setIdeaStatus(ideaId: number, status: string): Promise<ActionState> {
  return done(await apiPost(`/ideas/${id(ideaId)}/status`, { status }));
}

export async function createProject(_prev: ActionState, form: FormData): Promise<ActionState> {
  const res = await apiPost<{ id: number }>("/projects", {
    title: String(form.get("title") ?? "").trim(),
    description: String(form.get("description") ?? "").trim() || null,
    project_type: String(form.get("project_type") ?? "undecided"),
  });
  if (!res.ok) return { error: res.error.message };
  redirect(`/projects/${res.data.id}`);
}

export async function setProjectStatus(projectId: number, status: string): Promise<ActionState> {
  return done(await apiPost(`/projects/${id(projectId)}/status`, { status }));
}

export async function assignSession(projectId: number | null, _prev: ActionState, form: FormData): Promise<ActionState> {
  const sessionId = Number(form.get("research_session_id"));
  return done(await apiPost("/projects/assign", { research_session_id: id(sessionId), project_id: projectId }));
}

export async function addUser(_prev: ActionState, form: FormData): Promise<ActionState> {
  return done(await apiPost("/users", {
    email: String(form.get("email") ?? "").trim(),
    display_name: String(form.get("display_name") ?? "").trim() || String(form.get("email") ?? "").trim(),
    role: String(form.get("role") ?? "viewer"),
  }));
}

export async function changeRole(userId: number, role: string): Promise<ActionState> {
  return done(await apiPost(`/users/${id(userId)}/role`, { role }));
}

export async function setUserActive(userId: number, active: boolean): Promise<ActionState> {
  return done(await apiPost(`/users/${id(userId)}/active`, { active }));
}

export async function testAiConnection(): Promise<ActionState & { message?: string }> {
  const res = await apiPost<{ model: string; latency_ms: number }>("/admin/ai-test");
  return res.ok ? { message: `Connected: ${res.data.model}, ${res.data.latency_ms} ms.` } : { error: res.error.message };
}

// --- Phase 5 step 5: Evidence Centre ---

const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

export async function addEvidence(sessionId: number, _prev: ActionState, form: FormData): Promise<ActionState> {
  return done(await apiPost(`/research/sessions/${id(sessionId)}/evidence`, {
    source_id: Number(form.get("source_id")), excerpt: text(form, "excerpt"),
    locator_type: text(form, "locator_type"), locator_value: text(form, "locator_value"), notes: text(form, "notes") || null,
  }));
}

export async function addClaim(sessionId: number, _prev: ActionState, form: FormData): Promise<ActionState> {
  return done(await apiPost(`/research/sessions/${id(sessionId)}/claims`, {
    claim_text: text(form, "claim_text"), claim_type: text(form, "claim_type") || "factual",
  }));
}

export async function linkEvidence(claimId: number, _prev: ActionState, form: FormData): Promise<ActionState> {
  return done(await apiPost(`/claims/${id(claimId)}/links`, {
    evidence_id: Number(form.get("evidence_id")), relationship: text(form, "relationship"),
    reviewer_notes: text(form, "reviewer_notes") || null,
  }));
}

export async function setVerification(claimId: number, _prev: ActionState, form: FormData): Promise<ActionState> {
  return done(await apiPost(`/claims/${id(claimId)}/verification`, {
    status: text(form, "status"), confidence: text(form, "confidence"), rationale: text(form, "rationale") || null,
  }));
}

export async function editClaimText(claimId: number, _prev: ActionState, form: FormData): Promise<ActionState> {
  return done(await apiPost(`/claims/${id(claimId)}/text`, { new_text: text(form, "new_text"), reason: text(form, "reason") }));
}

export async function unlinkEvidence(linkId: number, reason: string): Promise<ActionState> {
  return done(await apiPost(`/claim-links/${id(linkId)}/unlink`, { reason }));
}

export async function supportCheck(linkId: number): Promise<ActionState & { message?: string }> {
  const res = await apiPost<{ assessment: string; explanation?: string }>(`/claim-links/${id(linkId)}/support-check`);
  if (!res.ok) return { error: res.error.message };
  refresh();
  return { message: `AI second opinion: ${res.data.assessment.replaceAll("_", " ")}` };
}

export async function extractClaims(evidenceId: number): Promise<{ error?: string; suggestionId?: number; candidates?: import("@/lib/api").ExtractedClaim[] }> {
  const res = await apiPost<{ suggestion_id: number; candidates: import("@/lib/api").ExtractedClaim[] }>(`/evidence/${id(evidenceId)}/extract-claims`);
  return res.ok ? { suggestionId: res.data.suggestion_id, candidates: res.data.candidates } : { error: res.error.message };
}

// Claims are imported from the suggestions the server stored, by position: the page never sends claim text.
export async function importClaims(sessionId: number, evidenceId: number, suggestionId: number,
                                   indices: number[]): Promise<ActionState> {
  return done(await apiPost(`/research/sessions/${id(sessionId)}/evidence/${id(evidenceId)}/import-claims`, {
    suggestion_id: id(suggestionId),
    indices: indices.map((i) => { if (!Number.isInteger(i) || i < 0) throw new Error("Invalid choice"); return i; }),
  }));
}

export async function classifySource(sourceId: number, _prev: ActionState, form: FormData): Promise<ActionState> {
  return done(await apiPost(`/sources/${id(sourceId)}/classification`, {
    source_type: text(form, "source_type"), access_status: text(form, "access_status"), note: text(form, "note"),
  }));
}

export async function assessQuality(sessionId: number, sourceId: number, _prev: ActionState, form: FormData): Promise<ActionState> {
  const n = (k: string) => Number(form.get(k) ?? 0);
  return done(await apiPost(`/research/sessions/${id(sessionId)}/quality`, {
    source_id: sourceId, authority: n("authority"), methodology: n("methodology"), relevance: n("relevance"),
    corroboration: n("corroboration"), context: n("context"), rationale: text(form, "rationale"),
  }));
}

export async function addDependency(sessionId: number, _prev: ActionState, form: FormData): Promise<ActionState> {
  return done(await apiPost(`/research/sessions/${id(sessionId)}/dependencies`, {
    source_id: Number(form.get("source_id")), depends_on_source_id: Number(form.get("depends_on_source_id")),
    dependency_type: text(form, "dependency_type"), notes: text(form, "notes") || null,
  }));
}

export async function removeDependency(dependencyId: number, reason: string): Promise<ActionState> {
  return done(await apiPost(`/dependencies/${id(dependencyId)}/remove`, { reason }));
}

// --- Phase 6: search by meaning ---

export async function indexSearchNow(): Promise<ActionState & { message?: string }> {
  const res = await apiPost<{ queued: boolean; message?: string }>("/admin/search-index/run");
  if (!res.ok) return { error: res.error.message };
  return res.data.queued ? { message: "Indexing queued. Refresh in a minute to see the counts." } : { error: res.data.message };
}

// --- Automatic open-access full texts ---

export async function findFullText(sessionId: number, sourceId: number): Promise<ActionState> {
  const res = await apiPost(`/research/sessions/${id(sessionId)}/sources/${id(sourceId)}/fulltext`);
  if (!res.ok) return { error: res.error.message };
  refresh();
  return null;
}

// --- Deep research ---

export async function startDeepResearch(sessionId: number): Promise<{ runId?: number; error?: string }> {
  const res = await apiPost<{ run: RunView }>(`/research/sessions/${id(sessionId)}/agents/deep`);
  return res.ok ? { runId: res.data.run.id } : { error: res.error.message };
}
