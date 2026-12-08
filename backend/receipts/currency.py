"""Fetch reference rates and calculate reviewed receipt amounts in INR."""

import json
import os
from collections import OrderedDict
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, DecimalException, ROUND_HALF_UP, localcontext
from http.client import HTTPException
from threading import Lock
from time import monotonic
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

SUPPORTED_CURRENCIES = (
    "INR", "USD", "EUR", "GBP", "CHF", "JPY", "AED", "SGD", "CAD", "AUD",
    "BDT", "CNY", "HKD", "LKR", "NPR", "NZD", "PKR", "ZAR",
)
FRANKFURTER = "Frankfurter v2"
_RATE_URL = "https://api.frankfurter.dev/v2/rate"
_INR_TIMEZONE = timezone(timedelta(hours=5, minutes=30))
_REQUEST_TIMEOUT = 4
_MAX_RESPONSE_BYTES = 4096
_MAX_PRIOR_DAYS = 14
_MAX_CACHED_RATES = 128
_MAX_PENDING_RATES = 8
_LATEST_TTL = 15 * 60
_HISTORICAL_TTL = 24 * 60 * 60


class ConversionError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class ExchangeRate:
    value: Decimal
    effective_date: date | None
    provider: str


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def current_transaction_date() -> date:
    return datetime.now(_INR_TIMEZONE).date()


def validate_expense_amount(amount: Decimal) -> Decimal:
    # The shared reader strips exponent markers from Pandas numeric values.
    if not amount.is_finite() or not Decimal("0.0001") <= amount < Decimal("1e16") or "e" in str(float(amount)):
        raise ValueError("Amount is outside the range supported by the shared CSV readers.")
    return amount


def rounded_inr_amount(amount: Decimal, rate: Decimal) -> Decimal:
    try:
        with localcontext() as context:
            context.prec = len(amount.as_tuple().digits) + len(rate.as_tuple().digits) + 20
            result = (amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return validate_expense_amount(result)
    except (DecimalException, ValueError):
        raise ConversionError(422, "converted_amount_out_of_range", "The converted INR amount is outside the supported expense range.") from None


def valid_rate(rate: object) -> bool:
    return (
        isinstance(rate, Decimal) and rate.is_finite() and rate > 0
        and len(rate.as_tuple().digits) <= 64 and -64 <= rate.adjusted() <= 64
    )


def _invalid_response() -> ConversionError:
    return ConversionError(502, "invalid_rate_response", "The exchange rate provider returned an invalid response.")


def _unavailable_rate() -> ConversionError:
    return ConversionError(404, "rate_not_found", "No reference rate is available for that currency and date.")


class ReceiptCurrencyConverter:
    def __init__(self, *, enabled: bool | None = None, open_url=None, reference_provider: str = FRANKFURTER) -> None:
        self._enabled = enabled
        self._open_url = open_url if open_url is not None else build_opener(_NoRedirects()).open
        self._reference_provider = reference_provider
        self._lock = Lock()
        self._cache: OrderedDict[tuple[str, date, bool], tuple[ExchangeRate, float]] = OrderedDict()
        self._pending: dict[tuple[str, date, bool], Future[ExchangeRate]] = {}

    @property
    def enabled(self) -> bool:
        if self._enabled is not None:
            return self._enabled
        return os.getenv("RECEIPT_ENABLE_LIVE_RATES") == "1"

    def get_rate(self, currency: str, transaction_date: date, manual_rate: Decimal | None = None) -> ExchangeRate:
        if currency not in SUPPORTED_CURRENCIES:
            raise ConversionError(422, "unsupported_currency", "Select a supported original currency.")
        today = current_transaction_date()
        if transaction_date > today:
            raise ConversionError(422, "invalid_conversion_date", "Choose a transaction date today or earlier.")
        if currency == "INR":
            if manual_rate is not None:
                raise ConversionError(422, "invalid_conversion", "INR receipts use a rate of 1.")
            return ExchangeRate(Decimal(1), transaction_date, "Local INR")
        if manual_rate is not None:
            if not valid_rate(manual_rate):
                raise ConversionError(422, "invalid_conversion", "Enter a positive, supported manual exchange rate.")
            return ExchangeRate(manual_rate, None, "Manual entry")
        if not self.enabled:
            raise ConversionError(503, "rate_provider_disabled", "Automatic reference rates are disabled. Enter a verified rate or INR amount manually.")

        latest = transaction_date == today
        key = (currency, transaction_date, latest)
        with self._lock:
            cached = self._cache.pop(key, None)
            if cached is not None and cached[1] > monotonic():
                self._cache[key] = cached
                return cached[0]
            pending = self._pending.get(key)
            owner = pending is None
            if owner:
                if len(self._pending) >= _MAX_PENDING_RATES:
                    raise ConversionError(503, "rate_provider_busy", "Too many reference rate requests are in progress. Try again.")
                pending = self._pending[key] = Future()

        # Identical requests share one lookup. Other pairs and cache hits can proceed independently.
        if not owner:
            try:
                return pending.result(timeout=_REQUEST_TIMEOUT * 2)
            except TimeoutError:
                raise ConversionError(504, "rate_timeout", "The exchange rate request timed out.") from None

        try:
            rate = self._fetch_rate(currency, transaction_date, latest)
            with self._lock:
                ttl = _LATEST_TTL if latest else _HISTORICAL_TTL
                self._cache[key] = (rate, monotonic() + ttl)
                if len(self._cache) > _MAX_CACHED_RATES:
                    self._cache.popitem(last=False)
            pending.set_result(rate)
            return rate
        except Exception as error:
            pending.set_exception(error)
            raise
        finally:
            with self._lock:
                del self._pending[key]

    def _fetch_rate(self, currency: str, transaction_date: date, latest: bool) -> ExchangeRate:
        url = f"{_RATE_URL}/{currency}/INR"
        if not latest:
            url += f"?date={transaction_date.isoformat()}"
        request = Request(url, headers={"Accept": "application/json"})
        deadline = monotonic() + _REQUEST_TIMEOUT
        try:
            with self._open_url(request, timeout=_REQUEST_TIMEOUT) as response:
                content = bytearray()
                while len(content) <= _MAX_RESPONSE_BYTES:
                    if monotonic() >= deadline:
                        raise TimeoutError
                    chunk = response.read1(_MAX_RESPONSE_BYTES + 1 - len(content))
                    if not chunk:
                        break
                    content.extend(chunk)
        except HTTPError as error:
            error.close()
            if error.code == 404:
                raise _unavailable_rate() from None
            if error.code == 429:
                raise ConversionError(429, "rate_limited", "The exchange rate provider is rate limiting requests. Try again later.") from None
            if error.code == 422:
                raise ConversionError(422, "rate_not_supported", "The provider could not supply a rate for that currency and date.") from None
            raise ConversionError(503, "rate_unavailable", "The exchange rate provider is unavailable.") from None
        except (OSError, HTTPException) as error:
            if isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError):
                raise ConversionError(504, "rate_timeout", "The exchange rate request timed out.") from None
            raise ConversionError(503, "rate_unavailable", "The exchange rate provider could not be reached.") from None

        if len(content) > _MAX_RESPONSE_BYTES:
            raise _invalid_response()
        try:
            data = json.loads(content, parse_float=Decimal, parse_int=Decimal, parse_constant=Decimal)
            if data["base"] != currency or data["quote"] != "INR" or not valid_rate(data["rate"]):
                raise _invalid_response()
            effective_date = date.fromisoformat(data["date"])
            if effective_date.isoformat() != data["date"] or effective_date > transaction_date:
                raise _invalid_response()
        except (ValueError, KeyError, TypeError, DecimalException, RecursionError):
            raise _invalid_response() from None
        if (transaction_date - effective_date).days > _MAX_PRIOR_DAYS:
            raise _unavailable_rate()
        return ExchangeRate(data["rate"], effective_date, self._reference_provider)
