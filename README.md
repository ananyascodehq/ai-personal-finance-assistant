# ai-personal-finance-assistant

A local personal finance app. You chat with it about your own spending, upload a CSV of expenses, scan receipts, and see a spending dashboard. Amounts are in INR.

- **Chatbot (Ananya):** answers questions about your expenses from tools (totals, categories, unusual spending, saving tips) and general finance questions from 12 finance documents. It uses Groq, with Ollama as the backup if Groq fails.
- **Analysis and dashboard (Sonia):** loads and cleans the CSV and produces the spending insights. See the [analysis guide](backend/analysis/README.md).
- **Receipts (Roshan):** reads a receipt photo with local OCR and adds the confirmed expense to the same CSV. See the [receipt and integration guide](backend/receipts/README.md).

All three share one expense file, so a receipt or an upload shows up in the chat and the dashboard straight away.

## How it fits together

```
React app          ->  FastAPI (backend/api.py)  ->  LangGraph chatbot
   (frontend/)            /api/chat, /api/upload       router -> expense tools  -> active expenses.csv
                          /analyze, /dashboard                -> finance docs (RAG, Chroma)
```

The chatbot router sends spending questions to the expense tools and finance questions to the document search. If the documents have nothing relevant, it says so instead of guessing.

## Setup

You need Python 3 (built and tested on 3.14), Node 20.19+ (or 22.12+), and [Ollama](https://ollama.com) for the local model and embeddings.

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
npm --prefix frontend install
```

Copy `.env.example` to `.env` and fill in your own values:

| Setting | Meaning |
|---|---|
| `LLM_PROVIDER` | `groq` or `ollama`: which model answers first |
| `LLM_FALLBACK` | `ollama` or `none`: backup if the main model fails |
| `GROQ_API_KEY` | your Groq key (never commit it) |
| `GROQ_MODEL` | default `openai/gpt-oss-120b` |
| `OLLAMA_MODEL` | default `qwen3:8b` |
| `OLLAMA_BASE_URL` | default `http://localhost:11434` |

Pull the two Ollama models, then build the finance knowledge base once:

```powershell
ollama pull qwen3:8b
ollama pull nomic-embed-text
.\venv\Scripts\python.exe -m backend.chatbot.knowledge
```

The last command splits `data/docs/*.md` into chunks and saves them in `data/chroma`.

## Run

Build the UI once (and again after frontend changes), then start the app:

```powershell
npm --prefix frontend run build
.\venv\Scripts\python.exe -m uvicorn backend.api:app
```

Open http://localhost:8000. The backend serves both the UI and the API.

While working on the frontend, use two terminals instead, so changes show up straight away at http://localhost:5173:

```powershell
.\venv\Scripts\python.exe -m uvicorn backend.api:app
npm --prefix frontend run dev
```

Try "How much did I spend in total?", "Where can I save money?" or "What is the 50/30/20 rule?", or choose a CSV and select **Analyze** to load your own file (it replaces the current expenses). Attach a receipt with the paperclip in the chat. Interactive API docs are at http://localhost:8000/docs.

To chat in the terminal instead:

```powershell
.\venv\Scripts\python.exe -m backend.chatbot.chat
```

## Expense file format

A CSV with the columns `Date, Category, Amount, Description`, in any order. Amounts like `1,250` and `Rs 400` are read. Rows with an impossible date or a missing or invalid amount are dropped with a warning, and possible duplicates are flagged but kept. A file that is empty, has missing columns, is not readable, or is over 5 MB is rejected and the previous data stays. Sample files are in `data/test_data/`.

## Tests

```powershell
.\venv\Scripts\python.exe -m pytest -q
npm --prefix frontend test
```

Most tests use fake models and need no internet or key. Tests that call a real model or the receipt OCR engine are skipped unless you opt in:

```powershell
$env:RUN_LLM_TESTS=1; $env:RUN_RECEIPT_OCR_SMOKE=1; .\venv\Scripts\python.exe -m pytest -q
```

`tests/run_questions.py` runs a set of sample questions against a real model and checks each answer contains the figure worked out from the CSV.

## Project layout

| Path | What is there |
|---|---|
| `backend/api.py` | `/api/chat` and `/api/upload`, plus the analysis and receipt routes |
| `backend/chatbot/` | `llm.py` (model and fallback), `graph.py` (router and nodes), `tools.py` (expense tools), `knowledge.py` and `finance.py` (document search and answers) |
| `backend/analysis/` | CSV loading and cleaning, insights, dashboard |
| `backend/receipts/` | receipt OCR, categories and confirmation |
| `frontend/src/` | React app: spending dashboard, chat window, receipt review |
| `data/docs/` | the 12 finance documents used for general questions |
| `data/test_data/` | sample and edge-case CSV files |
| `tests/` | pytest suite |

## Team

Ananya Kannan: chatbot, finance documents (RAG), chat screen, chat and upload API. Sonia Saha: analysis and insights. Roshan: receipts and OCR.
