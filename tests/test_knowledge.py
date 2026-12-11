from langchain_core.embeddings import DeterministicFakeEmbedding

from backend.chatbot.knowledge import DOCS_DIR, build_store


def test_rebuild_does_not_duplicate(tmp_path):
    # Fake embeddings, so the test runs without Ollama.
    embeddings = DeterministicFakeEmbedding(size=8)
    first = build_store(embeddings, tmp_path).get()
    second = build_store(embeddings, tmp_path).get()

    assert len(first["ids"]) == len(second["ids"]) > 0
    sources = {meta["source"] for meta in second["metadatas"]}
    assert sources == {file.name for file in DOCS_DIR.glob("*.md")}
