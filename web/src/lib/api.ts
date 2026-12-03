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
