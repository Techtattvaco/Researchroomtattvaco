"""Test-only backend for the web app's browser tests (Playwright). Never deploy this.

One process plays two parts, so the real web app and the real API code run unchanged:

- **A stand-in Supabase Auth**: publishes a throwaway ES256 public key at
  ``/auth/v1/.well-known/jwks.json`` and mints sessions at ``/__e2e/session``. The web app
  (``@supabase/ssr``) and the API both verify tokens against that key, exactly as they verify
  real Supabase tokens. Nothing in the app's sign-in code is bypassed.
- **The Research Room API** (``api.main.create_app``) on a fresh SQLite database, with a
  scripted fake model and a fake catalogue, so runs are fast, free and repeatable.

Run: ``python -m tests.e2e.server`` (port 8765). Playwright starts it automatically.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

PORT = int(os.environ.get("E2E_API_PORT", "8765"))
BASE = f"http://localhost:{PORT}"
_tmp = Path(tempfile.mkdtemp(prefix="rr-e2e-"))

# Configure before importing anything that reads settings. Explicit values beat .env, so the
# real database, Groq key and Supabase project in .env are never used.
os.environ.update({
    "APP_ENV": "development",
    "AUTH_MODE": "oidc",
    "SUPABASE_URL": BASE,
    "SUPABASE_JWT_SECRET": "",
    "SUPABASE_AUTH_PROVIDERS": "google",
    "DATABASE_URL": f"sqlite:///{_tmp / 'e2e.db'}",
    "STORAGE_DIR": str(_tmp / "storage"),
    "AI_PROVIDER": "groq",
    "GROQ_API_KEY": "e2e-not-a-real-key",
    "GROQ_MODEL": "fake-model",
    "AI_DAILY_TOKEN_LIMIT": "",
    "API_CORS_ORIGINS": os.environ.get("E2E_WEB_ORIGIN", "http://localhost:3100"),  # browser uploads
    "BOOTSTRAP_ADMIN_EMAIL": "",
    "LOG_FORMAT": "text",
    "FULLTEXT_FETCH": "true",  # served by a stand-in fetcher below: never the real internet
})

import jwt  # noqa: E402
import uvicorn  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from fastapi import Query  # noqa: E402

from config import get_settings  # noqa: E402
import re  # noqa: E402

from integrations.llm import LLMResult, LLMUsage, StreamEnd, ToolCall, ToolTurn  # noqa: E402

PEOPLE = {  # email → role; anyone else signs in but is refused by the API
    "owner@e2e.test": "owner",
    "researcher@e2e.test": "researcher",
    "viewer@e2e.test": "viewer",
}
TURN_DELAY = 0.4  # seconds per model turn, so live progress is visible

PLAN = {
    "main_question": "How did monsoon timing shape Malabar pepper trade?",
    "objectives": ["Identify sailing windows"],
    "supporting_questions": ["Which months did ships depart?"],
    "search_themes": ["monsoon pepper trade"],
    "source_priorities": [{"source_category": "port customs records", "rationale": "Timing data"}],
    "known_uncertainties": ["Colonial records may be biased"],
    "sensitivity_notes": [],
    "suggested_workflow": ["Search secondary literature"],
}


COPILOT_SESSION_TITLE = "Seeded: Malabar pepper evidence"
UNCITED_SENTENCE = "The crews sang loudly on deck."  # the Copilot must never show this


class ScriptedModel:
    """Plans with PLAN; as an agent: search, propose two results, finish. Stateless per run.
    As the Copilot: cites the first record it was given, adds one uncited sentence (which the
    grounding check must remove) and a "not found" sentence."""

    provider = "fake"

    def generate_structured(self, *, schema, **kwargs):
        time.sleep(TURN_DELAY)
        if schema.__name__ == "BriefSupportCheck":  # Deep research: the overreaching sentence isn't supported
            checks = [{"sentence": int(n), "assessment": "insufficient" if "every merchant" in text else "supports",
                       "rationale": "The quote only gives the sailing month." if "every merchant" in text else "Stated in the quote."}
                      for n, text in re.findall(r"Sentence (\d+): ([^\n]*)", kwargs["input_text"])]
            return LLMResult(schema.model_validate({"checks": checks}), "fake-model", "e2e", LLMUsage(500, 80, 580), 5)
        if schema.__name__ == "QuoteExtraction":  # Deep research: copy the sailing-month sentence where it appears
            quote = "Ships probably left the port in late August"
            ids = [int(i) for i, text in re.findall(r"\[passage_id (\d+)\][^\n]*\n([^\[]*)", kwargs["input_text"])
                   if quote in text]
            data = {"quotes": [{"passage_id": i, "quote": quote, "reason": "Gives the sailing month."} for i in ids]}
            return LLMResult(schema.model_validate(data), "fake-model", "e2e", LLMUsage(900, 100, 1000), 5)
        if schema.__name__ == "ClaimExtractionOutput":  # "Suggest claims": one real, one with an invented basis
            data = {"claims": [
                {"claim_text": "Ships probably left in late August.", "claim_type": "factual", "is_opinion": False,
                 "relationship": "supports", "excerpt_basis": "probably left in late August", "uncertainty_note": "probably"},
                {"claim_text": "Ships left on 28 August.", "claim_type": "factual", "is_opinion": False,
                 "relationship": "supports", "excerpt_basis": "left on 28 August", "uncertainty_note": ""}]}
            return LLMResult(schema.model_validate(data), "fake-model", "e2e", LLMUsage(300, 100, 400), 5)
        return LLMResult(schema.model_validate(PLAN), "fake-model", "e2e", LLMUsage(900, 100, 1000), 5)

    def generate_with_tools(self, *, input_items, tools, **kwargs) -> ToolTurn:
        time.sleep(TURN_DELAY)
        names = {t.name for t in tools}
        outputs = [json.loads(i["output"]) for i in input_items if i.get("type") == "function_call_output"]
        if names == {"finish"}:
            calls = [self._finish(input_items)]
        elif "search_passages" in names:
            calls = self._reader(outputs)
        elif "list_verified_claims" in names:
            calls = self._writer(outputs)
        elif "propose_concept" in names:
            calls = self._ideation(outputs)
        elif "list_evidence" in names:
            calls = self._analyst(outputs)
        elif "search_recent" in names:
            calls = self._discovery(input_items, outputs)
        else:
            calls = self._scout(len(outputs))
        items = tuple({"type": "function_call", "call_id": c.call_id, "name": c.name, "arguments": c.arguments}
                      for c in calls)
        return ToolTurn(tuple(calls), None, items, "fake-model", "e2e", LLMUsage(900, 100, 1000), 5)

    @staticmethod
    def _finish(input_items) -> ToolCall:
        return ToolCall("f0", "finish", json.dumps({"summary": "Done.", "queries_tried": [], "gaps": []}))

    @staticmethod
    def _discovery(input_items, outputs) -> list[ToolCall]:
        """Search, then propose one new source and one subject idea. Like a real model, when the work is
        already registered to a session, it proposes it for the next listed session instead."""
        sessions = [int(x) for x in re.findall(r"session_id (\d+)", input_items[0]["content"])]
        if not outputs:
            return [ToolCall("d1", "search_recent", json.dumps({"query": "monsoon pepper trade"}))]
        if len(outputs) == 1:
            return [ToolCall("d2", "propose_source", json.dumps({"source_id": "W1", "session_id": sessions[0],
                                                                 "reason": "A recent study of the pepper trade."})),
                    ToolCall("d3", "propose_subject", json.dumps({
                        "title": "Reading the Monsoon Winds",
                        "logline": "How Malabar pilots timed their voyages to the monsoon, told through new research.",
                        "source_ids": ["W1", "W2"], "reason": "Vivid characters and a clear seasonal clock."}))]
        source_results = [outputs[1], *outputs[3:]]  # every propose_source result, in order
        if "already known" in json.dumps(source_results[-1]) and len(source_results) < len(sessions):
            return [ToolCall(f"d2r{len(source_results)}", "propose_source", json.dumps({
                "source_id": "W1", "session_id": sessions[len(source_results)],
                "reason": "A recent study of the pepper trade."}))]
        return [ToolCall("d4", "finish", json.dumps({"summary": "Proposed one new source and one subject idea.",
                                                     "queries_tried": ["monsoon pepper trade"], "gaps": []}))]

    @staticmethod
    def _writer(outputs) -> list[ToolCall]:
        if not outputs:
            return [ToolCall("w1", "list_verified_claims", "{}")]
        if len(outputs) == 1 and outputs[0].get("claims"):
            cid = outputs[0]["claims"][0]["id"]
            return [ToolCall("w2", "propose_section", json.dumps({
                "heading": "The sailing season", "reason": "Dates the departure.",
                "sentences": [{"text": "Ships probably left Calicut in late August.", "claim_ids": [cid]}]}))]
        return [ToolCall("w3", "finish", json.dumps({"summary": "One section.", "not_covered": []}))]

    @staticmethod
    def _ideation(outputs) -> list[ToolCall]:
        if not outputs:
            return [ToolCall("i1", "list_claims", "{}")]
        if len(outputs) == 1 and outputs[0].get("claims"):
            cid = outputs[0]["claims"][0]["id"]
            fit = {"suitability": "medium", "rationale": "Works."}
            return [ToolCall("i2", "propose_concept", json.dumps({
                "title": "The Late August Fleet", "logline": "Merchants race the monsoon.",
                "synopsis": "A season on the Malabar coast.", "primary_format": "documentary",
                "format_suitability": {f: fit for f in ("feature_film", "limited_series", "multi_season_series",
                                                        "documentary", "docuseries", "anthology", "short_film")},
                "story_elements": [
                    {"text": "Ships probably left Calicut in late August.", "label": "verified_fact", "claim_ids": [cid]},
                    {"text": "A young pilot reads the clouds.", "label": "fictional_invention", "claim_ids": []}],
                "scores": {"human_conflict": 10, "character_potential": 9, "emotional_resonance": 8,
                           "visual_potential": 12, "originality": 11, "cultural_historical_richness": 8,
                           "narrative_structure": 7, "contemporary_relevance": 3, "rationale": "Strong visuals."},
                "sensitivity_notes": []}))]
        return [ToolCall("i3", "finish", json.dumps({"summary": "One concept.", "research_needed": []}))]

    @staticmethod
    def _reader(outputs) -> list[ToolCall]:
        if not outputs:
            return [ToolCall("r1", "search_passages", json.dumps({"query": "August", "document_id": None}))]
        if len(outputs) == 1 and outputs[0].get("results"):
            passage = outputs[0]["results"][0]["passage_id"]
            return [ToolCall("r2", "propose_evidence", json.dumps({
                "passage_id": passage, "quote": "Ships probably left the port in late August",
                "reason": "Gives the month ships sailed."}))]
        return [ToolCall("r3", "finish", json.dumps({"summary": "Proposed one quote.", "documents_read": ["port.pdf"],
                                                     "gaps": []}))]

    @staticmethod
    def _analyst(outputs) -> list[ToolCall]:
        if not outputs:
            return [ToolCall("a1", "list_evidence", "{}")]
        if len(outputs) == 1 and outputs[0].get("evidence"):
            evidence_id = outputs[0]["evidence"][0]["id"]
            return [ToolCall("a2", "propose_claim", json.dumps({
                "claim_text": "Ships probably left the port in late August.", "claim_type": "factual",
                "reason": "Dates the departure.",
                "evidence": [{"evidence_id": evidence_id, "relationship": "supports", "basis": "late August"}]}))]
        return [ToolCall("a3", "finish", json.dumps({"summary": "Proposed one claim.", "open_questions": []}))]

    @staticmethod
    def _scout(results: int) -> list[ToolCall]:
        if results == 0:
            calls = [ToolCall("s1", "search_sources", json.dumps({"query": "monsoon pepper trade"}))]
        elif results == 1:
            calls = [ToolCall("p1", "propose_source", json.dumps({"source_id": "W1", "reason": "Core study of the trade."})),
                     ToolCall("p2", "propose_source", json.dumps({"source_id": "W2", "reason": "Context on monsoons."}))]
        else:
            calls = [ToolCall("f1", "finish", json.dumps({"summary": "Proposed two studies for review.",
                                                          "queries_tried": ["monsoon pepper trade"], "gaps": []}))]
        return calls

    def stream_text(self, *, input_items, **kwargs):
        prompt = input_items[0]["content"]
        quote = re.search(r"\[(Q\d+)\]", prompt)
        if quote:  # a Deep research brief
            answer = (f"## Sailing season\nShips left the port in late August [{quote.group(1)}].\n"
                      f"The monsoon decided every merchant's fortune [{quote.group(1)}].\n{UNCITED_SENTENCE}\n"
                      "## Gaps\nNot found in the sources read: how long the return voyage took.")
        else:  # the Copilot
            first = re.search(r"\[(E\d+)\]", prompt)
            cite = f" [{first.group(1)}]" if first else ""
            answer = (f"Pepper ships left Calicut with the late August monsoon{cite}.\n{UNCITED_SENTENCE}\n"
                      "Not found in this session's evidence: how long the return voyage took.")
        time.sleep(TURN_DELAY)
        for i in range(0, len(answer), 6):
            time.sleep(0.02)
            yield answer[i:i + 6]
        yield StreamEnd("fake-model", "e2e", LLMUsage(900, 100, 1000), 5)


def _catalogue():
    from integrations.sources.base import SearchResponse, SourceCandidate

    works = (
        SourceCandidate(provider="openalex", external_id="W1", title="Pepper and the Monsoon: Malabar Trade",
                        publication_year=1998, authors=("A. Historian",), cited_by_count=40,
                        is_open_access=True),
        SourceCandidate(provider="openalex", external_id="W2", title="Winds of Commerce in the Indian Ocean",
                        publication_year=2004, authors=("B. Scholar",), cited_by_count=25,
                        is_open_access=True),
    )

    class Catalogue:
        key, name, capabilities = "openalex", "Fake catalogue", frozenset({"search"})

        def search(self, query, limit=10, published_since=None):
            return SearchResponse(query=query, results=works[:limit], total_count=len(works))

    return Catalogue()


class ConceptEmbedder:
    """Deterministic stand-in for gte-small: related words share a direction, so paraphrases match."""

    model = "e2e-concepts"
    CONCEPTS = [{"ship", "ships", "vessel", "vessels", "left", "sail", "sailed", "departing", "departure"},
                {"price", "prices", "cost", "costs", "doubled", "expensive"},
                {"winds", "wind", "monsoon", "august", "season"}]

    def embed(self, texts):
        import hashlib
        import math

        out = []
        for text in texts:
            v = [0.0] * 384
            for word in re.findall(r"[a-z]+", text.lower()):
                hits = [i for i, group in enumerate(self.CONCEPTS) if word in group]
                for i in hits:
                    v[i] += 1.0
                if not hits:
                    v[10 + int(hashlib.md5(word.encode()).hexdigest(), 16) % 370] += 0.1
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / norm for x in v])
        return out


def _fake_fulltext() -> None:
    """Every work has an open-access PDF at a stand-in address; downloading it returns a small PDF."""
    from integrations import fulltext
    from tests.fixtures.documents import PORT_TEXT, make_pdf

    pdf = make_pdf([PORT_TEXT])
    fulltext.open_access_links = lambda **kw: fulltext.LinkReport(
        links=[fulltext.Link(f"https://oa.e2e.example/{kw.get('openalex_id')}.pdf", "pdf", "OpenAlex: E2E repository", "cc-by")],
        is_open_access=True)
    fulltext.safe_download = lambda url, max_bytes: fulltext.Downloaded(url, "application/pdf", pdf)


def _seed_copilot_session() -> None:
    """A session with recorded evidence and a claim (evidence can't be recorded in the new web
    app until Phase 3), recorded through the real services as the owner."""
    from core.access import Actor, acting_as
    from integrations.sources.base import SourceCandidate
    from schemas.evidence import ClaimInput, EvidenceInput, LinkInput
    from schemas.research import ResearchInput
    from services import evidence_service, research_service, source_service

    with acting_as(Actor(None, "owner@e2e.test", "Owner", "owner")):
        sid = research_service.create_session(ResearchInput(
            title=COPILOT_SESSION_TITLE, research_question="When did pepper ships sail from Calicut?"))
        src = source_service.register_candidate(sid, SourceCandidate(
            provider="openalex", external_id="W9", title="Calicut Port Ledgers, 1840-1860", publication_year=1990,
            authors=("C. Archivist",), cited_by_count=5), "calicut ledgers").source_id
        e1 = evidence_service.add_evidence(EvidenceInput(
            source_id=src, research_session_id=sid, excerpt="Pepper ships left Calicut with the late August winds.",
            locator_type="page", locator_value="12"))
        evidence_service.add_evidence(EvidenceInput(
            source_id=src, research_session_id=sid, excerpt="Lisbon pepper prices doubled after the 1850 harvest.",
            locator_type="page", locator_value="40"))
        claim = evidence_service.create_claim(ClaimInput(
            research_session_id=sid, claim_text="The monsoon timetable fixed the pepper shipping season."))
        evidence_service.link_evidence(LinkInput(claim_id=claim, evidence_id=e1, relationship="supports"))


def build_app():
    settings = get_settings()
    assert settings.database_url.startswith("sqlite:///") and "rr-e2e-" in settings.database_url, \
        "refusing to run browser tests against a real database"
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", settings.database_url)
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")

    from core.database import session_scope
    from core.models import User
    from services import llm_service, source_service

    with session_scope() as s:
        for email, role in PEOPLE.items():
            s.add(User(email=email, display_name=email.split("@")[0].title(), role=role))
    _seed_copilot_session()
    from services import embedding_service

    embedding_service.set_client(ConceptEmbedder())  # search by meaning, without a network call
    _fake_fulltext()
    embedding_service.index_pending()
    model, catalogue = ScriptedModel(), _catalogue()
    llm_service.build_default_client = lambda settings=None: model
    source_service.get_provider = lambda key="openalex": catalogue

    from api.main import create_app

    app = create_app()
    key = ec.generate_private_key(ec.SECP256R1())
    kid = "e2e-" + uuid.uuid4().hex[:8]
    public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()))
    jwks = {"keys": [{**public, "kid": kid, "alg": "ES256", "use": "sig"}]}

    @app.get("/auth/v1/.well-known/jwks.json", include_in_schema=False)
    def published_keys() -> dict:
        return jwks

    @app.get("/__e2e/sample.pdf", include_in_schema=False)
    def sample_pdf():
        from fastapi.responses import Response
        from tests.fixtures.documents import PORT_TEXT, make_pdf

        return Response(make_pdf(["Front matter.", PORT_TEXT]), media_type="application/pdf")

    @app.post("/__e2e/verified-session", include_in_schema=False)
    def verified_session(title: str = Query(...)) -> dict:
        """A research session with one claim verified as supported (claim verification is not in
        the web app yet). Created through the services, as the test owner."""
        from core.access import Actor, acting_as
        from core.database import session_scope as scope
        from core.models import User as U
        from schemas.evidence import ClaimInput, EvidenceInput, LinkInput, VerificationInput
        from schemas.research import ResearchInput
        from services import evidence_service, research_service, source_service

        with scope() as s:
            owner = s.query(U).filter_by(email="owner@e2e.test").one()
            actor = Actor(owner.id, owner.email, owner.display_name, owner.role)
        with acting_as(actor):
            sid = research_service.create_session(ResearchInput(title=title, research_question="When did ships leave Calicut?"))
            src = source_service.register_candidate(sid, _catalogue().search("x").results[0], "monsoon").source_id
            ev = evidence_service.add_evidence(EvidenceInput(source_id=src, research_session_id=sid, locator_type="page",
                                                             locator_value="12", excerpt="Ships probably left in late August."))
            cid = evidence_service.create_claim(ClaimInput(research_session_id=sid,
                                                           claim_text="Ships probably left Calicut in late August."))
            evidence_service.link_evidence(LinkInput(claim_id=cid, evidence_id=ev, relationship="supports"))
            evidence_service.set_verification(VerificationInput(claim_id=cid, status="supported", confidence="unassessed"))
        return {"session_id": sid, "claim_id": cid}

    @app.get("/__e2e/session", include_in_schema=False)
    def mint_session(email: str = Query(...)) -> dict:
        """A Supabase-shaped session and the cookie @supabase/ssr stores it in."""
        now = int(time.time())
        user = {"id": str(uuid.uuid5(uuid.NAMESPACE_DNS, email)), "aud": "authenticated", "role": "authenticated",
                "email": email, "app_metadata": {"provider": "google", "providers": ["google"]},
                "user_metadata": {"full_name": email.split("@")[0].title()}, "created_at": "2026-01-01T00:00:00Z"}
        claims = {"sub": user["id"], "aud": "authenticated", "iss": f"{BASE}/auth/v1", "iat": now, "exp": now + 3600,
                  "email": email, "role": "authenticated", "app_metadata": user["app_metadata"],
                  "user_metadata": user["user_metadata"], "session_id": str(uuid.uuid4())}
        token = jwt.encode(claims, key, algorithm="ES256", headers={"kid": kid})
        session = {"access_token": token, "refresh_token": "e2e-refresh", "token_type": "bearer", "expires_in": 3600,
                   "expires_at": now + 3600, "user": user}
        value = "base64-" + base64.urlsafe_b64encode(json.dumps(session).encode()).decode().rstrip("=")
        return {"cookie": {"name": "sb-localhost-auth-token", "value": value}, "access_token": token}

    return app


if __name__ == "__main__":
    print(f"E2E backend on {BASE} (database {_tmp})", file=sys.stderr)
    uvicorn.run(build_app(), host="127.0.0.1", port=PORT, log_level="warning")
