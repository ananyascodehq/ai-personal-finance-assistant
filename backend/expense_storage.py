"""The active CSV and atomic writes for the local, single-process application."""

import csv
import os
from hashlib import sha256
from io import BytesIO, StringIO, TextIOWrapper
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from threading import RLock
from time import sleep

from backend.analysis.processor import InvalidExpenseFile, REQUIRED_COLUMNS, load_and_clean

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXPENSE_FILE = PROJECT_ROOT / "data/uploads/expenses.csv"
LEGACY_EXPENSE_FILE = PROJECT_ROOT / "data/runtime/expenses.csv"
STORAGE_LOCK = RLock()
_selected_path = None
_current_path = None
_generation = 0


class ExpenseStorageError(RuntimeError):
    pass


class InvalidExpenseSchema(ExpenseStorageError):
    pass


def active_path():
    global _current_path, _generation

    with STORAGE_LOCK:
        configured = os.getenv("EXPENSE_CSV_PATH")
        if _selected_path is not None:
            path = _selected_path
        elif configured:
            path = PROJECT_ROOT / configured
        elif LEGACY_EXPENSE_FILE.exists():
            if DEFAULT_EXPENSE_FILE.exists():
                raise InvalidExpenseFile("Multiple runtime expense files exist. Select one using EXPENSE_CSV_PATH.")
            path = LEGACY_EXPENSE_FILE
        else:
            path = DEFAULT_EXPENSE_FILE

        path = path.resolve()
        if path != _current_path:
            _current_path = path
            _generation += 1
        return path


def dataset_generation():
    with STORAGE_LOCK:
        path = active_path()
        return sha256(f"{path}\n{_generation}".encode("utf-8")).hexdigest()[:32]


def select_expense_file(path=None):
    """Select a validated file for the shared readers and writer."""
    global _selected_path

    with STORAGE_LOCK:
        path = Path(path).resolve() if path is not None else active_path()
        if not path.is_file():
            raise InvalidExpenseFile("Expense file not found.")
        df, warnings = load_and_clean(path)
        if df.empty:
            raise InvalidExpenseFile("No expenses found in the file.")
        _selected_path = path
        active_path()
        return warnings


def read_expenses():
    """Read a fresh, consistently cleaned snapshot under the storage lock."""
    with STORAGE_LOCK:
        path = active_path()
        if not path.exists():
            return load_and_clean(BytesIO(b"Date,Category,Amount,Description\n"))
        return load_and_clean(path)


def _header_positions(header):
    labels = [name.strip().casefold() for name in header]
    missing = [column for column in REQUIRED_COLUMNS if column.casefold() not in labels]
    if missing:
        raise InvalidExpenseSchema("Missing columns: " + ", ".join(missing))
    if any(labels.count(column.casefold()) != 1 for column in REQUIRED_COLUMNS):
        raise InvalidExpenseSchema("The expense CSV contains duplicate required columns.")
    return [labels.index(column.casefold()) for column in REQUIRED_COLUMNS]


def _normalize_upload(content):
    # Preserve the original expense field text, including decimal precision and invalid rows.
    with StringIO(content.decode("utf-8-sig"), newline="") as source, StringIO(newline="") as target:
        reader = csv.reader(source, strict=True)
        header = next(reader, None)
        if not header:
            raise InvalidExpenseFile("The file is empty.")
        positions = _header_positions(header)
        writer = csv.writer(target)
        writer.writerow(REQUIRED_COLUMNS)
        for row in reader:
            if not row:
                writer.writerow([])
                continue
            if len(row) != len(header):
                raise InvalidExpenseSchema("The expense CSV contains an incompatible row.")
            writer.writerow([row[index] for index in positions])
        warnings = ["Extra CSV columns were omitted from the four-column expense dataset."] if len(header) > 4 else []
        return target.getvalue().encode("utf-8"), warnings


def _replace_file(staged, destination):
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


def _atomic_write(path, write, validate=None):
    if any(parent.name in {"test_data", "test_receipts"} and parent.parent.name == "data" for parent in path.parents):
        raise ExpenseStorageError("Test fixtures are read-only.")
    staged_path = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, prefix=".receipt-expenses-", suffix=".tmp", delete=False) as staged:
            staged_path = Path(staged.name)
            write(staged)
            staged.flush()
            os.fsync(staged.fileno())
        result = validate(staged_path) if validate else None
        _replace_file(staged_path, path)
        return result
    except (csv.Error, UnicodeError) as error:
        raise InvalidExpenseSchema("The expense file is not a valid UTF-8 CSV.") from error
    except InvalidExpenseFile as error:
        raise InvalidExpenseSchema(str(error)) from error
    except (OSError, ValueError) as error:
        raise ExpenseStorageError("Could not write the expense CSV.") from error
    finally:
        if staged_path is not None:
            try:
                staged_path.unlink(missing_ok=True)
            except OSError:
                pass


def replace_expenses(content):
    global _generation

    try:
        normalized, header_warnings = _normalize_upload(content)
        df, warnings = load_and_clean(BytesIO(normalized))
    except (csv.Error, InvalidExpenseSchema) as error:
        raise InvalidExpenseFile(str(error)) from error
    if df.empty:
        raise InvalidExpenseFile("No expenses found in the file.")

    with STORAGE_LOCK:
        path = active_path()
        _atomic_write(path, lambda staged: staged.write(normalized))
        _generation += 1
    return header_warnings + warnings


def append_expense(path, row):
    """Append an expense without changing any existing row or its decimal text."""
    def write(staged):
        try:
            source = path.open("rb")
        except FileNotFoundError:
            header = REQUIRED_COLUMNS
            staged.write(b"Date,Category,Amount,Description\r\n")
        else:
            with TextIOWrapper(source, encoding="utf-8-sig", newline="") as existing:
                reader = csv.reader(existing, strict=True)
                header = next(reader, [])
                _header_positions(header)
                if len(header) != len(REQUIRED_COLUMNS) or any(row and len(row) != len(header) for row in reader):
                    raise InvalidExpenseSchema("The existing expense CSV has an incompatible row or header.")
                source.seek(0)
                copyfileobj(source, staged)
                source.seek(-1, os.SEEK_END)
                if source.read(1) not in (b"\r", b"\n"):
                    staged.write(b"\r\n")
        values = {column.casefold(): str(row[column]) for column in REQUIRED_COLUMNS}
        if any(len(value) > csv.field_size_limit() for value in values.values()):
            raise InvalidExpenseSchema("An expense field exceeds the supported CSV field size.")
        with StringIO(newline="") as new_row:
            csv.writer(new_row).writerow([values[column.strip().casefold()] for column in header])
            staged.write(new_row.getvalue().encode("utf-8"))

    with STORAGE_LOCK:
        _, warnings = _atomic_write(Path(path).resolve(), write, load_and_clean)
        return warnings
