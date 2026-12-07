"""The chatbot's LangGraph graph.

It takes the conversation and asks the AI from llm.py. If the AI asks for
a tool, the tool runs and the AI sees the result. This repeats until the
AI answers in plain text.

    START -> chat -> (tools -> chat)* -> END
"""

from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from backend.chatbot.llm import get_llm
from backend.chatbot.tools import EXPENSE_TOOLS

SYSTEM_PROMPT = (
    "Get every number from a tool. Never guess or calculate. "
    "If no tool fits, say so. Show amounts in ₹."
)


def build_graph():
    """Get the AI ready, then wire up the graph and return it."""
    llm = get_llm(tools=EXPENSE_TOOLS)

    def chat(state: MessagesState):
        # Added on every call, not saved in the history.
        reply = llm.invoke([("system", SYSTEM_PROMPT)] + state["messages"])
        return {"messages": [reply]}

    graph = StateGraph(MessagesState)
    graph.add_node("chat", chat)
    graph.add_edge(START, "chat")
    graph.add_node("tools", ToolNode(EXPENSE_TOOLS))
    graph.add_conditional_edges("chat", tools_condition)  # tool call -> "tools", else END
    graph.add_edge("tools", "chat")
    return graph.compile()
