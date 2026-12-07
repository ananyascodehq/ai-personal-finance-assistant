"""Chat with the bot in the terminal.

Run from the project folder:
    .\\venv\\Scripts\\python.exe -m backend.chatbot.chat [expenses.csv]

Without a CSV it uses the default expense file.

Type a question and press Enter. Type exit to stop.
"""

import argparse
import logging

from backend.chatbot.graph import build_graph
from backend.analysis.processor import InvalidExpenseFile
from backend.chatbot.llm import LLMConfigError
from backend.chatbot.tools import DEFAULT_EXPENSE_FILE, set_expense_file


def main():
    parser = argparse.ArgumentParser(description="Chat about your expenses.")
    parser.add_argument("csv", nargs="?", default=DEFAULT_EXPENSE_FILE, help="expense CSV file")
    args = parser.parse_args()

    # Show our own log lines ("Groq ready", fallback warnings), but hide
    # the HTTP request lines that the libraries print.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    try:
        for warning in set_expense_file(args.csv):
            print(f"Note: {warning}")
        app = build_graph()
    except (InvalidExpenseFile, LLMConfigError) as error:
        print(f"Can't start: {error}")
        return

    print("Ask me anything. Type exit to stop.\n")
    history = []  # the whole conversation, so follow-up questions make sense

    while True:
        try:
            question = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):  # Ctrl+Z / Ctrl+C
            print()
            break

        if question.lower() in ("exit", "quit"):
            break
        if not question:
            continue

        try:
            result = app.invoke({"messages": history + [("user", question)]})
        except Exception as error:
            print(f"Bot: Sorry, something went wrong: {error}\n")
            continue

        history = result["messages"]
        print(f"Bot: {history[-1].content}\n")

    print("Bye!")


if __name__ == "__main__":
    main()
