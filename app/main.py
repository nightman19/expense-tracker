import os 
from contextlib import asynccontextmanager

from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware

from app.auth import verify_api_key
from app.database import init_db
from app.routers import budgets, categories, expenses, overview, summary


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Expense Tracker API",
    description="A small expese-tracking API = Layer 1 of the MCP learning project",
    version="0.1.0",
    lifespan=lifespan,
)

default_origins = "http://localhost:5173,http://127.0.0.1:5173"
cors_origins = os.environ.get("CORS_ORIGINS", default_origins)

allow_origins = [o.strip() for o in cors_origins.split(",")]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_methods=["*"],  # Allows GET, POST, OPTIONS, PUT, DELETE, etc.
    allow_headers=["*"],  # Allows all headers (Authorization, Content-Type, etc.)
)

auth_dependency = [Depends(verify_api_key)]

app.include_router(categories.router, dependencies=auth_dependency)
app.include_router(expenses.router, dependencies=auth_dependency)
app.include_router(budgets.router, dependencies=auth_dependency)
app.include_router(summary.router, dependencies=auth_dependency)
app.include_router(overview.router, dependencies=auth_dependency)


@app.get("/")
def root():
    return {"status": "ok", "docs": "/docs"}