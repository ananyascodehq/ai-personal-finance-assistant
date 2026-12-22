"""Gaps found in review: model fallback, config errors, doc chunks, upload size limit."""

import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda

from backend import api
from backend.chatbot import llm
from backend.chatbot.knowledge import load_chunks


def test_fallback_answers_when_main_model_fails(monkeypatch):
    def broken(_):
        raise RuntimeError("429 rate limit")

    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("LLM_FALLBACK", "ollama")
    monkeypatch.setitem(llm.BUILDERS, "groq", lambda: RunnableLambda(broken))
    monkeypatch.setitem(llm.BUILDERS, "ollama", lambda: RunnableLambda(lambda _: "from ollama"))

    assert llm.get_llm().invoke("hi") == "from ollama"


def test_bad_llm_settings_raise_a_clear_error(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(llm.LLMConfigError, match="GROQ_API_KEY"):
        llm.get_llm()

    monkeypatch.setenv("LLM_PROVIDER", "gpt")
    with pytest.raises(llm.LLMConfigError, match="LLM_PROVIDER"):
        llm.get_llm()


def test_finance_docs_load_as_89_chunks_from_12_files():
    chunks = load_chunks()
    assert len(chunks) == 89
    assert len({c.metadata["source"] for c in chunks}) == 12


def test_upload_over_5mb_is_rejected_and_old_data_kept(monkeypatch, tmp_path):
    csv = tmp_path / "expenses.csv"
    csv.write_text("Date,Category,Amount,Description\n01-Nov,Food,250,lunch\n")
    monkeypatch.setenv("EXPENSE_CSV_PATH", str(csv))
    big = b"Date,Category,Amount,Description\n" + b"x" * (api.MAX_UPLOAD_BYTES + 1)

    response = TestClient(api.app).post("/api/upload", files={"file": ("big.csv", big)})

    assert response.status_code == 413
    assert "250" in csv.read_text()
