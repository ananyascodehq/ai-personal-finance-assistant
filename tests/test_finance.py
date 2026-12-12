from langchain_core.documents import Document
from langchain_core.messages import AIMessage

from backend.chatbot.finance import NOT_COVERED, build_finance_graph


class FakeLLM:
    """Records what it was sent, so a test can check the prompt."""

    def __init__(self):
        self.sent = None

    def invoke(self, messages):
        self.sent = messages
        return AIMessage(content="3 to 6 months (04_emergency_fund.md)")


def ask(llm, hits):
    graph = build_finance_graph(llm, find=lambda question: hits)
    return graph.invoke({"messages": [("user", "How much emergency fund?")]})["messages"][-1].content


def test_nothing_found_skips_the_model():
    llm = FakeLLM()
    assert ask(llm, []) == NOT_COVERED
    assert llm.sent is None


def test_found_chunks_reach_the_prompt():
    llm = FakeLLM()
    chunk = Document(page_content="Keep 3 to 6 months of expenses.", metadata={"source": "04_emergency_fund.md"})

    assert "3 to 6 months" in ask(llm, [(chunk, 0.9)])
    system = llm.sent[0][1]
    assert "[04_emergency_fund.md]" in system and "Keep 3 to 6 months" in system
