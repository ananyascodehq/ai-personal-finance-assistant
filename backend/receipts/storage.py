"""Process-local idempotent receipt confirmation using shared CSV storage."""

from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from time import monotonic

from backend.analysis.expenses import receipt_to_row
from backend.expense_storage import (
    STORAGE_LOCK, ExpenseStorageError, InvalidExpenseSchema, active_path,
    append_expense, dataset_generation,
)

from .api_schemas import ConfirmedReceiptRequest

_MAX_CONFIRMATIONS = 512
_CONFIRMATIONS: dict[tuple[str, str], tuple[int, bytes, Decimal]] = {}


class ConfirmationConflict(ExpenseStorageError):
    pass


class ConfirmationCapacity(ExpenseStorageError):
    pass


class ReviewExpired(ExpenseStorageError):
    pass


class DatasetChanged(ExpenseStorageError):
    pass


class ReceiptExpenseStorage:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    @classmethod
    def from_config(cls) -> "ReceiptExpenseStorage":
        return cls(active_path())

    def append(self, receipt: ConfirmedReceiptRequest) -> None:
        self._write(self.path, receipt)

    def confirm(
        self, receipt: ConfirmedReceiptRequest, operation: str, deadline: int,
        generation: str, fingerprint: bytes, validate: Callable[[], None],
    ) -> Decimal:
        with STORAGE_LOCK:
            now = monotonic()
            if deadline <= now:
                raise ReviewExpired
            if generation != dataset_generation() or self.path.resolve() != active_path():
                raise DatasetChanged

            for key in [key for key, (expiry, _, _) in _CONFIRMATIONS.items()
                        if expiry <= now or key[0] != generation]:
                del _CONFIRMATIONS[key]
            key = (generation, operation)
            if saved := _CONFIRMATIONS.get(key):
                _, saved_fingerprint, amount = saved
                if saved_fingerprint != fingerprint:
                    raise ConfirmationConflict
                return amount

            validate()
            # Keep every unexpired success for the active dataset.
            if len(_CONFIRMATIONS) >= _MAX_CONFIRMATIONS:
                raise ConfirmationCapacity
            self._write(self.path, receipt)
            _CONFIRMATIONS[key] = (deadline, fingerprint, receipt.amount)
            return receipt.amount

    def _write(self, path: Path, receipt: ConfirmedReceiptRequest) -> None:
        row = receipt_to_row(receipt, exact_amount=True)
        row["Amount"] = format(receipt.amount, "f")
        append_expense(path, row)
