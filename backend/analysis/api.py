from fastapi import FastAPI, File, HTTPException, UploadFile

from backend.analysis.analyze import analyze_file
from backend.analysis.processor import InvalidExpenseFile

app = FastAPI(title="Spending Insights API")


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