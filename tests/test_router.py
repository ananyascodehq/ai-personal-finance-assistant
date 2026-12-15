"""Does the router send each question down the right path?

The fake-model tests always run. The real-model check calls a model, so it
is skipped unless asked for (PowerShell):
    $env:RUN_LLM_TESTS=1; .\\venv\\Scripts\\python.exe -m pytest tests/test_router.py
Uses the model in LLM_PROVIDER, with no fallback.
"""

import os

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from backend.chatbot.graph import ROUTER_PROMPT, route

QUESTIONS = [
    ("How much did I spend on food?", "chat"),
    ("Where did I spend the most?", "chat"),
    ("What are my top 3 categories?", "chat"),
    ("Were there any unusual expenses?", "chat"),
    ("Where can I save money?", "chat"),
    ("How much emergency fund should I keep?", "finance"),
    ("What is a credit score?", "finance"),
    ("How does the 50/30/20 rule work?", "finance"),
    ("What is a mutual fund SIP?", "finance"),
    ("Should I buy health insurance?", "finance"),
    ("How do I make dosa?", "finance"),  # off-topic: the finance node says it isn't covered
    ("Who won the cricket match?", "finance"),
]


class FakeLLM:
    def __init__(self, answer):
        self.answer = answer
        self.sent = None

    def invoke(self, messages):
        self.sent = messages
        return AIMessage(content=self.answer)


@pytest.mark.parametrize("answer, path", [
    ("finance", "finance"), ("Finance.", "finance"),
    ("expenses", "chat"), ("no idea", "chat"), ("", "chat"),
])
def test_reply_picks_path(answer, path):
    assert route(FakeLLM(answer), [HumanMessage("hi")]) == path


def test_router_sees_text_turns_only():
    history = [
        HumanMessage("How much on food?"),
        AIMessage(content="", tool_calls=[{"name": "t", "args": {}, "id": "1"}]),
        ToolMessage(content="9390", tool_call_id="1"),
        AIMessage("You spent 9390."),
        HumanMessage("and on health?"),
    ]
    llm = FakeLLM("expenses")
    route(llm, history)
    assert llm.sent[0] == ("system", ROUTER_PROMPT)
    assert llm.sent[1][1] == "User: How much on food?\nBot: You spent 9390.\nUser: and on health?"


@pytest.mark.skipif(not os.getenv("RUN_LLM_TESTS"), reason="calls a real model, set RUN_LLM_TESTS=1")
@pytest.mark.parametrize("ask, path", QUESTIONS)
def test_real_model_routes(ask, path):
    from backend.chatbot.llm import get_llm

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("LLM_FALLBACK", "none")
        assert route(get_llm(), [HumanMessage(ask)]) == path
