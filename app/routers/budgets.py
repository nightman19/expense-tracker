from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from app.database import get_session
from app.models import Budget, Category
from app.schemas import BudgetCreate, BudgetUpdate

router = APIRouter(prefix="/budgets", tags=["budgets"])


@router.post("", response_model=Budget)
def create_budget(payload: Budget, session: Session = Depends(get_session)):
    category = session.get(Category, payload.category_id)
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")
    existing = session.exec(select(Budget).where(Budget.category_id == payload.category_id)).first()
    if existing:
        raise HTTPException(status_code=409, detail="Budget already exists for this category; use PATCH to update it")
    budget = Budget.model_validate(payload)
    session.add(budget)
    session.commit()
    session.refresh(budget)
    return budget


@router.get("", response_model=list[Budget])
def list_budgets(session: Session = Depends(get_session)):
    return session.exec(select(Budget)).all()


@router.patch("/{budget_id}", response_model=Budget)
def update_budget(budget_id: int, payload: BudgetUpdate, session: Session = Depends(get_session)):
    budget = session.get(Budget, budget_id)
    if not budget:
        raise HTTPException(status_code=404, detail="Budget not found")
    budget.monthly_limit = payload.monthly_limit
    session.add(budget)
    session.commit()
    session.refresh(budget)
    return budget


@router.delete("/{budget_id}", status_code=204)
def delete_budget(budget_id: int, session: Session = Depends(get_session)):
    budget = session.get(Budget, budget_id)
    if not budget:
        raise HTTPException(status_code=404, detail="Budget not found")
    session.delete(budget)
    session.commit()