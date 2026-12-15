from pathlib import Path

from fastapi.testclient import TestClient

from backend.analysis.api import app

DATA = Path(__file__).resolve().parent.parent / "data" / "test_data"
client = TestClient(app)


def upload(name):
    with open(DATA / name, "rb") as handle:
        return client.post("/analyze", files={"file": (name, handle, "text/csv")})


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_good_file_returns_full_analysis():
    response = upload("01_nov_clean.csv")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] > 0
    assert body["insights"]
    assert body["highest_category"]["categories"] == ["Shopping"]


def test_messy_file_still_works_and_returns_warnings():
    response = upload("04_messy.csv")
    assert response.status_code == 200
    assert len(response.json()["warnings"]) == 8


def test_missing_column_gives_400_with_clear_message():
    response = upload("12_missing_column.csv")
    assert response.status_code == 400
    assert "Description" in response.json()["detail"]


def test_header_only_file_gives_friendly_message():
    response = upload("08_empty_only_header.csv")
    assert response.status_code == 200
    assert response.json()["insights"] == ["No valid expenses were found in this file."]


def test_binary_file_gives_400():
    response = client.post("/analyze", files={"file": ("bad.csv", bytes([255, 254, 0, 1, 2, 200]), "text/csv")})
    assert response.status_code == 400