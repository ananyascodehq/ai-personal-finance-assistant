"""One server for the app: Sonia's analysis API plus the chat endpoint.

Run:  python -m uvicorn backend.api:app --reload
"""

import logging
from functools import lru_cache
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel

from backend.analysis.api import app
from backend.chatbot.graph import build_graph
from backend.chatbot.llm import LLMConfigError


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
