"""Build the finance knowledge base from the documents in data/docs.

Run from the project folder (Ollama must be running):
    .\\venv\\Scripts\\python.exe -m backend.chatbot.knowledge

Needs the embedding model: ollama pull nomic-embed-text
"""

import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_chroma import Chroma
from langchain_ollama import OllamaEmbeddings
from langchain_text_splitters import Language, RecursiveCharacterTextSplitter

from backend.chatbot.llm import DEFAULT_OLLAMA_URL

load_dotenv()

DATA = Path(__file__).resolve().parents[2] / "data"
DOCS_DIR = DATA / "docs"
STORE_DIR = DATA / "chroma"
EMBED_MODEL = "nomic-embed-text"
TOP_K = 4
MIN_SCORE = 0.6  # finance questions score 0.68+, off-topic ones 0.54 or less


def load_chunks(docs_dir=DOCS_DIR):
    """Read every .md file and cut it into chunks that remember their file."""
    files = sorted(Path(docs_dir).glob("*.md"))
    if not files:
        raise FileNotFoundError(f"No .md files in {docs_dir}")
    splitter = RecursiveCharacterTextSplitter.from_language(
        Language.MARKDOWN, chunk_size=1000, chunk_overlap=150
    )
    return splitter.create_documents(
        [file.read_text(encoding="utf-8") for file in files],
        metadatas=[{"source": file.name} for file in files],
    )


def get_store(embeddings=None, store_dir=STORE_DIR):
    """Open the saved vector store."""
    if embeddings is None:
        url = os.getenv("OLLAMA_BASE_URL", "").strip() or DEFAULT_OLLAMA_URL
        embeddings = OllamaEmbeddings(model=EMBED_MODEL, base_url=url)
    return Chroma(
        collection_name="finance_docs",
        embedding_function=embeddings,
        persist_directory=str(store_dir),
        collection_configuration={"hnsw": {"space": "cosine"}},  # score = similarity, 1 is identical
    )


def build_store(embeddings=None, store_dir=STORE_DIR):
    """Rebuild the store from scratch, so running twice never duplicates."""
    chunks = load_chunks()
    store = get_store(embeddings, store_dir)
    # shortcut: a failed embed leaves the store empty (just rerun), swap
    # collections if the app ever rebuilds while serving questions.
    store.reset_collection()
    store.add_documents(chunks)
    return store


def search(question, store=None, k=TOP_K, min_score=MIN_SCORE):
    """Return up to k (chunk, score) pairs for the question, best first.

    Chunks below min_score are dropped, so an empty list means the
    documents don't cover the question.
    """
    store = store or get_store()
    hits = store.similarity_search_with_relevance_scores(question, k=k)
    return [(doc, score) for doc, score in hits if score >= min_score]


if __name__ == "__main__":
    store = build_store()
    print(f"Saved {len(store.get()['ids'])} chunks to {STORE_DIR}")
