"""Use the real receipt app with synthetic reference rates in Playwright."""

from io import BytesIO
import os
from types import SimpleNamespace

from backend import api
from backend.chatbot.tools import get_total_spend
from backend.receipts.currency import ReceiptCurrencyConverter
from backend.receipts.router import get_currency_converter


def open_synthetic_rate(request, timeout):
    assert request.full_url == "https://api.frankfurter.dev/v2/rate/CHF/INR?date=2007-07-30"
    assert request.data is None
    return BytesIO(b'{"base":"CHF","quote":"INR","date":"2007-07-30","rate":33.456}')


converter = ReceiptCurrencyConverter(
    enabled=os.getenv("RECEIPT_TEST_REFERENCE_RATES") == "1",
    open_url=open_synthetic_rate, reference_provider="Simulated Frankfurter v2",
)
app = api.app
app.dependency_overrides[get_currency_converter] = lambda: converter


class SyntheticChatGraph:
    def invoke(self, state):
        return {"messages": [SimpleNamespace(content=f"**{get_total_spend.invoke({})}**")]}


api.get_graph = lambda: SyntheticChatGraph()
