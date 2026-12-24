from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import add_cors_middleware

ALLOWED_ORIGIN = "https://complaints-staging.vercel.app"


def make_cors_app():
    settings = Settings(
        _env_file=None,
        app_env="development",
        cors_allowed_origins=ALLOWED_ORIGIN,
    )
    app = FastAPI()
    add_cors_middleware(app, settings.get_cors_allowed_origins())

    @app.get("/api/cors-probe")
    def cors_probe():
        return {"ok": True}

    @app.post("/api/cors-probe")
    def cors_post_probe():
        return {"ok": True}

    return app


def test_allowed_cors_origin_succeeds():
    response = TestClient(make_cors_app()).get(
        "/api/cors-probe",
        headers={"Origin": ALLOWED_ORIGIN},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"


def test_unlisted_cors_origin_is_not_allowed():
    response = TestClient(make_cors_app()).get(
        "/api/cors-probe",
        headers={"Origin": "https://untrusted.example.com"},
    )

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers
    assert response.headers["access-control-allow-credentials"] == "true"


def test_api_request_headers_preflight_succeeds():
    response = TestClient(make_cors_app()).options(
        "/api/cors-probe",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": (
                "authorization, content-type, accept, "
                "ngrok-skip-browser-warning"
            ),
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed_headers
    assert "content-type" in allowed_headers
    assert "accept" in allowed_headers
    assert "ngrok-skip-browser-warning" in allowed_headers
