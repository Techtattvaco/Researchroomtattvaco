import "server-only";
import { connection } from "next/server";
import { cache } from "react";
import { createClient } from "@/lib/supabase/server";

/** Calls the Research Room API from the server with the signed-in person's Supabase token.
 *  The browser never sees the API address or talks to it directly. */

export type ApiError = { status: number; error: string; message: string };
export type ApiResult<T> = { ok: true; data: T } | { ok: false; error: ApiError };

// --- Shapes returned by the API (see api/main.py and the service view dataclasses) ---

export type Me = {
  user_id: number | null;
  email: string;
  display_name: string;
  role: string;
  permissions: string[];
  last_login_at: string | null;
  ai: { state: string; message: string };
};

export type SessionChoice = { id: number; title: string };

export type SessionDetail = {
  id: number;
  title: string;
  research_question: string;
  purpose: string | null;
  geographic_scope: string | null;
  historical_period: string | null;
  subject_categories: string[];
  desired_depth: string;
  status: string;
  project_title: string | null;
  created_at: string;
  updated_at: string;
};

export type PlanView = {
  id: number;
  version: number;
  plan: Record<string, unknown>;
  integrity_warnings: string[];
  is_ai_generated: boolean;
  model: string | null;
  review_status: "unreviewed" | "accepted" | "rejected";
  created_at: string;
};

export type SessionSource = {
  source_id: number;
  title: string;
  author: string | null;
  publication_date: string | null;
  source_url: string | null;
  doi: string | null;
  access_status: string;
  provider: string | null;
  discovery_query: string | null;
  added_at: string;
  fulltext_status: "queued" | "fetched" | "not_available" | "failed" | null;
  fulltext_note: string | null;
  fulltext_url: string | null;
};

export type Proposal = {
  id: number;
  run_id: number;
  status: "unreviewed" | "approved" | "rejected";
  title: string;
  rationale: string;
  payload: Record<string, unknown>;
  review_note: string | null;
  created_at: string;
};

export type StepView = {
  seq: number;
  kind: "model_call" | "tool_call" | "finish" | "error" | "note";
  tool_name: string | null;
  data: Record<string, unknown>;
  input_tokens: number | null;
  output_tokens: number | null;
  latency_ms: number | null;
  created_at: string;
};

export type RunView = {
  id: number;
  agent: string;
  goal: string;
  status: "queued" | "running" | "stop_requested" | "stopped" | "completed" | "failed";
  steps_used: number;
  tokens_used: number;
  max_steps: number;
  max_tokens: number;
  max_seconds: number;
  summary: string | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  steps: StepView[];
};

// --- Copilot (Phase 2) ---

export type CopilotRecord =
  | {
      key: string;
      kind: "evidence";
      id: number;
      source_id: number;
      source_title: string;
      excerpt: string;
      locator: string | null;
      retracted: boolean;
    }
  | {
      key: string;
      kind: "claim";
      id: number;
      text: string;
      status: string;
      confidence: string;
      evidence: { key: string; relationship: string }[];
    };

export type CopilotSentence = { text: string; citations: string[]; status: "cited" | "not_found" };

export type CopilotMessage = {
  id: number;
  role: "person" | "copilot";
  status: "completed" | "failed";
  content: string;
  sentences: CopilotSentence[];
  records: Record<string, CopilotRecord>;
  removed: number;
  retrieval: { terms: string[]; evidence: number; claims: number; whole_session: boolean } | null;
  error: string | null;
  created_at: string;
};

export type CopilotConversation = { corpus: { evidence: number; claims: number }; messages: CopilotMessage[] };

// --- Transport ---

function apiUrl(): string {
  const value = process.env.API_URL;
  if (!value) throw new Error("API_URL is not set (see web/.env.example).");
  return value.replace(/\/$/, "");
}

const NOT_SIGNED_IN: ApiError = { status: 401, error: "NotSignedIn", message: "Sign in to use Research Room." };
const UNREACHABLE: ApiError = {
  status: 503,
  error: "ApiUnavailable",
  message: "The Research Room API is not reachable right now.",
};

async function accessToken(): Promise<string | null> {
  await connection(); // per-request data: never prerender or cache
  const supabase = await createClient();
  // proxy.ts has already verified and refreshed this session for the request.
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? null;
}

async function request<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<ApiResult<T>> {
  const token = await accessToken();
  if (!token) return { ok: false, error: NOT_SIGNED_IN };
  let res: Response;
  try {
    res = await fetch(`${apiUrl()}/api/v1${path}`, {
      method,
      headers: { Authorization: `Bearer ${token}`, ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    return { ok: false, error: UNREACHABLE };
  }
  const json = await res.json().catch(() => null);
  if (!res.ok) {
    return {
      ok: false,
      error: {
        status: res.status,
        error: json?.error ?? "RequestFailed",
        message: json?.message ?? (Array.isArray(json?.detail) ? "Some fields are invalid." : `Request failed (HTTP ${res.status}).`),
      },
    };
  }
  return { ok: true, data: json as T };
}

export const apiGet = <T>(path: string) => request<T>("GET", path);
export const apiPost = <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {});

/** Opens a server-sent events stream (GET, or POST with a JSON body). Returns the upstream
 *  Response, or an ApiError. */
export async function apiStream(path: string, signal: AbortSignal, body?: unknown): Promise<Response | ApiError> {
  const token = await accessToken();
  if (!token) return NOT_SIGNED_IN;
  try {
    return await fetch(`${apiUrl()}/api/v1${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: "text/event-stream",
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
      signal,
    });
  } catch {
    return UNREACHABLE;
  }
}

/** The signed-in person, fetched once per request however many components ask. */
export const getMe = cache(() => apiGet<Me>("/me"));

// --- Phase 3: documents, evidence, claims, review inbox ---

export type DocumentItem = {
  id: number;
  source_id: number;
  source_title: string;
  filename: string;
  kind: "PDF" | "DOCX";
  status: "pending" | "processing" | "completed" | "failed";
  page_count: number | null;
  chunk_count: number;
  size_bytes: number | null;
  error: string | null;
  created_at: string;
};

export type EvidenceItem = {
  id: number;
  source_id: number;
  source_title: string;
  excerpt: string;
  locator_type: string | null;
  locator_value: string | null;
  notes: string | null;
  created_at: string;
  source_retracted: boolean;
  document_chunk_id: number | null;
};

export type ClaimLink = { id: number; relationship: string; reviewer_notes: string | null; evidence: EvidenceItem };

export type ClaimDetail = {
  id: number;
  claim_text: string;
  claim_type: string;
  verification_status: string;
  confidence_level: string;
  origin: "manual" | "ai_extracted";
  links: ClaimLink[];
};

export type InboxProposal = Proposal & { kind: string; research_session_id: number | null; session_title: string | null };

/** Fetches a binary file from the API (e.g. a document download). Returns the upstream Response. */
export async function apiDownload(path: string): Promise<Response | ApiError> {
  const token = await accessToken();
  if (!token) return NOT_SIGNED_IN;
  try {
    return await fetch(`${apiUrl()}/api/v1${path}`, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
  } catch {
    return UNREACHABLE;
  }
}

// --- Discovery Feed (Phase 4) ---

export type DiscoveryWork = {
  provider: string;
  external_id: string;
  title: string;
  authors: string[];
  publication_year: number | null;
  publication_date: string | null;
  venue: string | null;
  doi: string | null;
  landing_url: string | null;
  open_access_url: string | null;
  abstract_preview: string | null;
  is_retracted: boolean;
  query: string;
};

export type DiscoveryItem = {
  id: number;
  kind: "source" | "subject" | null;
  status: "candidate" | "under_review" | "approved" | "rejected" | "archived";
  title: string;
  summary: string | null;
  rationale: string | null;
  works: DiscoveryWork[];
  research_session_id: number | null;
  session_title: string | null;
  run_id: number | null;
  review_note: string | null;
  result_ref: string | null;
  created_at: string;
  reviewed_at: string | null;
};

export type DiscoveryFeed = {
  items: DiscoveryItem[];
  counts: Record<string, number>;
  last_run: { id: number; status: string; summary: string | null; error: string | null; created_at: string; finished_at: string | null } | null;
};

// --- Phase 5: dossier, Idea Lab, projects, team, admin, dashboard, library ---

export type DossierVersion = { id: number; version: number; title: string; status: string; change_summary: string | null; created_at: string };
export type DossierPreview = { markdown: string; versions: DossierVersion[] };

export type IdeaElement = { text: string; ai_label: string; effective_label: string; claims: { id: number; text: string; status: string }[]; problem: string | null };
export type Idea = {
  id: number; title: string; logline: string | null; synopsis: string | null; format: string; creative_status: string;
  score: number | null; band: string; scores: Record<string, number>; score_rationale: string | null;
  elements: IdeaElement[]; sensitivity_notes: string[]; integrity_warnings: string[]; editorial_note: string | null;
  prompt: string | null; created_at: string; label_problems: number;
};
export type IdeaLab = { ideas: Idea[]; supported_claims: number; formats: string[] };

export type ProjectRow = { id: number; title: string; status: string };
export type ProjectDetail = {
  id: number; title: string; description: string | null; project_type: string; status: string;
  sessions: { id: number; title: string; status: string }[]; idea_count: number; created_at: string;
};

export type UserRow = { id: number; email: string; display_name: string; role: string; is_active: boolean; last_login_at: string | null; created_at: string };
export type AuditRow = { id: number; created_at: string; actor: string; action: string; entity_type: string; entity_id: number | null; details: Record<string, unknown> };

export type AdminOverview = {
  health: { app_env: string; database_backend: string; database_url_display: string; database_reachable: boolean; schema_current: string | null; schema_head: string | null; ai_provider: string; ai_configured: boolean; ai_model: string | null; error: string | null; schema_ahead?: boolean };
  checks: [string, string, string][];
  usage: { calls: number; succeeded: number; input_tokens: number; output_tokens: number; cost_usd: number | null; unpriced_calls: number };
  today: { tokens: number; cost_usd: number };
  recent: { created_at: string; operation: string; model: string; prompt: string; status: string; error_type: string | null; input_tokens: number | null; output_tokens: number | null; latency_ms: number | null }[];
  providers: { name: string; organization: string | null; access_status: string; capabilities: string[]; website_url: string | null }[];
};

export type LibraryCounts = { dossiers: number; sources: number; claims: number; evidence: number; ideas: number; projects: number; discoveries: number };
export type Dashboard = {
  overview: { active_projects: number; active_research_sessions: number; claims_pending_review: number; dossiers: number; discoveries_awaiting_review: number };
  library: LibraryCounts;
  recent_dossiers: { id: number; title: string; version: number; status: string; session_title: string | null; updated_at: string | null }[];
};
export type Library = {
  counts: LibraryCounts;
  dossiers: Dashboard["recent_dossiers"];
  sources: { id: number; title: string; author: string | null; publication_date: string | null; source_type: string; access_status: string; source_url: string | null }[];
  claims: { id: number; claim_text: string; verification_status: string; confidence_level: string; session_title: string | null }[];
  ideas: { id: number; title: string; logline: string | null; format: string; creative_status: string; score: number | null }[];
  projects: [number, string, string][];
};

// --- Phase 5 step 5: Evidence Centre (claims, sources, audit) ---

export type ExtractedClaim = {
  claim_text: string; claim_type: string; is_opinion: boolean; relationship: string; excerpt_basis: string;
  uncertainty_note: string; basis_found: boolean;
};

export type SourceItemFull = {
  id: number; title: string; author: string | null; publication_date: string | null; source_type: string;
  access_status: string; source_url: string | null; doi: string | null; evidence_count: number;
  quality: { total: number; scores: Record<string, number>; rationale: string; created_at: string } | null;
};
export type DependencyRow = { id: number; source_id: number; source_title: string; depends_on_source_id: number; depends_on_title: string; dependency_type: string; notes: string | null };
export type SourceItems = { sources: SourceItemFull[]; dependencies: DependencyRow[] };

export type AuditIssue = { severity: string; code: string; claim_id: number; claim_text: string; message: string };
export type CitationAudit = {
  passed: boolean;
  report: { issues: AuditIssue[]; claims_total: number; claims_supported: number; claims_unverified: number; citations_total: number; links_ai_checked: number; links_total: number; notes: string[] };
  gaps: { uncertainties: string[]; supporting_questions: string[]; claims_without_evidence: { id: number; text: string }[] };
};

// --- Search by meaning, usage and quality (Phase 6) ---

export type LibraryHit = {
  kind: "source" | "claim" | "evidence" | "passage" | "dossier" | "idea" | "project";
  id: number;
  title: string;
  snippet: string;
  research_session_id: number | null;
  session_title: string | null;
  badges: [string, string][];
  locator: string | null;
  match: "words" | "meaning" | "both";
  similarity: number | null;
};

export type LibrarySearch = { query: string; meaning_enabled: boolean; hits: LibraryHit[] };

export type UsageRow = {
  key: string;
  calls: number;
  failures: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number | null;
};

export type UsageReport = { days: number; daily: UsageRow[]; by_operation: UsageRow[]; pricing_configured: boolean };

export type EvalRun = {
  id: number;
  suite: string;
  model: string;
  prompts: Record<string, number>;
  cases: number;
  passed: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number | null;
  git_commit: string | null;
  created_at: string;
  failures: { id: string; why?: string | null }[];
};

export type SearchIndexStatus = {
  enabled: boolean;
  model: string | null;
  indexed: Record<string, number>;
  totals: Record<string, number>;
};

// --- Deep research ---

export type BriefQuote = {
  key: string;
  proposal_id: number;
  excerpt: string;
  source_title: string | null;
  source_id: number | null;
  locator: string | null;
  status: "unreviewed" | "approved" | "rejected";
};

export type ResearchBrief = {
  id: number;
  research_session_id: number;
  run_id: number | null;
  title: string;
  sections: {
    heading: string;
    sentences: {
      text: string;
      citations: string[];
      status: "cited" | "not_found";
      support?: "supports" | "partially_supports" | "unchecked";
      support_note?: string | null;
    }[];
  }[];
  quotes: Record<string, BriefQuote>;
  removed: number;
  created_at: string;
  unsupported: { section: string; text: string; citations: string[]; assessment: "contradicts" | "insufficient"; reason: string }[];
  support_check: "done" | "partial" | "unavailable" | "not_run";
};
