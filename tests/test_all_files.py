import json
from pathlib import Path

import pytest

from backend.analysis.metrics import (
    highest_category,
    monthly_summary,
    spend_by_category,
    spending_on,
    top_categories,
    total_spend,
    unusual_expenses,
)
from backend.analysis.processor import InvalidExpenseFile, load_and_clean

DATA = Path(__file__).resolve().parent.parent / "data" / "test_data"
BAD_FILES = {"11_wrong_column_names.csv", "12_missing_column.csv"}
ALL_FILES = sorted(path.name for path in DATA.glob("*.csv"))


@pytest.mark.parametrize("name", ALL_FILES)
def test_every_file_runs_through_the_pipeline(name):
    if name in BAD_FILES:
        with pytest.raises(InvalidExpenseFile):
            load_and_clean(DATA / name)
        return

    df, warnings = load_and_clean(DATA / name)
    result = {
        "total": total_spend(df),
        "by_category": spend_by_category(df),
        "top_3": top_categories(df),
        "highest": highest_category(df),
        "unusual": unusual_expenses(df),
        "monthly": monthly_summary(df),
        "food": spending_on(df, "food"),
        "warnings": warnings,
    }
    json.dumps(result)  # must be JSON-safe so the API can return it
    assert result["total"] >= 0
    assert sum(result["by_category"].values()) == pytest.approx(result["total"])