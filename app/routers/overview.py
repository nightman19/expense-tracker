from datetime import date as date_type
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, func, select

from app.database import get_session
from app.models import Expense, PeriodBudget
from app.periods import Period, period_window
from app.schemas import PeriodBudgetSet, PeriodOverview

router = APIRouter(tags=["overview"])


@router.get("/overview", response_model=PeriodOverview)
def get_overview(
    period: Period,
    anchor: Optional[date_type] = Query(
        default=None,
        alias="date",
        description="Any date inside the period (YYYY-MM-DD). Defaults to today (server time).",
    ),
    session: Session = Depends(get_session),
):
    anchor = anchor or date_type.today()
    start, end = period_window(period, anchor)

    spent = session.exec(
        select(func.sum(Expense.amount)).where(Expense.date >= start, Expense.date <= end)
    ).one() or 0.0

    budget_row = session.exec(select(PeriodBudget).where(PeriodBudget.period == period)).first()
    budget = budget_row.amount if budget_row else None

    return PeriodOverview(
        period=period,
        start_date=start,
        end_date=end,
        budget=budget,
        spent=round(spent, 2),
        remaining=round(budget - spent, 2) if budget is not None else None,
        over_budget=budget is not None and spent > budget,
    )


@router.get("/period-budgets", response_model=list[PeriodBudget])
def list_period_budgets(session: Session = Depends(get_session)):
    return session.exec(select(PeriodBudget)).all()


@router.put("/period-budgets/{period}", response_model=PeriodBudget)
def set_period_budget(period: Period, payload: PeriodBudgetSet, session: Session = Depends(get_session)):
    """Create or replace the budget for a period (PUT is idempotent: same call, same result)."""
    row = session.exec(select(PeriodBudget).where(PeriodBudget.period == period)).first()
    if row:
        row.amount = payload.amount
    else:
        row = PeriodBudget(period=period, amount=payload.amount)
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


@router.delete("/period-budgets/{period}", status_code=204)
def delete_period_budget(period: Period, session: Session = Depends(get_session)):
    row = session.exec(select(PeriodBudget).where(PeriodBudget.period == period)).first()
    if not row:
        raise HTTPException(status_code=404, detail=f"No {period} budget is set")
    session.delete(row)
    session.commit()
