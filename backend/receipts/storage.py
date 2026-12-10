"""Write confirmed receipt expenses to the local shared CSV."""

import csv
import os
from collections.abc import Callable
from decimal import Decimal
from io import StringIO, TextIOWrapper
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from threading import Lock
from time import monotonic, sleep
from typing import BinaryIO

from backend.analysis.processor import REQUIRED_COLUMNS

from .api_schemas import ConfirmedReceiptRequest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_PATH = _PROJECT_ROOT / "data" / "runtime" / "expenses.csv"
_WRITE_LOCK = Lock()
_MAX_CONFIRMATIONS = 512
_CONFIRMATIONS: dict[tuple[Path, str], tuple[int, bytes, Decimal]] = {}


class ExpenseStorageError(RuntimeError):
    """The confirmed expense could not be stored."""


class InvalidExpenseSchema(ExpenseStorageError):
    """The existing CSV has an incompatible header or row structure."""


class ConfirmationConflict(ExpenseStorageError):
    pass


class ConfirmationCapacity(ExpenseStorageError):
    pass


class ReviewExpired(ExpenseStorageError):
    pass


def _replace_file(staged: Path, destination: Path) -> None:
    # Windows may briefly deny replacement when another application opens the file.
    for delay in (0.025, 0.05, 0.1, 0.2):
        try:
            os.replace(staged, destination)
            return
        except OSError as error:
            if getattr(error, "winerror", None) not in (5, 32, 33):
                raise
            sleep(delay)
    os.replace(staged, destination)


class ReceiptExpenseStorage:
    """Serialize writes in one process and publish complete files atomically."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    @classmethod
    def from_config(cls) -> "ReceiptExpenseStorage":
        configured = os.getenv("EXPENSE_CSV_PATH")
        return cls(_PROJECT_ROOT / configured if configured else _DEFAULT_PATH)

    def append(self, receipt: ConfirmedReceiptRequest) -> None:
        with _WRITE_LOCK:
            self._write(self.path, receipt)

    def confirm(
        self, receipt: ConfirmedReceiptRequest, operation: str, deadline: int,
        fingerprint: bytes, validate: Callable[[], None],
    ) -> Decimal:
        with _WRITE_LOCK:
            now = monotonic()
            if deadline <= now:
                raise ReviewExpired
            try:
                destination = self.path.resolve()
            except (OSError, RuntimeError, ValueError) as error:
                raise ExpenseStorageError("Could not resolve the expense CSV.") from error

            for key in [key for key, (expiry, _, _) in _CONFIRMATIONS.items() if expiry <= now]:
                del _CONFIRMATIONS[key]
            key = (destination, operation)
            if saved := _CONFIRMATIONS.get(key):
                _, saved_fingerprint, amount = saved
                if saved_fingerprint != fingerprint:
                    raise ConfirmationConflict
                return amount

            validate()
            # Keep all unexpired successes. Eviction could let a still-valid review append again.
            if len(_CONFIRMATIONS) >= _MAX_CONFIRMATIONS:
                raise ConfirmationCapacity
            self._write(destination, receipt)
            _CONFIRMATIONS[key] = (deadline, fingerprint, receipt.amount)
            return receipt.amount

    def _write(self, path: Path, receipt: ConfirmedReceiptRequest) -> None:
        row = (
            receipt.date.isoformat(),
            receipt.category,
            format(receipt.amount, "f"),
            receipt.merchant,
        )
        staged_path = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                dir=path.parent, prefix=".receipt-expenses-", suffix=".tmp", delete=False
            ) as staged:
                staged_path = Path(staged.name)
                with StringIO(newline="") as new_rows:
                    writer = csv.writer(new_rows)
                    if not self._copy_existing(path, staged):
                        writer.writerow(REQUIRED_COLUMNS)
                    writer.writerow(row)
                    staged.write(new_rows.getvalue().encode("utf-8"))
                staged.flush()
                os.fsync(staged.fileno())
            _replace_file(staged_path, path)
        except (csv.Error, UnicodeError) as error:
            raise InvalidExpenseSchema("The existing expense file is not a valid UTF-8 CSV.") from error
        except (OSError, ValueError) as error:
            raise ExpenseStorageError("Could not write the expense CSV.") from error
        finally:
            if staged_path is not None:
                try:
                    staged_path.unlink(missing_ok=True)
                except OSError:
                    pass

    @staticmethod
    def _copy_existing(path: Path, destination: BinaryIO) -> bool:
        try:
            source = path.open("rb")
        except FileNotFoundError:
            return False
        with TextIOWrapper(source, encoding="utf-8-sig", newline="") as existing:
            reader = csv.reader(existing, strict=True)
            if next(reader, None) != REQUIRED_COLUMNS:
                raise InvalidExpenseSchema("The existing expense CSV header is incompatible.")
            if any(row and len(row) != len(REQUIRED_COLUMNS) for row in reader):
                raise InvalidExpenseSchema("The existing expense CSV contains an incompatible row.")
            source.seek(0)
            copyfileobj(source, destination)
            source.seek(-1, os.SEEK_END)
            if source.read(1) not in (b"\r", b"\n"):
                destination.write(b"\r\n")
        return True
