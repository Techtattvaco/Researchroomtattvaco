"""Research Room HTTP API (AI-native Phase 0).

FastAPI over the existing services: every endpoint runs as the signed-in person, so
the same role checks apply as in the Streamlit app. Run locally with:

    uvicorn api.main:app --reload --port 8000
"""
