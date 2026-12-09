"""Questions for the chatbot, with the tool it should call and the true answer.

Used by tests/run_questions.py. The true answers were checked by running the
tools on each CSV.

Each question has:
    file    CSV the chatbot is started with
    ask     what the user types
    tool    tool that must be called, or None if no tool fits
    args    arguments that must match (a missing one counts as its default)
    expect  text that must appear in the reply (case and commas ignored);
            a tuple means any one of its items will do
"""

NOV = "data/test_data/01_nov_clean.csv"
TIE = "data/test_data/07_tie_highest_category.csv"
EMPTY_FILE = "data/test_data/08_empty_only_header.csv"

TOOL_DEFAULTS = {"n": 3}

QUESTIONS = [
    {"id": 1, "file": NOV, "ask": "How much did I spend in total?",
     "tool": "get_total_spend", "expect": ["55610"]},
    {"id": 2, "file": NOV, "ask": "How much did I spend on food?",
     "tool": "get_spend_by_category", "args": {"category": "food"}, "expect": ["9390"]},
    {"id": 3, "file": NOV, "ask": "How much did I spend on health?",
     "tool": "get_spend_by_category", "args": {"category": "health"}, "expect": ["2240"]},
    {"id": 4, "file": NOV, "ask": "What are my top 3 expense categories?",
     "tool": "get_top_categories", "args": {"n": 3}, "expect": ["21420", "12950", "9390"]},
    {"id": 5, "file": NOV, "ask": "What are my top 2 categories?",
     "tool": "get_top_categories", "args": {"n": 2}, "expect": ["21420", "12950"]},
    {"id": 6, "file": NOV, "ask": "Where did I spend the most?",
     "tool": "get_highest_category", "expect": ["shopping", "21420"]},
    {"id": 7, "file": NOV, "ask": "Which category costs me the most money?",
     "tool": "get_highest_category", "expect": ["shopping", "21420"]},
    {"id": 8, "file": NOV, "ask": "Were there any unusual expenses?",
     "tool": "get_unusual_expenses", "expect": ["14000", "9500", "3800"]},
    {"id": 9, "file": NOV, "ask": "Where can I save money?",
     "tool": "get_saving_suggestions", "expect": ["shopping"]},
    {"id": 10, "file": NOV, "ask": "How much did I spend on rent?",
     "tool": "get_spend_by_category", "args": {"category": "rent"},
     "expect": [("no category", "no rent", "isn't a", 'no "rent"')]},
    {"id": 11, "file": NOV, "ask": "What's the weather today?",
     "tool": None, "expect": []},
    {"id": 12, "file": TIE, "ask": "Where did I spend the most?",
     "tool": "get_highest_category", "expect": ["food", "travel", "1000"]},
    {"id": 13, "file": TIE, "ask": "What are my top 3 categories?",
     "tool": "get_top_categories", "args": {"n": 3}, "expect": ["food", "travel", "bills", "500"]},
    {"id": 14, "file": TIE, "ask": "Were there any unusual expenses?",
     "tool": "get_unusual_expenses",
     "expect": [("no unusual", "none", "nothing unusual", "didn't find", "did not find", "no expenses")]},
]
