"""Research Room HTTP API (AI-native Phase 0).

FastAPI over the existing services: every endpoint runs as the signed-in person, so
the role checks in the services apply. Run locally with:

    uvicorn api.main:create_app --factory --reload --port 8000
"""
