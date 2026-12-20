from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from backend.analysis.analyze import analyze_file
from backend.analysis.processor import InvalidExpenseFile

app = FastAPI(title="Spending Insights API")
DASHBOARD_PAGE = Path(__file__).with_name("dashboard.html")

@app.get("/dashboard", include_in_schema=False)
def dashboard():
    """The dashboard page: upload a CSV and see the analysis."""
    return FileResponse(DASHBOARD_PAGE)
@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/analyze")
def analyze(file: UploadFile = File(...), default_year: int = 2026):
    """Upload an expense CSV and get the full analysis back as JSON."""
    try:
        return analyze_file(file.file, default_year)
    except InvalidExpenseFile as error:
        raise HTTPException(status_code=400, detail=str(error))
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="The file is not a readable CSV.")