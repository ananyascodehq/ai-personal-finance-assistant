"""The chatbot's LangGraph graph.

It takes the conversation and asks the AI from llm.py. If the AI asks for
a tool, the tool runs and the AI sees the result. This repeats until the
AI answers in plain text. A router first decides whether the question is
about the user's expenses or general finance.

    START -> (router) -> chat -> (tools -> chat)* -> END     expenses
                      -> finance -> END                      general finance
"""

from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from backend.chatbot.finance import finance_node
from backend.chatbot.llm import get_llm
from backend.chatbot.tools import EXPENSE_TOOLS

SYSTEM_PROMPT = (
    "Get every number from a tool. Never guess or calculate. "
    "If no tool fits, say so. Show amounts in ₹."
)

ROUTER_PROMPT = (
    "Decide where the user's last message goes. Reply with one word. "
    "expenses: it is about their own spending, categories, totals, or where they can save or cut costs. "
    "finance: anything else, such as a general money question (how something "
    "works, what something is, how much one should keep) or an unrelated one."
)


def route(llm, messages):
    """Pick the path for the latest question: "chat" (expenses) or "finance"."""
    # Plain text of the last few turns, so follow-ups route by context
    # and tool messages never reach the router.
    turns = [
        f"{'User' if m.type == 'human' else 'Bot'}: {m.content[:300]}"
        for m in messages
        if m.type in ("human", "ai") and m.content
    ]
    reply = llm.invoke([("system", ROUTER_PROMPT), ("user", "\n".join(turns[-4:]))])
    # Anything unclear goes to the expense path, the core feature.
    return "finance" if reply.content.strip().lower().startswith("finance") else "chat"


def build_graph():
    """Get the AI ready, then wire up the graph and return it."""
    llm = get_llm(tools=EXPENSE_TOOLS)
    plain_llm = get_llm()  # no tools: for the router and the finance answers

    def chat(state: MessagesState):
        # Added on every call, not saved in the history.
        reply = llm.invoke([("system", SYSTEM_PROMPT)] + state["messages"])
        return {"messages": [reply]}

    graph = StateGraph(MessagesState)
    graph.add_node("chat", chat)
    graph.add_node("finance", finance_node(plain_llm))
    graph.add_conditional_edges(START, lambda state: route(plain_llm, state["messages"]), ["chat", "finance"])
    graph.add_node("tools", ToolNode(EXPENSE_TOOLS))
    graph.add_conditional_edges("chat", tools_condition)  # tool call -> "tools", else END
    graph.add_edge("tools", "chat")
    return graph.compile()
