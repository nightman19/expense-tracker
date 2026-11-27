from datetime import date as date_type
from typing import Optional

from sqlmodel import SQLModel, Field


# ---- Category ----------------
class CategoryCreate(SQLModel):
    name: str
    color: Optional[str] = None


# ---- Expense ----------------
# Validation constraints (gt=0 etc.) are duplicated here from models.py deliberately:
# the request schema is the API's public contract and must reject bad input at the
# boundary (→ clean 422), before it ever reaches a table model.
class ExpenseCreate(SQLModel):
    amount: float = Field(gt=0)
    description: str
    date: Optional[date_type] = None
    category_id: Optional[int] = None


class ExpenseUpdate(SQLModel):
    """All fields optional - this is a PATCH shape, not a full replace."""
    amount: Optional[float] = Field(default=None, gt=0)
    description: Optional[str] = None
    date: Optional[date_type] = None
    category_id: Optional[int] = None


# --- Budget ----------------
class BudgetCreate(SQLModel):
    category_id: int
    monthly_limit: float = Field(gt=0)


class BudgetUpdate(SQLModel):
    monthly_limit: float = Field(gt=0)


# --- Summary (read-only, computed - not a table)----------------
class CategoryBreakdown(SQLModel):
    category_id: Optional[int]
    category_name: str
    total_spent: float
    budget_limit: Optional[float] = None
    budget_remaining: Optional[float] = None
    over_budget: bool = False


class MonthSummary(SQLModel):
    month: str  # "YYYY-MM"
    total_spent: float
    by_category: list[CategoryBreakdown]


# --- Period budgets (overall day / week / month limits) ---
class PeriodBudgetSet(SQLModel):
    amount: float = Field(gt=0)


class PeriodOverview(SQLModel):
    """Spending against the overall budget for one period.

    `remaining` is always computed from the expenses in the window — never
    stored — so deleting or editing an expense can never leave it stale.
    """

    period: str
    start_date: date_type
    end_date: date_type
    budget: Optional[float] = None
    spent: float
    remaining: Optional[float] = None
    over_budget: bool = False
