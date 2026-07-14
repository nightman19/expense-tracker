from calendar import monthrange
from datetime import date as date_type

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, select

from app.database import get_session
from app.models import Budget, Category, Expense
from app.schemas import CategoryBreakdown, MonthSummary

router = APIRouter(prefix="/summary", tags=["summary"])


@router.get("", response_model=MonthSummary)
def get_month_summary(
    month: str = Query(default=None, description="Format YYYY-MM, defaults to current month"),
    session: Session = Depends(get_session),
):
    if month is None:
        today = date_type.today()
        month = f"{today.year:04d}-{today.month:02d}"

    try:
        year_str, month_str = month.split("-")
        year, month_num = int(year_str), int(month_str)
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="month must be in YYYY-MM format")

    start = date_type(year, month_num, 1)
    end = date_type(year, month_num, monthrange(year, month_num)[1])

    expenses = session.exec(
        select(Expense).where(Expense.date >= start, Expense.date <= end)
    ).all()

    categories = {c.id: c for c in session.exec(select(Category)).all()}
    budgets = {b.category_id: b for b in session.exec(select(Budget)).all()}

    totals_by_category: dict[int | None, float] = {}
    for expense in expenses:
        totals_by_category[expense.category_id] = (
            totals_by_category.get(expense.category_id, 0.0) + expense.amount
        )

    breakdown = []
    for category_id, total in totals_by_category.items():
        category = categories.get(category_id)
        budget = budgets.get(category_id)
        limit = budget.monthly_limit if budget else None
        breakdown.append(
            CategoryBreakdown(
                category_id=category_id,
                category_name=category.name if category else "Uncategorized",
                total_spent=round(total, 2),
                budget_limit=limit,
                budget_remaining=round(limit - total, 2) if limit is not None else None,
                over_budget=(limit is not None and total > limit),
            )
        )

    breakdown.sort(key=lambda b: b.total_spent, reverse=True)

    return MonthSummary(
        month=month,
        total_spent=round(sum(totals_by_category.values()), 2),
        by_category=breakdown,
    )