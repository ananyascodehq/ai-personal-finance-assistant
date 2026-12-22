"""Mountable receipt-processing and confirmation endpoints."""

import hmac
import json
from collections.abc import AsyncIterator
from decimal import Decimal
from hashlib import sha256
from secrets import token_bytes, token_hex
from threading import BoundedSemaphore
from time import monotonic, time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse

from backend.analysis.processor import InvalidExpenseFile
from backend.expense_storage import dataset_generation

from .api_schemas import (
    ConfirmedExpenseResponse,
    ConfirmedReceiptRequest,
    ReceiptConversionRequest,
    ReceiptConversionResponse,
    ReceiptError,
    ReceiptErrorResponse,
    ReceiptProcessingResponse,
)
from .currency import SUPPORTED_CURRENCIES, ConversionError, ReceiptCurrencyConverter, rounded_inr_amount
from .extractor import is_foreign_currency
from .image_processor import DEFAULT_MAX_FILE_BYTES, ReceiptImageError, ReceiptImageLimitError
from .ocr_engine import ReceiptOCRError
from .service import ReceiptProcessingService
from .storage import (
    ConfirmationCapacity,
    ConfirmationConflict,
    DatasetChanged,
    ExpenseStorageError,
    InvalidExpenseSchema,
    ReceiptExpenseStorage,
    ReviewExpired,
)

_service = ReceiptProcessingService()
_currency_converter = ReceiptCurrencyConverter()
_REVIEW_KEY = token_bytes(32)
_REVIEW_TTL = 60 * 60
_CONVERSION_TOKEN_TTL = 15 * 60
_MAX_MULTIPART_BYTES = DEFAULT_MAX_FILE_BYTES + 64 * 1024
_MAX_CONVERSION_BYTES = 4 * 1024
# Allow the existing CSV field limits even when JSON encodes Unicode as escapes.
_MAX_CONFIRMATION_BYTES = 4 * 1024 * 1024
_OCR_SLOTS = BoundedSemaphore(2)
_REVIEW_EXPIRED_MESSAGE = "This receipt review expired. Check whether the expense was saved before processing it again."
_VALIDATION_MESSAGES = {
    "merchant": "Enter a non-empty merchant name using plain text.",
    "date": "Enter a valid transaction date in YYYY-MM-DD format.",
    "amount": "Enter a positive supported INR amount as a plain decimal string.",
    "category": "Enter a non-empty category using plain text.",
    "currency": "Confirm the amount is in INR. Other currencies are unsupported.",
    "inr_confirmed": "Explicitly confirm that the reviewed amount is in INR.",
    "amount_source": "Specify how the reviewed INR amount was obtained.",
    "review_token": "Process the receipt again before confirming.",
}
_CONVERSION_VALIDATION_MESSAGES = {
    "original_currency": "Choose a supported three-letter currency code.",
    "original_amount": "Enter a positive original amount as a plain decimal string.",
    "transaction_date": "Enter a valid transaction date in YYYY-MM-DD format.",
    "manual_rate": "Enter a positive exchange rate as a plain decimal string.",
    "review_token": "Process the receipt again before converting.",
}


class _MultipartLimitError(MultiPartException):
    pass


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail=ReceiptError(code=code, message=message).model_dump())


def _amount_digest(amount: Decimal | None) -> str | None:
    if amount is None:
        return None
    value = format(amount, "f")
    if "." in value:
        value = value.rstrip("0").rstrip(".")
    return sha256(value.encode("ascii")).hexdigest()


def _review_signature(payload: str) -> str:
    return hmac.digest(_REVIEW_KEY, payload.encode("ascii"), "sha256").hex()


def _review_token(currency: str | None, amount: Decimal | None, foreign_only: bool = False,
                  *, generation: str | None = None) -> str:
    # A process-local deadline stays valid through wall-clock adjustments.
    evidence = [
        currency, _amount_digest(amount), foreign_only or is_foreign_currency(currency),
        token_hex(12), int(monotonic()) + _REVIEW_TTL, generation or dataset_generation(),
    ]
    payload = json.dumps(evidence, separators=(",", ":")).encode("ascii").hex()
    return f"{payload}.{_review_signature(payload)}"


def _read_review(token: str) -> tuple[str | None, str | None, bool, str, int, str]:
    payload, signature = token.split(".")
    if not hmac.compare_digest(signature, _review_signature(payload)):
        raise _error(422, "invalid_review", "Process the receipt again before continuing.")
    currency, original, foreign_only, operation, deadline, generation = json.loads(bytes.fromhex(payload))
    if deadline <= monotonic():
        raise _error(422, "review_expired", _REVIEW_EXPIRED_MESSAGE)
    return currency, original, foreign_only, operation, deadline, generation


def _dataset_changed():
    return _error(409, "dataset_changed", "The active expense dataset changed. Process the receipt again before saving.")


def _conversion_token(request: ReceiptConversionRequest, result: ReceiptConversionResponse) -> str:
    evidence = [
        sha256(request.review_token.encode("ascii")).hexdigest(),
        request.original_currency,
        _amount_digest(request.original_amount),
        request.transaction_date.isoformat(),
        format(result.exchange_rate, "f"),
        result.effective_date.isoformat() if result.effective_date else None,
        result.rate_source,
        _amount_digest(result.converted_amount),
        int(time()) + _CONVERSION_TOKEN_TTL,
    ]
    payload = json.dumps(evidence, separators=(",", ":")).encode("ascii").hex()
    return f"{payload}.{_review_signature(f'conversion:{payload}')}"


def _validate_conversion(receipt: ConfirmedReceiptRequest) -> None:
    conversion = receipt.conversion
    if conversion is None:
        raise _error(422, "invalid_conversion_evidence", "Obtain a new conversion or enter the INR amount manually.")
    payload, signature = conversion.conversion_token.split(".")
    if not hmac.compare_digest(signature, _review_signature(f"conversion:{payload}")):
        raise _error(422, "invalid_conversion_evidence", "Obtain a new conversion or enter the INR amount manually.")
    review, currency, original, date, _, _, rate_source, converted, expiry = json.loads(bytes.fromhex(payload))
    if time() >= expiry:
        raise _error(422, "conversion_expired", "The conversion expired. Refresh the rate or enter the INR amount manually.")
    expected_source = "manual" if receipt.amount_source == "manual_rate" else "reference"
    if (
        review != sha256(receipt.review_token.encode("ascii")).hexdigest()
        or currency != conversion.original_currency or original != _amount_digest(conversion.original_amount)
        or date != receipt.date.isoformat() or converted != _amount_digest(receipt.amount)
        or rate_source != expected_source
    ):
        raise _error(422, "invalid_conversion_evidence", "The reviewed fields changed. Obtain a new conversion or enter the INR amount manually.")


def _validate_review(
    receipt: ConfirmedReceiptRequest, currency: str | None, original: str | None, foreign_only: bool,
) -> None:
    if receipt.amount_source in {"conversion", "manual_rate"}:
        _validate_conversion(receipt)
        return
    if receipt.conversion is not None:
        raise _error(422, "invalid_conversion_evidence", "Submit conversion evidence only with a calculated conversion.")
    same_amount = original == _amount_digest(receipt.amount)
    if receipt.amount_source == "ocr":
        if currency != "INR" or original is None:
            raise _error(422, "manual_inr_required", "Review the original currency or enter a verified INR amount.")
        if not same_amount:
            raise _error(422, "receipt_amount_mismatch", "Mark changes to the extracted amount as a manual entry.")
    elif same_amount and currency != "INR":
        if foreign_only:
            raise _error(422, "manual_inr_required", "Enter a verified INR amount manually.")
        if receipt.verified_original_currency != "INR":
            raise _error(422, "original_currency_required", "Select INR only if the original payable amount was in INR.")


def _confirmation_fingerprint(receipt: ConfirmedReceiptRequest) -> bytes:
    payload = receipt.model_dump(mode="json", exclude={"review_token"})
    payload["amount"] = _amount_digest(receipt.amount)
    if receipt.conversion is not None:
        payload["conversion"]["original_amount"] = _amount_digest(receipt.conversion.original_amount)
    return sha256(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("ascii")).digest()


def _limit_json_body(request: Request, limit: int) -> Request:
    size = 0

    async def receive():
        nonlocal size
        message = await request.receive()
        if message["type"] == "http.request":
            size += len(message.get("body", b""))
            if size > limit:
                raise _error(413, "receipt_request_too_large", "The reviewed receipt request is too large.")
        return message

    return Request(request.scope, receive=receive)


class _ReceiptRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()
        is_conversion = self.path.endswith("/convert")
        is_confirmation = self.path.endswith("/confirm")

        async def sanitized_handler(request: Request):
            if is_conversion or is_confirmation:
                limit = _MAX_CONVERSION_BYTES if is_conversion else _MAX_CONFIRMATION_BYTES
                request = _limit_json_body(request, limit)
            try:
                return await handle(request)
            except RequestValidationError as error:
                location = error.errors()[0]["loc"]
                field = location[1] if len(location) == 2 and location[0] == "body" else None
                messages = _CONVERSION_VALIDATION_MESSAGES if is_conversion else _VALIDATION_MESSAGES
                message = messages.get(field, "Submit the reviewed fields as JSON.")
                body = ReceiptErrorResponse(
                    detail=ReceiptError(code="invalid_conversion" if is_conversion else "invalid_confirmation", message=message)
                )
                return JSONResponse(status_code=422, content=body.model_dump())

        return sanitized_handler


router = APIRouter(prefix="/api/receipts", tags=["receipts"], route_class=_ReceiptRoute)


def get_receipt_service() -> ReceiptProcessingService:
    return _service


def get_currency_converter() -> ReceiptCurrencyConverter:
    return _currency_converter


def get_expense_storage() -> ReceiptExpenseStorage:
    try:
        return ReceiptExpenseStorage.from_config()
    except InvalidExpenseFile:
        raise _error(409, "invalid_expense_csv", "Select one active runtime expense file.") from None


async def _admit_receipt() -> AsyncIterator[None]:
    if not _OCR_SLOTS.acquire(blocking=False):
        raise _error(503, "receipt_processing_busy", "Receipt processing is busy. Try again shortly.")
    try:
        yield
    finally:
        _OCR_SLOTS.release()


async def _bounded_multipart(request: Request) -> AsyncIterator[bytes]:
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > _MAX_MULTIPART_BYTES:
            raise _MultipartLimitError("Receipt upload exceeded the multipart limit.")
        yield chunk


async def _read_receipt(request: Request) -> bytes:
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "multipart/form-data":
        raise _error(400, "invalid_upload", "Send one receipt image as multipart form data.")

    try:
        form = await MultiPartParser(
            request.headers, _bounded_multipart(request), max_files=1, max_fields=0
        ).parse()
        try:
            image = form.get("image")
            if not isinstance(image, UploadFile):
                raise _error(400, "invalid_upload", "Select one receipt image in the image field.")
            data = await image.read(DEFAULT_MAX_FILE_BYTES + 1)
            if len(data) > DEFAULT_MAX_FILE_BYTES:
                raise _MultipartLimitError("Receipt image exceeded the file limit.")
            return data
        finally:
            await form.close()
    except _MultipartLimitError:
        raise _error(413, "upload_too_large", "The receipt image must be 10 MiB or smaller.") from None
    except (MultiPartException, ClientDisconnect):
        raise _error(400, "invalid_upload", "Send exactly one complete receipt image.") from None
    except OSError:
        raise _error(503, "upload_failed", "The receipt upload could not be read. Try again.") from None


@router.post(
    "/process",
    response_model=ReceiptProcessingResponse,
    dependencies=[Depends(_admit_receipt)],
    responses={code: {"model": ReceiptErrorResponse} for code in (400, 413, 500, 503)},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["image"],
                        "properties": {"image": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def process_receipt(
    request: Request,
    service: Annotated[ReceiptProcessingService, Depends(get_receipt_service)],
    converter: Annotated[ReceiptCurrencyConverter, Depends(get_currency_converter)],
) -> ReceiptProcessingResponse:
    try:
        generation = await run_in_threadpool(dataset_generation)
    except InvalidExpenseFile:
        raise _error(409, "invalid_expense_csv", "Select one active runtime expense file.") from None
    data = await _read_receipt(request)
    try:
        receipt = await run_in_threadpool(service.process, data)
        return ReceiptProcessingResponse(
            merchant=receipt.merchant,
            date=receipt.date,
            amount=receipt.amount,
            currency=receipt.currency,
            foreign_only=receipt.foreign_only,
            suggested_category=receipt.category,
            warnings=receipt.warnings,
            financial_verification=receipt.financial_verification,
            review_token=_review_token(receipt.currency, receipt.amount, receipt.foreign_only, generation=generation),
            conversion_enabled=converter.enabled,
            supported_currencies=list(SUPPORTED_CURRENCIES),
            date_needs_review=receipt.date is None or any(
                warning.startswith("Ambiguous numeric transaction date") for warning in receipt.warnings
            ),
        )
    except ReceiptImageLimitError:
        raise _error(413, "image_too_large", "The image exceeds the receipt pixel limit.") from None
    except ReceiptImageError:
        raise _error(400, "invalid_image", "Choose a readable, non-empty JPEG or PNG image.") from None
    except ReceiptOCRError:
        raise _error(503, "ocr_failed", "Receipt text recognition failed. Try again or choose another image.") from None
    except Exception:
        raise _error(500, "processing_failed", "The receipt could not be processed. Try again.") from None


@router.post(
    "/convert",
    response_model=ReceiptConversionResponse,
    responses={code: {"model": ReceiptErrorResponse} for code in (404, 409, 413, 422, 429, 502, 503, 504)},
)
def convert_receipt(
    request: ReceiptConversionRequest,
    converter: Annotated[ReceiptCurrencyConverter, Depends(get_currency_converter)],
) -> ReceiptConversionResponse:
    *_, generation = _read_review(request.review_token)
    try:
        if generation != dataset_generation():
            raise _dataset_changed()
    except InvalidExpenseFile:
        raise _error(409, "invalid_expense_csv", "Select one active runtime expense file.") from None
    try:
        rate = converter.get_rate(request.original_currency, request.transaction_date, request.manual_rate)
        converted = rounded_inr_amount(request.original_amount, rate.value)
    except ConversionError as error:
        raise _error(error.status, error.code, str(error)) from None

    warnings = []
    rate_source = "identity"
    if request.manual_rate is not None:
        rate_source = "manual"
    elif request.original_currency != "INR":
        rate_source = "reference"
    if rate_source == "reference":
        warnings.append("Reference rates may differ from your bank or card settlement rate.")
        if rate.effective_date != request.transaction_date:
            warnings.append("The rate was published before the transaction date. Review the effective date before confirming.")
    result = ReceiptConversionResponse(
        original_currency=request.original_currency,
        original_amount=request.original_amount,
        exchange_rate=rate.value,
        transaction_date=request.transaction_date,
        effective_date=rate.effective_date,
        converted_amount=converted,
        provider=rate.provider,
        rate_source=rate_source,
        warnings=warnings,
    )
    if rate_source != "identity":
        result.conversion_token = _conversion_token(request, result)
    return result


@router.post(
    "/confirm",
    response_model=ConfirmedExpenseResponse,
    status_code=201,
    responses={code: {"model": ReceiptErrorResponse} for code in (409, 413, 422, 503)},
)
def confirm_receipt(
    receipt: ConfirmedReceiptRequest,
    storage: Annotated[ReceiptExpenseStorage, Depends(get_expense_storage)],
) -> ConfirmedExpenseResponse:
    currency, original, foreign_only, operation, deadline, generation = _read_review(receipt.review_token)
    expense = ConfirmedExpenseResponse.model_validate(receipt)
    try:
        expense.amount = storage.confirm(
            receipt, operation, deadline, generation, _confirmation_fingerprint(receipt),
            lambda: _validate_review(receipt, currency, original, foreign_only),
        )
    except ReviewExpired:
        raise _error(422, "review_expired", _REVIEW_EXPIRED_MESSAGE) from None
    except DatasetChanged:
        raise _dataset_changed() from None
    except InvalidExpenseFile:
        raise _error(409, "invalid_expense_csv", "Select one active runtime expense file.") from None
    except ConfirmationConflict:
        raise _error(409, "confirmation_conflict", "This receipt review was already saved with different details.") from None
    except ConfirmationCapacity:
        raise _error(503, "confirmation_busy", "Receipt confirmation is at capacity. Try again later.") from None
    except InvalidExpenseSchema:
        raise _error(409, "invalid_expense_csv", "The configured expense CSV has an incompatible format.") from None
    except ExpenseStorageError:
        raise _error(503, "storage_failed", "The expense could not be saved. Try again.") from None
    return expense
