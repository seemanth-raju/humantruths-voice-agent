"""Local route and profile tests; no speech provider calls."""
from fastapi.testclient import TestClient

from app.server import app


def test_browser_entrypoints():
    with TestClient(app) as client:
        assert client.get("/client/").status_code == 200
        assert client.get("/test/").status_code == 200
        response = client.get("/english", follow_redirects=False)
        assert response.headers["location"] == "/test/?profile=en&mode=mic"
        assert client.get("/api/test/config").json()["default_profile"] in {"ln", "fr", "en"}


def test_demo_clip_routes_and_profile_validation():
    with TestClient(app) as client:
        assert client.get("/api/test/clips/en").status_code == 200
        assert client.get("/api/test/clips/unknown").status_code == 400
        assert client.get("/api/test/clips/en/.env").status_code == 404
        assert client.post("/start", json={"body": {"profile": "unknown"}}).status_code == 400
        assert client.post("/start", json={"body": {"profile": "en"}}).json()["sessionId"]
