# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                               Finance - Models - Budget                                              #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Budget models for the personal finance system.

This module defines the data structures for monthly budgeting including allocations,
comparisons, and rollover tracking.

Key Components
--------------
AllocationMode
    Mode for budget allocation (fixed amount or percentage of income).
BudgetAllocation
    Individual category allocation within a budget.
MonthlyBudget
    Complete monthly budget with allocations and rollover tracking.
BudgetCategoryComparison
    Comparison of budgeted vs actual for a single category.
BudgetComparison
    Complete comparison report for a monthly budget.

Example
-------
    from finance.models.budget import MonthlyBudget, BudgetAllocation, AllocationMode

    allocation = BudgetAllocation(
        category="groceries",
        category_type="expense",
        mode=AllocationMode.FIXED,
        amount=Decimal("600.00"),
        rollover_enabled=True,
    )

    budget = MonthlyBudget(
        year=2026,
        month=1,
        allocations=[allocation],
    )
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator

from utils.constants import ZERO


# %% 3. Enums ------------------------------------------------------------------------------------------------
class AllocationMode(str, Enum):
    """
    Mode for calculating budget allocation amounts.

    Attributes:
        FIXED: Fixed dollar amount (e.g., $500/month).
        PERCENTAGE_OF_INCOME: Percentage of actual income (e.g., 10% of income).
    """

    FIXED = "fixed"
    PERCENTAGE_OF_INCOME = "pct_income"


# %% 4. Budget Allocation ------------------------------------------------------------------------------------
class BudgetAllocation(BaseModel):
    """
    A budget allocation for a specific category.

    Represents how much should be budgeted for a category, either as a fixed
    amount or as a percentage of actual income.

    Attributes:
        category: Category key (e.g., "dining", "salary", "emergency_fund").
        category_type: "expense", "income", or "savings".
        mode: Allocation mode (fixed or percentage of income).
        amount: Fixed dollar amount (required if mode is FIXED).
        percentage: Percentage of income (required if mode is PERCENTAGE_OF_INCOME).
        transfer_category: For savings, maps to TransferCategory value (e.g., "savings_emergency").
        notes: Optional notes about this allocation.

    Raises:
        ValueError: If amount/percentage don't match the mode.

    Example:
        >>> allocation = BudgetAllocation(
        ...     category="groceries",
        ...     category_type="expense",
        ...     mode=AllocationMode.FIXED,
        ...     amount=Decimal("600.00"),
        ... )
        >>> savings_allocation = BudgetAllocation(
        ...     category="emergency_fund",
        ...     category_type="savings",
        ...     mode=AllocationMode.FIXED,
        ...     amount=Decimal("500.00"),
        ...     transfer_category="savings_emergency",
        ... )
    """

    category: str = Field(min_length=1)
    category_type: str = Field(pattern=r"^(expense|income|savings)$")
    mode: AllocationMode
    amount: Decimal | None = None
    percentage: float | None = None
    transfer_category: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def validate_allocation(self):
        """
        Validate allocation configuration.

        Enforces:
            - FIXED mode requires amount, not percentage.
            - PERCENTAGE_OF_INCOME mode requires percentage, not amount.
            - Percentage must be between 0 and 100 (exclusive of 0).
            - Amount must be non-negative.
            - Savings categories should have a transfer_category.
        """
        if self.mode == AllocationMode.FIXED:
            if self.amount is None:
                raise ValueError("FIXED mode requires amount to be set")
            if self.amount < ZERO:
                raise ValueError("amount must be non-negative")
        elif self.mode == AllocationMode.PERCENTAGE_OF_INCOME:
            if self.percentage is None:
                raise ValueError("PERCENTAGE_OF_INCOME mode requires percentage to be set")
            if not (0 < self.percentage <= 100):
                raise ValueError("percentage must be between 0 (exclusive) and 100 (inclusive)")

        return self


# %% 5. Monthly Budget ---------------------------------------------------------------------------------------
class MonthlyBudget(BaseModel):
    """
    A complete monthly budget.

    Contains all allocations for a calendar month. Budgets are monthly planning
    tools with no rollover between months (zero-based budgeting philosophy).

    Attributes:
        id: Unique identifier for this budget.
        year: Budget year (e.g., 2026).
        month: Budget month (1-12).
        allocations: List of category allocations.
        is_finalized: Whether this month has been finalized (locked).
        created_at: When this budget was created.
        updated_at: When this budget was last updated.

    Example:
        >>> budget = MonthlyBudget(
        ...     year=2026,
        ...     month=1,
        ...     allocations=[...],
        ... )
    """

    id: UUID = Field(default_factory=uuid4)
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)
    allocations: list[BudgetAllocation] = Field(default_factory=list)
    is_finalized: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def get_allocation(self, category: str) -> BudgetAllocation | None:
        """
        Get the allocation for a specific category.

        Args:
            category: Category key to look up.

        Returns:
            BudgetAllocation if found, None otherwise.
        """
        for alloc in self.allocations:
            if alloc.category == category:
                return alloc
        return None


# %% 6. Budget Category Comparison ---------------------------------------------------------------------------
class BudgetCategoryComparison(BaseModel):
    """
    Comparison of budgeted vs actual for a single category.

    Contains the budget amount, actual spending, and variance.

    Attributes:
        category: Category key.
        category_type: "expense", "income", or "savings".
        budgeted: Budget amount for the month.
        actual: Actual amount spent/earned/saved.
        variance: Difference (budgeted - actual for expenses/savings, actual - budgeted for income).
        variance_pct: Variance as percentage of budgeted amount.
        transfer_category: For savings, the TransferCategory value used for actuals.

    Example:
        >>> comparison = BudgetCategoryComparison(
        ...     category="groceries",
        ...     category_type="expense",
        ...     budgeted=Decimal("600.00"),
        ...     actual=Decimal("580.00"),
        ...     variance=Decimal("20.00"),
        ... )
    """

    category: str
    category_type: str
    budgeted: Decimal = ZERO
    actual: Decimal = ZERO
    variance: Decimal = ZERO
    variance_pct: float = 0.0
    transfer_category: str | None = None


# %% 7. Budget Comparison ------------------------------------------------------------------------------------
class BudgetComparison(BaseModel):
    """
    Complete comparison report for a monthly budget.

    Provides a comprehensive view of budget vs actual performance including
    income, expense, and savings breakdowns, totals, and progress through the month.

    Implements zero-based budgeting where: Income = Expenses + Savings
    When Expenses > Income, Savings becomes negative (dissaving).

    Attributes:
        budget: The MonthlyBudget being compared.
        period_start: First day of the budget month.
        period_end: Last day of the budget month.
        income_comparisons: Comparison for each income category.
        expense_comparisons: Comparison for each expense category.
        savings_comparisons: Comparison for each savings category.
        total_income_budgeted: Sum of budgeted income.
        total_income_actual: Sum of actual income.
        total_expenses_budgeted: Sum of budgeted expenses.
        total_expenses_actual: Sum of actual expenses.
        total_savings_budgeted: Sum of budgeted savings.
        total_savings_actual: Sum of actual savings (from manually tagged transfer transactions).
        unallocated: Income budgeted - Expenses budgeted - Savings budgeted.
        net_budgeted: Budgeted net (income - expenses).
        net_actual: Actual net (income - expenses).
        days_elapsed: Days elapsed in the month.
        days_in_month: Total days in the month.
        generated_at: When this comparison was generated.

    Example:
        >>> comparison = BudgetComparison(
        ...     budget=budget,
        ...     period_start=date(2026, 1, 1),
        ...     period_end=date(2026, 1, 31),
        ...     ...
        ... )
    """

    budget: MonthlyBudget
    period_start: date
    period_end: date
    income_comparisons: list[BudgetCategoryComparison] = Field(default_factory=list)
    expense_comparisons: list[BudgetCategoryComparison] = Field(default_factory=list)
    savings_comparisons: list[BudgetCategoryComparison] = Field(default_factory=list)
    total_income_budgeted: Decimal = ZERO
    total_income_actual: Decimal = ZERO
    total_expenses_budgeted: Decimal = ZERO
    total_expenses_actual: Decimal = ZERO
    total_savings_budgeted: Decimal = ZERO
    total_savings_actual: Decimal = ZERO
    unallocated: Decimal = ZERO
    net_budgeted: Decimal = ZERO
    net_actual: Decimal = ZERO
    days_elapsed: int = 0
    days_in_month: int = 0
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def month_progress_pct(self) -> float:
        """Return the percentage of the month elapsed."""
        if self.days_in_month == 0:
            return 0.0
        return (self.days_elapsed / self.days_in_month) * 100

    @property
    def income_variance(self) -> Decimal:
        """Return the income variance (budgeted - actual, positive = under target)."""
        return self.total_income_budgeted - self.total_income_actual

    @property
    def expense_variance(self) -> Decimal:
        """Return the expense variance (budgeted - actual, positive = under budget)."""
        return self.total_expenses_budgeted - self.total_expenses_actual

    @property
    def savings_variance(self) -> Decimal:
        """Return the savings variance (budgeted - actual, positive = under target)."""
        return self.total_savings_budgeted - self.total_savings_actual

    @property
    def implied_savings(self) -> Decimal:
        """Return implied savings (income - expenses). Negative = dissaving."""
        return self.total_income_actual - self.total_expenses_actual
