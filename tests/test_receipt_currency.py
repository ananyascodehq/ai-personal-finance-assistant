import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from io import BytesIO
from threading import Barrier, Event
from unittest.mock import Mock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import pytest

from backend.receipts import currency
from backend.receipts.currency import (
    FRANKFURTER,
    ConversionError,
    ReceiptCurrencyConverter,
    rounded_inr_amount,
)

TODAY = date(2026, 12, 8)
HISTORICAL = date(2007, 7, 30)


@pytest.fixture(autouse=True)
def transaction_clock(monkeypatch):
    monkeypatch.setattr(currency, "current_transaction_date", lambda: TODAY)
    monkeypatch.delenv("RECEIPT_ENABLE_LIVE_RATES", raising=False)


def rate_payload(base="CHF", effective=HISTORICAL, rate="33.456"):
    return f'{{"base": "{base}", "quote": "INR", "date": "{effective}", "rate": {rate}}}'.encode()


def mock_open(payload):
    return Mock(side_effect=lambda request, timeout: BytesIO(payload))


def test_identity_disabled_provider_and_manual_rate_never_use_network():
    opener = Mock(side_effect=AssertionError("Network requests must stay disabled."))
    converter = ReceiptCurrencyConverter(open_url=opener)
    assert converter.get_rate("INR", TODAY).value == Decimal(1)
    manual = converter.get_rate("CHF", HISTORICAL, Decimal("33.45"))
    assert (manual.value, manual.provider, manual.effective_date) == (Decimal("33.45"), "Manual entry", None)
    with pytest.raises(ConversionError) as disabled:
        converter.get_rate("CHF", HISTORICAL)
    assert disabled.value.code == "rate_provider_disabled"
    opener.assert_not_called()


def test_enable_switch_requires_explicit_one(monkeypatch):
    opener = mock_open(rate_payload())
    converter = ReceiptCurrencyConverter(open_url=opener)
    monkeypatch.setenv("RECEIPT_ENABLE_LIVE_RATES", "true")
    assert not converter.enabled
    monkeypatch.setenv("RECEIPT_ENABLE_LIVE_RATES", "1")
    assert converter.get_rate("CHF", HISTORICAL).provider == FRANKFURTER
    opener.assert_called_once()


@pytest.mark.parametrize(("base", "day", "effective", "rate"), [
    ("USD", TODAY, TODAY, "85.1250"),
    ("EUR", date(2007, 7, 29), date(2007, 7, 27), "55.145"),
    ("CHF", HISTORICAL, HISTORICAL, "33.456"),
    ("USD", date(2025, 12, 25), date(2025, 12, 24), "89.005"),
    ("EUR", date(2007, 7, 30), date(2007, 7, 16), "54.175"),
])
def test_latest_historical_weekend_and_holiday_contract(base, day, effective, rate):
    opener = mock_open(rate_payload(base, effective, rate))
    result = ReceiptCurrencyConverter(enabled=True, open_url=opener).get_rate(base, day)
    assert (result.value, result.effective_date, result.provider) == (Decimal(rate), effective, FRANKFURTER)
    (request,), kwargs = opener.call_args
    url = urlsplit(request.full_url)
    assert (url.scheme, url.netloc, url.path) == ("https", "api.frankfurter.dev", f"/v2/rate/{base}/INR")
    assert parse_qs(url.query) == ({} if day == TODAY else {"date": [day.isoformat()]})
    assert request.get_method() == "GET"
    assert request.data is None
    assert kwargs == {"timeout": currency._REQUEST_TIMEOUT}


@pytest.mark.parametrize(("base", "day", "code"), [
    ("ZZZ", HISTORICAL, "unsupported_currency"),
    ("CHF/INR", HISTORICAL, "unsupported_currency"),
    ("$", HISTORICAL, "unsupported_currency"),
    ("CHF", date(2027, 1, 1), "invalid_conversion_date"),
])
def test_invalid_request_never_touches_provider(base, day, code):
    opener = Mock()
    with pytest.raises(ConversionError) as error:
        ReceiptCurrencyConverter(enabled=True, open_url=opener).get_rate(base, day)
    assert error.value.code == code
    opener.assert_not_called()


@pytest.mark.parametrize(("response", "status", "code"), [
    (404, 404, "rate_not_found"),
    (422, 422, "rate_not_supported"),
    (429, 429, "rate_limited"),
    (500, 503, "rate_unavailable"),
    (503, 503, "rate_unavailable"),
    (302, 503, "rate_unavailable"),
    (TimeoutError("private"), 504, "rate_timeout"),
    (URLError(TimeoutError("private")), 504, "rate_timeout"),
    (URLError("private DNS failure"), 503, "rate_unavailable"),
])
def test_provider_failures_are_sanitized_without_latest_fallback(response, status, code):
    failure = HTTPError("https://example.test", response, "private", {}, None) if isinstance(response, int) else response
    opener = Mock(side_effect=failure)
    with pytest.raises(ConversionError) as error:
        ReceiptCurrencyConverter(enabled=True, open_url=opener).get_rate("CHF", HISTORICAL)
    assert (error.value.status, error.value.code) == (status, code)
    assert "private" not in str(error.value)
    opener.assert_called_once()
    assert opener.call_args.args[0].full_url.endswith("?date=2007-07-30")


@pytest.mark.parametrize("payload", [
    b"not JSON", b"[]", b"{}", b"x" * 4097, b"\xff",
    rate_payload(base="USD"),
    rate_payload().replace(b'"quote": "INR"', b'"quote": "EUR"'),
    rate_payload(effective="2007-07-31"), rate_payload(effective="2027-01-01"),
    rate_payload(effective="2007-02-29"), rate_payload(effective="20070730"),
    *(rate_payload(rate=value) for value in ("0", "-1", "NaN", "Infinity", "true", '"1.25"', "1e999")),
])
def test_rejects_invalid_rate_payloads(payload):
    with pytest.raises(ConversionError) as error:
        ReceiptCurrencyConverter(enabled=True, open_url=mock_open(payload)).get_rate("CHF", HISTORICAL)
    assert error.value.code == "invalid_rate_response"


def test_old_rate_cannot_stand_in_for_missing_historical_data():
    opener = mock_open(rate_payload(effective=date(2007, 7, 15)))
    with pytest.raises(ConversionError) as error:
        ReceiptCurrencyConverter(enabled=True, open_url=opener).get_rate("CHF", HISTORICAL)
    assert error.value.code == "rate_not_found"
    opener.assert_called_once()


@pytest.mark.parametrize(("amount", "rate", "expected"), [
    ("54.50", "33.456", "1823.35"),
    ("1", "1.005", "1.01"),
    ("1", "1.004999999999999999999999999999999999", "1.00"),
    ("0.005", "1", "0.01"),
])
def test_decimal_rounding(amount, rate, expected):
    assert str(rounded_inr_amount(Decimal(amount), Decimal(rate))) == expected


@pytest.mark.parametrize(("amount", "rate"), [
    ("0.0049", "1"), ("10000000000000000", "1"), ("9999999999999999", "1"), ("10", "1e64"),
])
def test_conversion_validates_rounded_expense_range(amount, rate):
    with pytest.raises(ConversionError) as error:
        rounded_inr_amount(Decimal(amount), Decimal(rate))
    assert error.value.code == "converted_amount_out_of_range"


def test_cache_expiry_and_bounded_lru(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(currency, "monotonic", lambda: clock[0])
    monkeypatch.setattr(currency, "_MAX_CACHED_RATES", 2)

    def open_rate(request, timeout):
        url = urlsplit(request.full_url)
        value = parse_qs(url.query).get("date", [TODAY.isoformat()])[0]
        return BytesIO(rate_payload(url.path.split("/")[-2], value))

    opener = Mock(side_effect=open_rate)
    converter = ReceiptCurrencyConverter(enabled=True, open_url=opener)
    converter.get_rate("CHF", HISTORICAL)
    converter.get_rate("USD", TODAY)
    clock[0] += currency._LATEST_TTL + 1
    converter.get_rate("CHF", HISTORICAL)
    assert opener.call_count == 2
    converter.get_rate("USD", TODAY)
    converter.get_rate("EUR", TODAY)
    assert opener.call_count == 4
    assert len(converter._cache) == 2
    converter.get_rate("CHF", HISTORICAL)
    assert opener.call_count == 5
    clock[0] += currency._HISTORICAL_TTL + 1
    converter.get_rate("CHF", HISTORICAL)
    assert opener.call_count == 6


def test_concurrent_callers_share_one_fetch_and_leave_a_cached_rate():
    callers_ready = Barrier(8)
    fetch_started = Event()
    release_fetch = Event()

    def open_rate(request, timeout):
        fetch_started.set()
        assert release_fetch.wait(4)
        return BytesIO(rate_payload())

    opener = Mock(side_effect=open_rate)
    converter = ReceiptCurrencyConverter(enabled=True, open_url=opener)

    def get_rate():
        callers_ready.wait(timeout=4)
        return converter.get_rate("CHF", HISTORICAL)

    with ThreadPoolExecutor(max_workers=8) as workers:
        futures = [workers.submit(get_rate) for _ in range(8)]
        try:
            assert fetch_started.wait(4)
        finally:
            release_fetch.set()
        results = [future.result(timeout=5) for future in futures]
    assert all(rate.value == Decimal("33.456") for rate in results)
    assert converter.get_rate("CHF", HISTORICAL) == results[0]
    opener.assert_called_once()


@pytest.mark.skipif(
    os.getenv("RUN_RECEIPT_FX_LIVE_SMOKE") != "1" or os.getenv("RECEIPT_ENABLE_LIVE_RATES") != "1",
    reason="Live Frankfurter smoke requires explicit authorization and both opt-in switches.",
)
def test_live_frankfurter_historical_chf_to_inr():
    converter = ReceiptCurrencyConverter(enabled=True)
    result = converter.get_rate("CHF", HISTORICAL)
    assert result.provider == FRANKFURTER
    assert result.effective_date == HISTORICAL
    assert result.value.is_finite() and result.value > 0
