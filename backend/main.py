"""Local receipt development app."""

from fastapi import FastAPI

from .receipts.router import router

app = FastAPI(title="Receipt Processing")
app.include_router(router)
