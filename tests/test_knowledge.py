from langchain_core.embeddings import DeterministicFakeEmbedding

from backend.chatbot.knowledge import DOCS_DIR, build_store, search


def test_rebuild_does_not_duplicate(tmp_path):
    # Fake embeddings, so the test runs without Ollama.
    embeddings = DeterministicFakeEmbedding(size=8)
    first = build_store(embeddings, tmp_path).get()
    second = build_store(embeddings, tmp_path).get()

    assert len(first["ids"]) == len(second["ids"]) > 0
    sources = {meta["source"] for meta in second["metadatas"]}
    assert sources == {file.name for file in DOCS_DIR.glob("*.md")}


def test_search_keeps_best_first_and_applies_cutoff(tmp_path):
    store = build_store(DeterministicFakeEmbedding(size=8), tmp_path)

    hits = search("emergency fund", store, k=3, min_score=-2)
    scores = [score for _, score in hits]
    assert len(hits) == 3 and scores == sorted(scores, reverse=True)
    assert search("emergency fund", store, min_score=2) == []
