# Spending Insights (analysis module)

This is the analysis engine behind the AI Personal Finance Assistant Project. It reads an expense CSV, cleans it, calculates the numbers, finds unusual expenses and other observations. The dashboard page and the chatbot both use its results.

```
CSV  ->  load_and_clean  ->  metrics + insights  ->  analyze_expenses  ->  /analyze  ->  dashboard page
                                      |
                                      +-> the chatbot calls the same metrics functions as tools
```

## Input format

A CSV with these columns (any order, any capitalisation):

```
Date,Category,Amount,Description
01-Nov,Food,450,Lunch
02-Nov,Shopping,2200,Clothes
03-Nov,Travel,600,Cab
```

## Files

| File | What it does |
|---|---|
| `processor.py` | Loads and cleans the CSV (`load_and_clean`) |
| `metrics.py` | Totals, category spending, highest category, unusual expenses, monthly summary |
| `insights.py` | Turns the numbers into sentences (`generate_insights`) |
| `analyze.py` | `analyze_expenses` / `analyze_file`: everything in one JSON-safe result |
| `api.py` | FastAPI app: `/analyze`, `/health`, `/dashboard` |
| `dashboard.html` | The dashboard page (upload, cards, chart, insights, tables) |
| `expenses.py` | `receipt_to_row` and `add_expenses` for adding confirmed receipts |

## What the cleaning does with bad data

`load_and_clean(file, default_year=2026)` never crashes on messy rows. It skips or fixes them and returns a list of warnings. Row numbers in warnings match the CSV file (the header is row 1).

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

- `total_spend(df)`: total spending
- `spend_by_category(df)`: `{category: amount}`, highest first
- `top_categories(df, n=3)`: list of `{category, amount, percent}`
- `highest_category(df)`: `{categories: [...], amount}` (a list, so ties work)
- `spending_on(df, category)`: total for one category, ignoring capitals; `0.0` if none
- `monthly_summary(df)`: per month, `{month, total, top_category, change_percent}`
- `unusual_expenses(df)`: expenses more than 2x their own category's median, biggest first, each with a `reason`

**To do, daily spending:** the React dashboard already has a "Daily spending" card waiting for this data. Add a `daily_spending` key to the result of `analyze_expenses()` and the chart appears, with no frontend change. Until then the card says "coming soon". Format: one entry per day with spending, oldest first, days without spending may be left out:

```json
"daily_spending": [{"date": "2026-11-01", "amount": 450.0}, {"date": "2026-11-03", "amount": 1200.0}]
```

`insights.py`: `generate_insights(df)` returns a list of sentences:

- Highest category and its share (or a tie), and the top-3 share when there are 4+ categories
- Trend: month-over-month change for multi-month data; first half vs second half of the month for a single month (only reported if the difference is 10% or more)
- A summary of unusual expenses
- Savings ideas: a category at 40% or more of spending; and a 20% cut of Shopping and Entertainment when they are 25% or more of spending

`expenses.py`:

- `receipt_to_row(receipt)`: turns a confirmed receipt (merchant, date, amount, category) into an expense row
- `add_expenses(df, rows)`: adds rows to cleaned data using the same cleaning rules, skips rows with a bad date or amount (with a warning) and returns `(new_df, warnings)`. It does not save anything. Saving to the CSV is done by the chatbot side (`backend/chatbot/tools.py`)

## Result of `analyze_expenses`

```json
{
  "transactions": 45,
  "total": 55610.0,
  "date_range": {"start": "2026-11-01", "end": "2026-11-30"},
  "by_category": {"Shopping": 21420.0, "...": "other categories"},
  "highest_category": {"categories": ["Shopping"], "amount": 21420.0, "percent": 38.5},
  "top_3": [{"category": "Shopping", "amount": 21420.0, "percent": 38.5}],
  "monthly_summary": [{"month": "2026-11", "total": 55610.0, "top_category": "Shopping", "change_percent": null}],
  "unusual_expenses": [{"date": "2026-11-14", "category": "Shopping", "amount": 14000.0, "description": "Laptop bag + accessories", "reason": "..."}],
  "insights": ["Shopping accounts for 39% of your spending and is your highest spending category."],
  "warnings": []
}
```

(Values shortened for the example.)

## Running it

Run the combined server (analysis, chat and upload endpoints):

```
python -m uvicorn backend.api:app --reload
```

- Dashboard page: http://127.0.0.1:8000/dashboard (upload a CSV, see the summary)
- API docs and test panel: http://127.0.0.1:8000/docs

To run only the analysis API: `python -m uvicorn backend.analysis.api:app --reload`

Endpoints in this module:

| Method and path | What it does |
|---|---|
| `POST /analyze` | Upload a CSV (form field `file`, optional `default_year`); returns the result above. Bad files return HTTP 400 with a message |
| `GET /health` | Returns `{"status": "ok"}` |
| `GET /dashboard` | The dashboard page |

The dashboard also sends each uploaded file to `/api/upload` (added by the chatbot side), so the chatbot answers from the same data you see on the page.

## Tests

```
python -m pytest tests\test_processor.py tests\test_clean_amount.py tests\test_clean_category.py tests\test_metrics.py tests\test_load_and_clean.py tests\test_spending_monthly.py tests\test_all_files.py tests\test_insights.py tests\test_analyze.py tests\test_api.py tests\test_expenses.py tests\test_dashboard.py tests\test_end_to_end.py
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

One test (`test_all_files.py`) runs every file through the whole pipeline and checks that the result is valid JSON. Another (`test_end_to_end.py`) adds a receipt and checks that the chatbot and the dashboard agree on the total.

## Design choices and limits

- Everything is rule-based and statistical (medians, percentages). There is no machine learning.
- "Unusually high" means more than 2x the median of the same category. Categories with only one or two expenses are rarely flagged.
- Amounts are shown in rupees. There is no currency conversion.
- Categories are free text, tidied to Title Case. Similar names (such as `Food` and `Dining`) are treated as different.
- Dates without a year use `default_year` (2026). Mixed-year files should include the year.
- Nothing is stored by this module. It works on the data it is given each time.