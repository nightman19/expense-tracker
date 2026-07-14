from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.database import init_db
from app.routers import budgets, categories, expenses, summary


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app= FastAPI(
    title="Expense Tracker API",
    description="A small expese-tracking API = Layer 1 of the MCP learning project",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(categories.router)
app.include_router(expenses.router)
app.include_router(budgets.router)
app.include_router(summary.router)


app.get("/")
def root():
    return {"status": "ok", "docs": "/docs"}