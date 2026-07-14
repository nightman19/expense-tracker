from datetime import date as date_type
from typing import Optional

from sqlmodel import Field, SQLModel


class Category(SQLModel, table=True):
    """A spending category, e.g. "Food", "Transport", "Entertainment"."""
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    color: Optional[str] = Field(default=None, description="Hex color for UI display")


class Expense(SQLModel, table=True):
    """A single expense entry."""
    id: Optional[int] = Field(default=None, primary_key=True)
    amount: float = Field(gt=0, description="Expense amount, must be positive")
    description: str
    date: date_type = Field(default_factory=date_type.today, index=True)
    category_id: Optional[int] = Field(default=None, foreign_key="category.id", index=True)


class Budget(SQLModel, table=True):
    """A monthly spending budget for a given category."""
    id: Optional[int] = Field(default=None, primary_key=True)
    category_id: int = Field(foreign_key="category.id", index=True)
    monthly_limit: float = Field(gt=0)