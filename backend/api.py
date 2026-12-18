"""Shared API for spending analysis, chat and receipt processing.

Run:  python -m uvicorn backend.api:app --reload
"""

import logging
from functools import lru_cache
from typing import Literal

from fastapi import File, HTTPException, UploadFile
from pydantic import BaseModel

from backend.analysis.api import app
from backend.analysis.analyze import analyze_expenses
from backend.analysis.processor import InvalidExpenseFile
from backend.chatbot.graph import build_graph
from backend.chatbot.llm import LLMConfigError
from backend.expense_storage import ExpenseStorageError, read_expenses, replace_expenses
from backend.receipts.router import router as receipt_router

app.include_router(receipt_router)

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
