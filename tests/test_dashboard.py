from fastapi.testclient import TestClient

from backend.analysis.api import app

client = TestClient(app)


def test_dashboard_page_is_served():
    response = client.get("/dashboard")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Spending Insights" in response.text
    assert "/analyze" in response.text