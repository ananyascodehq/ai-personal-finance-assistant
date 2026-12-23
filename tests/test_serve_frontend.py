from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import serve_frontend


def make_app(build):
    app = FastAPI()

    @app.get("/api/ping")
    def ping():
        return "pong"

    serve_frontend(app, build)
    return TestClient(app)


def test_serves_the_build_beside_the_api(tmp_path):
    (tmp_path / "index.html").write_text("<title>UI</title>")
    client = make_app(tmp_path)
    assert "<title>UI</title>" in client.get("/").text
    assert client.get("/api/ping").json() == "pong"
    assert client.get("/missing.js").status_code == 404


def test_api_still_runs_without_a_build(tmp_path):
    client = make_app(tmp_path / "dist")
    assert client.get("/").status_code == 404
    assert client.get("/api/ping").json() == "pong"
