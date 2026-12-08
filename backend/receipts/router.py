"""Mountable receipt-processing and confirmation endpoints."""

import hmac
import json
from collections.abc import AsyncIterator
from decimal import Decimal
from hashlib import sha256
from secrets import token_bytes
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse

from .api_schemas import (
    ConfirmedExpenseResponse,
    ConfirmedReceiptRequest,
    ReceiptError,
    ReceiptErrorResponse,
    ReceiptProcessingResponse,
)
from .extractor import AMBIGUOUS_CURRENCIES
from .image_processor import DEFAULT_MAX_FILE_BYTES, ReceiptImageError, ReceiptImageLimitError
from .ocr_engine import ReceiptOCRError
from .service import ReceiptProcessingService
from .storage import ExpenseStorageError, InvalidExpenseSchema, ReceiptExpenseStorage

_service = ReceiptProcessingService()
_REVIEW_KEY = token_bytes(32)
_MAX_MULTIPART_BYTES = DEFAULT_MAX_FILE_BYTES + 64 * 1024
_VALIDATION_MESSAGES = {
    "merchant": "Enter a non-empty merchant name using plain text.",
    "date": "Enter a valid transaction date in YYYY-MM-DD format.",
    "amount": "Enter a positive supported INR amount as a plain decimal string.",
    "category": "Enter a non-empty category using plain text.",
    "currency": "Confirm the amount is in INR. Other currencies are unsupported.",
    "inr_confirmed": "Explicitly confirm that the reviewed amount is in INR.",
    "amount_source": "Specify whether OCR or manual entry supplied the amount.",
    "review_token": "Process the receipt again before confirming.",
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


def _review_token(currency: str | None, amount: Decimal | None) -> str:
    # Keep OCR evidence bound to the review without retaining uploads or receipt records.
    payload = json.dumps([currency, _amount_digest(amount)]).encode("ascii").hex()
    return f"{payload}.{_review_signature(payload)}"


def _validate_review(receipt: ConfirmedReceiptRequest) -> None:
    payload, signature = receipt.review_token.split(".")
    if not hmac.compare_digest(signature, _review_signature(payload)):
        raise _error(422, "invalid_review", "Process the receipt again before confirming.")
    currency, original = json.loads(bytes.fromhex(payload))
    same_amount = original == _amount_digest(receipt.amount)
    foreign = currency is not None and currency != "INR" and currency not in AMBIGUOUS_CURRENCIES
    needs_manual = original is None or (currency is not None and currency != "INR")
    if (needs_manual and receipt.amount_source != "manual") or (foreign and same_amount):
        raise _error(422, "manual_inr_required", "Enter a verified INR amount manually.")
    if receipt.amount_source == "ocr" and not same_amount:
        raise _error(422, "receipt_amount_mismatch", "Mark changes to the extracted amount as a manual entry.")


class _ReceiptRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def sanitized_handler(request: Request):
            try:
                return await handle(request)
            except RequestValidationError as error:
                location = error.errors()[0]["loc"]
                field = location[1] if len(location) == 2 and location[0] == "body" else None
                message = _VALIDATION_MESSAGES.get(field, "Submit the reviewed expense fields as JSON.")
                body = ReceiptErrorResponse(
                    detail=ReceiptError(code="invalid_confirmation", message=message)
                )
                return JSONResponse(status_code=422, content=body.model_dump())

        return sanitized_handler


router = APIRouter(prefix="/api/receipts", tags=["receipts"], route_class=_ReceiptRoute)


def get_receipt_service() -> ReceiptProcessingService:
    return _service


def get_expense_storage() -> ReceiptExpenseStorage:
    return ReceiptExpenseStorage.from_config()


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
) -> ReceiptProcessingResponse:
    data = await _read_receipt(request)
    try:
        receipt = await run_in_threadpool(service.process, data)
        return ReceiptProcessingResponse(
            merchant=receipt.merchant,
            date=receipt.date,
            amount=receipt.amount,
            currency=receipt.currency,
            suggested_category=receipt.category,
            warnings=receipt.warnings,
            review_token=_review_token(receipt.currency, receipt.amount),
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
    "/confirm",
    response_model=ConfirmedExpenseResponse,
    status_code=201,
    responses={code: {"model": ReceiptErrorResponse} for code in (409, 422, 503)},
)
def confirm_receipt(
    receipt: ConfirmedReceiptRequest,
    storage: Annotated[ReceiptExpenseStorage, Depends(get_expense_storage)],
) -> ConfirmedExpenseResponse:
    _validate_review(receipt)
    expense = ConfirmedExpenseResponse.model_validate(receipt)
    try:
        storage.append(receipt)
    except InvalidExpenseSchema:
        raise _error(409, "invalid_expense_csv", "The configured expense CSV has an incompatible format.") from None
    except ExpenseStorageError:
        raise _error(503, "storage_failed", "The expense could not be saved. Try again.") from None
    return expense
