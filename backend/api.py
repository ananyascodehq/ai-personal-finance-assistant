"""One server for the app: Sonia's analysis API plus the chat endpoint.

Run:  python -m uvicorn backend.api:app --reload
"""

import logging
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import File, HTTPException, UploadFile
from pydantic import BaseModel

from backend.analysis.api import app
from backend.analysis.processor import InvalidExpenseFile
from backend.chatbot.graph import build_graph
from backend.chatbot.llm import LLMConfigError
from backend.chatbot.tools import set_expense_file

# shortcut: one shared file for one local user, default data again after a restart; per-user storage if hosted
UPLOAD_PATH = Path("data/uploads/expenses.csv")
MAX_UPLOAD_BYTES = 5 * 1024 * 1024


class Turn(BaseModel):
    role: Literal["user", "assistant"]  # clients can't inject system prompts
    content: str


class ChatRequest(BaseModel):
    message: str
    history: list[Turn] = []


@lru_cache(maxsize=1)  # built on the first chat, so /analyze works without a model
def get_graph():
    return build_graph()


@app.post("/api/chat")
def chat(request: ChatRequest):
    """Answer one question. The server keeps no state: send `history` back each time."""
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Type a question first.")

    history = [turn.model_dump() for turn in request.history]
    history.append({"role": "user", "content": message})

    try:
        reply = get_graph().invoke({"messages": history})["messages"][-1].content
    except LLMConfigError as error:
        raise HTTPException(status_code=503, detail=str(error))
    except Exception:
        logging.exception("Chat failed")
        raise HTTPException(status_code=502, detail="The assistant couldn't answer. Try again.")

    return {"reply": reply, "history": history + [{"role": "assistant", "content": reply}]}


@app.post("/api/upload")
def upload(file: UploadFile = File(...)):
    """Make an uploaded CSV the expenses the chatbot answers from."""
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The file is larger than 5 MB.")

    UPLOAD_PATH.parent.mkdir(parents=True, exist_ok=True)
    pending = UPLOAD_PATH.with_suffix(".tmp")
    pending.write_bytes(content)
    try:
        set_expense_file(pending)  # validate before replacing the current file
        pending.replace(UPLOAD_PATH)
        warnings = set_expense_file(UPLOAD_PATH)
    except InvalidExpenseFile as error:
        raise HTTPException(status_code=400, detail=str(error))
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="The file is not a readable CSV.")
    finally:
        pending.unlink(missing_ok=True)
    return {"warnings": warnings}
