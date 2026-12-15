"""Answer general finance questions from the documents in data/docs.

Try it from the project folder (Ollama must be running for the search):
    .\\venv\\Scripts\\python.exe -W ignore -m backend.chatbot.finance "How much emergency fund should I keep?"

    START -> finance -> END
"""

import sys

from langgraph.graph import START, MessagesState, StateGraph

from backend.chatbot.knowledge import search
from backend.chatbot.llm import get_llm

NOT_COVERED = "I don't have that in my finance documents."

PROMPT = (
    "Answer the question using only the document excerpts below. "
    "Name the source file you used. If the excerpts don't answer it, "
    f"say: {NOT_COVERED}\n\n{{context}}"
)


def finance_node(llm=None, find=search):
    """The graph step: search the documents, then answer only from what was found."""
    llm = llm or get_llm()

    def finance(state: MessagesState):
        question = state["messages"][-1].content
        hits = find(question)
        if not hits:  # no model call, so nothing can be made up
            return {"messages": [("ai", NOT_COVERED)]}
        context = "\n\n".join(f"[{doc.metadata['source']}]\n{doc.page_content}" for doc, _ in hits)
        reply = llm.invoke([("system", PROMPT.format(context=context)), ("user", question)])
        return {"messages": [reply]}

    return finance


def build_finance_graph(llm=None, find=search):
    graph = StateGraph(MessagesState)
    graph.add_node("finance", finance_node(llm, find))
    graph.add_edge(START, "finance")
    return graph.compile()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles choke on ₹ and fancy dashes
    result = build_finance_graph().invoke({"messages": [("user", " ".join(sys.argv[1:]))]})
    print(result["messages"][-1].content)
