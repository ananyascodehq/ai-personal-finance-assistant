"""Shared API for spending analysis, chat and receipt processing.

Run:  python -m uvicorn backend.api:app --reload
"""

import logging
import time
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import Depends, File, HTTPException, Request, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.analysis.api import app
from backend.analysis.analyze import analyze_expenses
from backend.analysis.processor import InvalidExpenseFile
from backend.chatbot.graph import build_graph
from backend.chatbot.llm import LLMConfigError
from backend.expense_storage import ExpenseStorageError, read_expenses, replace_expenses
from backend.receipts.router import router as receipt_router

app.include_router(receipt_router)

FRONTEND_BUILD = Path(__file__).resolve().parents[1] / "frontend/dist"

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_MESSAGE_CHARS = 2000
MAX_HISTORY_TURNS = 20  # the router reads the last 4; older turns only cost tokens
CHAT_PER_MINUTE = 20  # each question costs about 3 Groq requests of a 100/day quota
UPLOAD_PER_MINUTE = 10

_hits = defaultdict(deque)


def rate_limit(per_minute):
    """Reject a client that calls the same route too often (keeps the Groq quota safe)."""

    def check(request: Request):
        # shortcut: in memory per IP, so it resets on restart and isn't shared between
        # workers; use a shared store (e.g. Redis) if this is ever hosted.
        now = time.monotonic()
        hits = _hits[(request.client.host if request.client else "?", request.url.path)]
        while hits and now - hits[0] > 60:
            hits.popleft()
        if len(hits) >= per_minute:
            raise HTTPException(status_code=429, detail="Too many requests. Wait a minute and try again.",
                                headers={"Retry-After": "60"})
        hits.append(now)

    return check


class Turn(BaseModel):
    role: Literal["user", "assistant"]  # clients can't inject system prompts
    content: str = Field(max_length=20000)


class ChatRequest(BaseModel):
    message: str
    history: list[Turn] = []


@lru_cache(maxsize=1)  # built on the first chat, so /analyze works without a model
def get_graph():
    return build_graph()


@app.post("/api/chat", dependencies=[Depends(rate_limit(CHAT_PER_MINUTE))])
def chat(request: ChatRequest):
    """Answer one question. The server keeps no state: send `history` back each time."""
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Type a question first.")
    if len(message) > MAX_MESSAGE_CHARS:
        raise HTTPException(status_code=400, detail=f"Keep your question under {MAX_MESSAGE_CHARS} characters.")

    history = [turn.model_dump() for turn in request.history][-MAX_HISTORY_TURNS:]
    history.append({"role": "user", "content": message})

    try:
        reply = get_graph().invoke({"messages": history})["messages"][-1].content
    except LLMConfigError as error:
        raise HTTPException(status_code=503, detail=str(error))
    except Exception:
        logging.exception("Chat failed")
        raise HTTPException(status_code=502, detail="The assistant couldn't answer. Try again.")

    return {"reply": reply, "history": history + [{"role": "assistant", "content": reply}]}


@app.post("/api/upload", dependencies=[Depends(rate_limit(UPLOAD_PER_MINUTE))])
def upload(file: UploadFile = File(...)):
    """Make an uploaded CSV the expenses the chatbot answers from."""
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The file is larger than 5 MB.")

    try:
        warnings = replace_expenses(content)
    except InvalidExpenseFile as error:
        raise HTTPException(status_code=400, detail=str(error))
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="The file is not a readable CSV.")
    except ExpenseStorageError:
        raise HTTPException(status_code=503, detail="The expense file could not be replaced. Try again.") from None
    return {"warnings": warnings}


@app.get("/api/expenses/analysis")
def active_analysis():
    """Analyze the same active CSV used by the chatbot and receipts."""
    try:
        df, warnings = read_expenses()
        return analyze_expenses(df, warnings)
    except InvalidExpenseFile as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="The file is not a readable CSV.") from None
    except (ExpenseStorageError, OSError):
        raise HTTPException(status_code=503, detail="The expense file could not be read. Try again.") from None


def serve_frontend(app, build):
    """Serve the built React app at /. Without a build, only the API runs."""
    if (build / "index.html").is_file():
        app.mount("/", StaticFiles(directory=build, html=True), name="frontend")


serve_frontend(app, FRONTEND_BUILD)  # keep last: routes added after a mount at / are never reached
