# Spending Insights (analysis module)

This is the analysis engine behind the AI Personal Finance Assistant Project. It reads an expense CSV, cleans it, calculates spending metrics, finds unusual expenses and generates insights. The dashboard page and chatbot both use its results.

```text
CSV  ->  load_and_clean  ->  metrics + insights  ->  analyze_expenses  ->  /analyze
                                      |
                                      +-> dashboard and chatbot
```

## Input format

A CSV with these columns (any order, any capitalisation):

```csv
Date,Category,Amount,Description
01-Nov,Food,450,Lunch
02-Nov,Shopping,2200,Clothes
03-Nov,Travel,600,Cab
```

## Files

| File | What it does |
|---|---|
| `processor.py` | Loads and cleans the CSV (`load_and_clean`) |
| `metrics.py` | Spending totals, category metrics, daily and weekday spending, top expenses, summary statistics and filters |
| `insights.py` | Turns the numbers into sentences (`generate_insights`) |
| `analyze.py` | `analyze_expenses` / `analyze_file`: produces one JSON-safe analysis result |
| `api.py` | FastAPI app: `/analyze`, `/health`, `/dashboard` |
| `dashboard.html` | The dashboard page (upload, cards, chart, insights and tables) |
| `expenses.py` | `receipt_to_row` and `add_expenses` for adding confirmed receipts |

## What the cleaning does with bad data

`load_and_clean(file, default_year=2026)` handles messy rows and returns a list of warnings. Row numbers in warnings match the CSV file (the header is row 1).

| Problem | What happens |
|---|---|
| Missing or wrong columns, empty file | Clear error (`InvalidExpenseFile`, HTTP 400 in the API) |
| Completely blank rows | Dropped silently |
| Duplicate rows | Kept, but flagged with a warning (repeat purchases can be real) |
| Amounts like `1,250` or `Rs 400` | Converted to numbers |
| Blank, text, zero or negative amounts | Row skipped, with a warning |
| Category with extra spaces or odd capitals | Tidied (`" food "`, `FOOD` become `Food`) |
| Blank category | Set to `Uncategorized`, with a warning |
| Dates: `01-Nov`, `01-Nov-2026`, `2026-11-01`, `03/11/2026` | Parsed. A missing year uses `default_year`. Day comes first in `dd/mm/yyyy` |
| Invalid dates (`31-Nov`, text, blank) | Row skipped, with a warning |
| Blank description | Becomes empty text (so results are always valid JSON) |

The cleaned data is sorted by date.

## Functions

`metrics.py` (all take the cleaned DataFrame):

### Existing metrics

- `total_spend(df)`: total spending.
- `spend_by_category(df)`: `{category: amount}`, highest first.
- `top_categories(df, n=3)`: list of `{category, amount, percent}`.
- `highest_category(df)`: `{categories: [...], amount}` (a list, so ties work).
- `spending_on(df, category)`: total for one category, ignoring capitals; `0.0` if none.
- `monthly_summary(df)`: per month, `{month, total, top_category, change_percent}`.
- `unusual_expenses(df)`: expenses more than 2x their own category's median, biggest first, each with a `reason`.

### Additional dashboard metrics

- `daily_spending(df)`: daily totals in date order, returned as `{date, total}` entries. Multiple expenses on the same date are combined.
- `weekday_spending(df)`: spending totals for all seven weekdays, Monday first. Days without spending have a total of `0.0`.
- `top_expenses(df, n=5)`: the five largest individual expenses by default, largest first. Each entry includes date, category, amount and description.
- `category_details(df)`: one entry per category, including total, transaction count, average transaction amount and percentage of overall spending.
- `summary_stats(df)`: headline statistics:
  - `average_per_transaction`
  - `average_per_day`
  - `days_with_spending`
  - `busiest_day`
  - `largest_expense`
- `filter_expenses(df, start=None, end=None, categories=None)`: filters expenses by optional start date, end date and category selection. Dates use `YYYY-MM-DD`; the end date is inclusive. All filters are optional.

`insights.py`: `generate_insights(df)` returns a list of sentences:

- Highest category and its share (or a tie), and the top-3 share when there are 4+ categories.
- Trend: month-over-month change for multi-month data; first half vs second half of the month for a single month (only reported if the difference is 10% or more).
- A summary of unusual expenses.
- Savings ideas: a category at 40% or more of spending; and a 20% cut of Shopping and Entertainment when they are 25% or more of spending.

`expenses.py`:

- `receipt_to_row(receipt)`: turns a confirmed receipt (merchant, date, amount, category) into an expense row.
- `add_expenses(df, rows)`: adds rows to cleaned data using the same cleaning rules, skips rows with a bad date or amount (with a warning) and returns `(new_df, warnings)`. It does not save anything. Saving to the CSV is done by the chatbot side (`backend/chatbot/tools.py`).

## Result of `analyze_expenses`

The analysis result includes the original fields and the additional dashboard fields:

```json
{
  "transactions": 45,
  "total": 55610.0,
  "date_range": {
    "start": "2026-11-01",
    "end": "2026-11-30"
  },
  "by_category": {
    "Shopping": 21420.0
  },
  "highest_category": {
    "categories": ["Shopping"],
    "amount": 21420.0,
    "percent": 38.5
  },
  "top_3": [
    {"category": "Shopping", "amount": 21420.0, "percent": 38.5}
  ],
  "monthly_summary": [
    {
      "month": "2026-11",
      "total": 55610.0,
      "top_category": "Shopping",
      "change_percent": null
    }
  ],
  "daily_spending": [
    {"date": "2026-11-01", "total": 450.0}
  ],
  "weekday_spending": [
    {"day": "Mon", "total": 2200.0},
    {"day": "Tue", "total": 600.0}
  ],
  "top_expenses": [
    {
      "date": "2026-11-14",
      "category": "Shopping",
      "amount": 14000.0,
      "description": "Laptop bag + accessories"
    }
  ],
  "category_details": [
    {
      "category": "Shopping",
      "total": 21420.0,
      "count": 8,
      "average": 2677.5,
      "percent": 38.5
    }
  ],
  "summary_stats": {
    "average_per_transaction": 1235.78,
    "average_per_day": 1853.67,
    "days_with_spending": 25,
    "busiest_day": {"date": "2026-11-14", "total": 14000.0},
    "largest_expense": {
      "date": "2026-11-14",
      "category": "Shopping",
      "amount": 14000.0,
      "description": "Laptop bag + accessories"
    }
  },
  "unusual_expenses": [],
  "insights": [],
  "warnings": [],
  "filters": {
    "applied": {
      "start": null,
      "end": null,
      "categories": []
    },
    "available_categories": ["Food", "Shopping", "Travel"],
    "date_bounds": {
      "start": "2026-11-01",
      "end": "2026-11-30"
    }
  }
}
```

(Values are illustrative and shortened for the example.)

When filters are supplied to `analyze_expenses` or `analyze_file`, the spending metrics are calculated using the filtered data. The `filters` result also records the applied filters and the available categories and date bounds from the original dataset.

## Running it

Run the combined server (analysis, chat and upload endpoints):

```bash
python -m uvicorn backend.api:app --reload
```

- Dashboard page: http://127.0.0.1:8000/dashboard
- API docs and test panel: http://127.0.0.1:8000/docs

To run only the analysis API:

```bash
python -m uvicorn backend.analysis.api:app --reload
```

Endpoints in this module:

| Method and path | What it does |
|---|---|
| `POST /analyze` | Upload a CSV (form field `file`, optional `default_year`); returns the analysis result. Bad files return HTTP 400 with a message |
| `GET /health` | Returns `{"status": "ok"}` |
| `GET /dashboard` | Serves the dashboard page |

The dashboard also sends each uploaded file to `/api/upload` (added by the chatbot side), so the chatbot answers from the same data you see on the page.

## Tests

Run the full test suite:

```bash
python -m pytest -q
```

To run the analysis-specific tests:

```bash
python -m pytest tests\test_processor.py tests\test_clean_amount.py tests\test_clean_category.py tests\test_metrics.py tests\test_load_and_clean.py tests\test_spending_monthly.py tests\test_all_files.py tests\test_insights.py tests\test_analyze.py tests\test_api.py tests\test_expenses.py tests\test_daily_spending.py tests\test_extra_fields.py tests\test_dashboard.py tests\test_end_to_end.py
```

The tests run against the CSV files in `data/test_data/`:

| File | What it checks |
|---|---|
| `01_nov_clean.csv` | Normal month with 3 planted large expenses |
| `02_multi_month_with_year.csv` | Monthly summary and trends |
| `03_doc_example.csv` | The 3-row example from the project brief |
| `04_messy.csv` | Text and negative amounts, bad dates, messy categories, duplicate, blank row |
| `05` to `10` | Single row, single category, ties, empty file, identical amounts, extreme values |
| `11` to `13` | Wrong column names, a missing column, shuffled column order |
| `14_full_year_large.csv` | A full year of data |

The analysis tests cover CSV cleaning, metrics, insights, API responses, dashboard behaviour, daily spending, weekday spending, category details, summary statistics and filtering.

One test (`test_all_files.py`) runs every file through the whole pipeline and checks that the result is valid JSON. Another (`test_end_to_end.py`) adds a receipt and checks that the chatbot and the dashboard agree on the total.

## Design choices and limits

- Everything is rule-based and statistical (medians, percentages). There is no machine learning in this analysis module.
- "Unusually high" means more than 2x the median of the same category. Categories with only one or two expenses are rarely flagged.
- Amounts are shown in rupees. There is no currency conversion.
- Categories are free text, tidied to Title Case. Similar names (such as `Food` and `Dining`) are treated as different.
- Dates without a year use `default_year` (2026). Mixed-year files should include the year.
- Nothing is stored by this module. It works on the data it is given each time.