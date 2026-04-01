# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                              Finance - Services - Budget                                             #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Budget service for managing monthly budgets.

This module provides the BudgetService class for creating, loading, saving,
and comparing monthly budgets against actual transaction data.

Philosophy
----------
This implements zero-based budgeting where: Income = Expenses + Savings

Each month starts fresh with no rollover from previous months. Budgets are
monthly planning tools, not accumulation systems. When Expenses > Income,
savings becomes negative (dissaving), correctly representing drawing down
savings to cover the shortfall.

Savings are tracked via manually tagged transfers from bank accounts to
savings/investment accounts. Transfers must be explicitly categorized as
savings (e.g., savings_emergency, investment) to count toward savings actuals.

Key Features
------------
- Load and save monthly budgets as JSON files
- Create budgets from defaults, templates, or by copying previous months
- Calculate budget vs actual comparisons
- Track savings via manually tagged transfer transactions
- Finalize months to lock budgets

Example
-------
    from finance.services.budget import BudgetService

    service = BudgetService(
        budgets_dir=Path("data/budgets"),
        config_dir=Path("src/config"),
        statement_generator=generator,
    )

    # Create a budget for January 2026
    budget = service.create_budget(2026, 1)

    # Get comparison against actuals
    comparison = service.get_comparison(2026, 1)

    # Finalize month (locks the budget)
    service.finalize_month(2026, 1)
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

import yaml

from finance.models.budget import (
    AllocationMode,
    BudgetAllocation,
    BudgetCategoryComparison,
    BudgetComparison,
    MonthlyBudget,
)

if TYPE_CHECKING:
    from finance.services.reports import StatementGenerator

# Import category lists and constants for consistency across the codebase
from utils.dates import working_month_range
from utils.constants import (
    BUDGET_INCOME_CATEGORIES as INCOME_CATEGORIES,
    BUDGET_EXPENSE_CATEGORIES as EXPENSE_CATEGORIES,
    BUDGET_SAVINGS_CATEGORIES as SAVINGS_CATEGORIES,
    ZERO,
)
from utils.serialisation import FinanceEncoder

# Each savings category maps to itself as the transfer category
SAVINGS_TRANSFER_MAP = {cat: cat for cat in SAVINGS_CATEGORIES}


def _decimal_hook(obj: dict) -> dict:
    """Convert decimal strings back to Decimal objects."""
    for key, value in obj.items():
        if isinstance(value, str):
            # Try to parse as Decimal if it looks numeric
            try:
                if "." in value or value.lstrip("-").isdigit():
                    obj[key] = Decimal(value)
            except (ValueError, ArithmeticError):
                pass
    return obj


# %% 4. Budget Service ---------------------------------------------------------------------------------------
class BudgetService:
    """
    Service for managing monthly budgets.

    Handles loading/saving budgets, creating new budgets from configuration,
    calculating comparisons against actual transactions, and managing rollover.

    Attributes:
        budgets_dir: Directory where budget JSON files are stored.
        config_dir: Directory containing budgets.yaml configuration.
        statement_generator: Optional generator for fetching actual transaction data.
    """

    def __init__(
            self,
            budgets_dir: Path | str,
            config_dir: Path | str,
            statement_generator: StatementGenerator | None = None,
    ):
        """
        Initialize the budget service.

        Args:
            budgets_dir: Directory for storing budget JSON files.
            config_dir: Directory containing budgets.yaml.
            statement_generator: Generator for actual transaction data.
        """
        self.budgets_dir = Path(budgets_dir)
        self.config_dir = Path(config_dir)
        self.statement_generator = statement_generator
        self._config_cache: dict | None = None

        # Ensure budgets directory exists
        self.budgets_dir.mkdir(parents=True, exist_ok=True)

    # --------------------------------------------------------------------------------------------------------
    # Configuration Loading
    # --------------------------------------------------------------------------------------------------------

    def _load_config(self) -> dict:
        """Load and cache the budgets.yaml configuration."""
        if self._config_cache is not None:
            return self._config_cache

        config_path = self.config_dir / "budgets.yaml"
        if not config_path.exists():
            self._config_cache = {"defaults": {}, "templates": {}}
            return self._config_cache

        with open(config_path, "r", encoding="utf-8") as f:
            self._config_cache = yaml.safe_load(f) or {}

        return self._config_cache

    def _get_defaults(self) -> dict:
        """Get default allocations from config."""
        config = self._load_config()
        return config.get("defaults", {})

    def _get_template(self, template_name: str) -> dict | None:
        """Get a specific template from config."""
        config = self._load_config()
        templates = config.get("templates", {})
        return templates.get(template_name)

    # --------------------------------------------------------------------------------------------------------
    # File Operations
    # --------------------------------------------------------------------------------------------------------

    def _get_budget_path(self, year: int, month: int) -> Path:
        """Get the file path for a budget."""
        return self.budgets_dir / f"budget_{year}_{month:02d}.json"

    def load_budget(self, year: int, month: int) -> MonthlyBudget | None:
        """
        Load a budget from disk.

        Args:
            year: Budget year.
            month: Budget month (1-12).

        Returns:
            MonthlyBudget if found, None otherwise.
        """
        path = self._get_budget_path(year, month)
        if not path.exists():
            return None

        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f, object_hook=_decimal_hook)

        budget_data = data.get("budget", data)

        # Convert allocations
        allocations = []
        for alloc_data in budget_data.get("allocations", []):
            # Handle mode conversion
            mode_value = alloc_data.get("mode", "fixed")
            if isinstance(mode_value, str):
                mode = AllocationMode(mode_value)
            else:
                mode = mode_value

            allocations.append(BudgetAllocation(
                category=alloc_data["category"],
                category_type=alloc_data["category_type"],
                mode=mode,
                amount=alloc_data.get("amount"),
                percentage=alloc_data.get("percentage"),
                transfer_category=alloc_data.get("transfer_category"),
                notes=alloc_data.get("notes"),
            ))

        return MonthlyBudget(
            id=UUID(budget_data["id"]) if isinstance(budget_data.get("id"), str) else budget_data.get("id", None),
            year=budget_data["year"],
            month=budget_data["month"],
            allocations=allocations,
            is_finalized=budget_data.get("is_finalized", False),
            created_at=datetime.fromisoformat(budget_data["created_at"]) if isinstance(budget_data.get("created_at"),
                                                                                       str) else budget_data.get(
                "created_at"),
            updated_at=datetime.fromisoformat(budget_data["updated_at"]) if isinstance(budget_data.get("updated_at"),
                                                                                       str) else budget_data.get(
                "updated_at"),
        )

    def save_budget(self, budget: MonthlyBudget) -> Path:
        """
        Save a budget to disk.

        Args:
            budget: Budget to save.

        Returns:
            Path to the saved file.
        """
        path = self._get_budget_path(budget.year, budget.month)

        # Update timestamp
        budget.updated_at = datetime.now(timezone.utc)

        # Serialize
        data = {
            "budget": {
                "id": str(budget.id),
                "year": budget.year,
                "month": budget.month,
                "is_finalized": budget.is_finalized,
                "allocations": [
                    {
                        "category": a.category,
                        "category_type": a.category_type,
                        "mode": a.mode.value,
                        "amount": str(a.amount) if a.amount is not None else None,
                        "percentage": a.percentage,
                        "transfer_category": a.transfer_category,
                        "notes": a.notes,
                    }
                    for a in budget.allocations
                ],
                "created_at": budget.created_at.isoformat(),
                "updated_at": budget.updated_at.isoformat(),
            }
        }

        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        return path

    def list_budgets(self) -> list[tuple[int, int, bool]]:
        """
        List all saved budgets.

        Returns:
            List of (year, month, is_finalized) tuples, sorted by date.
        """
        budgets = []
        for path in self.budgets_dir.glob("budget_*.json"):
            try:
                parts = path.stem.split("_")
                if len(parts) >= 3:
                    year = int(parts[1])
                    month = int(parts[2])
                    budget = self.load_budget(year, month)
                    is_finalized = budget.is_finalized if budget else False
                    budgets.append((year, month, is_finalized))
            except (ValueError, IndexError):
                continue

        budgets.sort(key=lambda x: (x[0], x[1]))
        return budgets

    # --------------------------------------------------------------------------------------------------------
    # Budget Creation
    # --------------------------------------------------------------------------------------------------------

    def _build_allocations_from_config(
            self,
            base_config: dict,
            template_config: dict | None = None,
    ) -> list[BudgetAllocation]:
        """Build allocation list from configuration."""
        allocations = []

        # Process income categories
        income_config = base_config.get("income", {})
        if template_config:
            income_config = {**income_config, **template_config.get("income", {})}

        for category in INCOME_CATEGORIES:
            cat_config = income_config.get(category, {})
            if not cat_config:
                continue

            mode_str = cat_config.get("mode", "fixed")
            mode = AllocationMode(mode_str)

            allocations.append(BudgetAllocation(
                category=category,
                category_type="income",
                mode=mode,
                amount=Decimal(str(cat_config["amount"])) if cat_config.get("amount") is not None else None,
                percentage=cat_config.get("percentage"),
                notes=cat_config.get("notes"),
            ))

        # Process expense categories
        expense_config = base_config.get("expenses", {})
        if template_config:
            expense_config = {**expense_config, **template_config.get("expenses", {})}

        for category in EXPENSE_CATEGORIES:
            cat_config = expense_config.get(category, {})
            if not cat_config:
                continue

            mode_str = cat_config.get("mode", "fixed")
            mode = AllocationMode(mode_str)

            allocations.append(BudgetAllocation(
                category=category,
                category_type="expense",
                mode=mode,
                amount=Decimal(str(cat_config["amount"])) if cat_config.get("amount") is not None else None,
                percentage=cat_config.get("percentage"),
                notes=cat_config.get("notes"),
            ))

        # Process savings categories
        savings_config = base_config.get("savings", {})
        if template_config:
            savings_config = {**savings_config, **template_config.get("savings", {})}

        for category in SAVINGS_CATEGORIES:
            cat_config = savings_config.get(category, {})
            if not cat_config:
                continue

            mode_str = cat_config.get("mode", "fixed")
            mode = AllocationMode(mode_str)

            # Get transfer_category from config or default to category (they match by design)
            transfer_category = cat_config.get("transfer_category", category)

            allocations.append(BudgetAllocation(
                category=category,
                category_type="savings",
                mode=mode,
                amount=Decimal(str(cat_config["amount"])) if cat_config.get("amount") is not None else None,
                percentage=cat_config.get("percentage"),
                transfer_category=transfer_category,
                notes=cat_config.get("notes"),
            ))

        return allocations

    def create_budget(
            self,
            year: int,
            month: int,
            template: str | None = None,
            copy_from: tuple[int, int] | None = None,
    ) -> MonthlyBudget:
        """
        Create a new monthly budget.

        Each month starts fresh with no rollover from previous months.
        This follows zero-based budgeting philosophy where budgets are
        monthly planning tools, not accumulation systems.

        Args:
            year: Budget year.
            month: Budget month (1-12).
            template: Optional template name to use.
            copy_from: Optional (year, month) tuple to copy allocations from.

        Returns:
            Newly created MonthlyBudget.

        Raises:
            ValueError: If budget already exists, template not found, or source
                budget for copy not found.
        """
        # Check if budget already exists
        existing = self.load_budget(year, month)
        if existing:
            raise ValueError(f"Budget for {year}-{month:02d} already exists")

        if copy_from:
            # Copy allocations from another month
            source_year, source_month = copy_from
            source_budget = self.load_budget(source_year, source_month)
            if not source_budget:
                raise ValueError(f"Source budget {source_year}-{source_month:02d} not found")

            allocations = source_budget.allocations.copy()

        elif template:
            # Use template
            template_config = self._get_template(template)
            if not template_config:
                raise ValueError(f"Template '{template}' not found")

            defaults = self._get_defaults()
            allocations = self._build_allocations_from_config(defaults, template_config)

        else:
            # Use defaults
            defaults = self._get_defaults()
            allocations = self._build_allocations_from_config(defaults)

        budget = MonthlyBudget(
            year=year,
            month=month,
            allocations=allocations,
        )

        self.save_budget(budget)
        return budget

    # --------------------------------------------------------------------------------------------------------
    # Comparison Generation
    # --------------------------------------------------------------------------------------------------------

    def _get_actuals_by_category(
            self,
            year: int,
            month: int,
    ) -> tuple[dict[str, Decimal], dict[str, Decimal]]:
        """
        Get actual income and expenses by category for a month.

        Returns:
            Tuple of (income_by_category, expenses_by_category) dicts.
        """
        if not self.statement_generator:
            return {}, {}

        # Get period dates (working-day month boundaries)
        start_date, end_date = working_month_range(year, month)

        # Generate income statement for the period
        income_stmt = self.statement_generator.generate_income_statement(
            start_date=start_date,
            end_date=end_date,
            exclude_gifts=False,  # Include gifts for budget tracking
            exclude_super=True,  # Budget shows only cash income
        )

        # Extract category totals
        income_by_category = {}
        for cat_total in income_stmt.income_by_category:
            income_by_category[cat_total.category] = cat_total.total

        expenses_by_category = {}
        for cat_total in income_stmt.expenses_by_category:
            expenses_by_category[cat_total.category] = cat_total.total

        return income_by_category, expenses_by_category

    def _get_savings_actuals_by_category(
            self,
            year: int,
            month: int,
    ) -> dict[str, Decimal]:
        """
        Get actual savings transfers by category for a month.

        Reads from enriched transactions (transactions_enriched.json) for transfers
        with savings-related TransferCategory values and groups them by budget
        savings category.

        Only counts outgoing transfers (from source account to savings) to avoid
        double-counting, since both sides of internal transfers appear in the data.

        Args:
            year: Budget year.
            month: Budget month.

        Returns:
            Dict mapping budget savings category to actual amount saved.
        """
        # Read from enriched transactions file
        enriched_path = self.budgets_dir.parent / "enriched" / "transactions_enriched.json"
        if not enriched_path.exists():
            return {}

        with open(enriched_path, "r", encoding="utf-8") as f:
            transactions = json.load(f)

        # Get period dates (working-day month boundaries)
        start_date, end_date = working_month_range(year, month)

        savings_by_category: dict[str, Decimal] = {}

        for txn in transactions:
            # Parse transaction date
            try:
                txn_date = date.fromisoformat(txn.get("date", "")[:10])
            except (ValueError, TypeError):
                continue

            # Check if in period
            if not (start_date <= txn_date <= end_date):
                continue

            # Get enrichment data
            enrichment = txn.get("enrichment", {})
            if enrichment.get("transaction_type") != "transfer":
                continue

            # Only count outgoing transfers ("transfer to") to avoid double-counting
            # Both sides of internal transfers appear in the data
            description = txn.get("description", "").lower()
            if "transfer from" in description:
                continue  # Skip incoming side of transfer

            # Get the category from enrichment
            category = enrichment.get("category", "")

            # Check if category is a savings category (names match between budget and transfer)
            if category in SAVINGS_CATEGORIES:
                try:
                    amount = Decimal(str(txn.get("amount", "0")))
                except (ValueError, TypeError):
                    continue

                if category not in savings_by_category:
                    savings_by_category[category] = ZERO
                savings_by_category[category] += amount

        return savings_by_category

    def get_comparison(
            self,
            year: int,
            month: int,
            as_of_date: date | None = None,
    ) -> BudgetComparison | None:
        """
        Generate a comparison of budget vs actual for a month.

        Args:
            year: Budget year.
            month: Budget month.
            as_of_date: Optional date to calculate progress (defaults to today
                or end of month if in the past).

        Returns:
            BudgetComparison if budget exists, None otherwise.
        """
        budget = self.load_budget(year, month)
        if not budget:
            return None

        # Get period boundaries (working-day month)
        period_start, period_end = working_month_range(year, month)
        total_days = (period_end - period_start).days + 1

        # Determine as_of_date for progress calculation
        today = date.today()
        if as_of_date is None:
            if today > period_end:
                as_of_date = period_end
            elif today < period_start:
                as_of_date = period_start
            else:
                as_of_date = today

        days_elapsed = (as_of_date - period_start).days + 1
        days_elapsed = max(0, min(days_elapsed, total_days))

        # Get actual data
        income_actual, expenses_actual = self._get_actuals_by_category(year, month)
        savings_actual = self._get_savings_actuals_by_category(year, month)

        # Calculate total actual income for percentage-based allocations
        total_income_actual = sum(income_actual.values(), start=ZERO)

        # Build income comparisons
        income_comparisons = []
        for alloc in budget.allocations:
            if alloc.category_type != "income":
                continue

            actual = income_actual.get(alloc.category, ZERO)

            # Calculate budgeted amount
            if alloc.mode == AllocationMode.FIXED:
                budgeted = alloc.amount or ZERO
            else:
                # For income, percentage doesn't make sense - treat as 0
                budgeted = ZERO

            # Variance: positive means under target (still waiting for income)
            variance = budgeted - actual

            income_comparisons.append(BudgetCategoryComparison(
                category=alloc.category,
                category_type="income",
                budgeted=budgeted,
                actual=actual,
                variance=variance,
                variance_pct=float(variance / budgeted * 100) if budgeted != ZERO else 0.0,
            ))

        # Build expense comparisons
        expense_comparisons = []
        for alloc in budget.allocations:
            if alloc.category_type != "expense":
                continue

            actual = expenses_actual.get(alloc.category, ZERO)

            # Calculate budgeted amount
            if alloc.mode == AllocationMode.FIXED:
                budgeted = alloc.amount or ZERO
            else:  # PERCENTAGE_OF_INCOME
                pct = alloc.percentage or 0.0
                budgeted = total_income_actual * Decimal(str(pct / 100))

            # Variance: positive means under budget (good for expenses)
            variance = budgeted - actual

            expense_comparisons.append(BudgetCategoryComparison(
                category=alloc.category,
                category_type="expense",
                budgeted=budgeted,
                actual=actual,
                variance=variance,
                variance_pct=float(variance / budgeted * 100) if budgeted > ZERO else 0.0,
            ))

        # Build savings comparisons
        savings_comparisons = []
        for alloc in budget.allocations:
            if alloc.category_type != "savings":
                continue

            # Use transfer_category to look up actuals — budget categories (e.g. "emergency_fund")
            # differ from enrichment categories (e.g. "savings_emergency")
            lookup_key = alloc.transfer_category or alloc.category
            actual = savings_actual.get(lookup_key, ZERO)

            # Calculate budgeted amount
            if alloc.mode == AllocationMode.FIXED:
                budgeted = alloc.amount or ZERO
            else:  # PERCENTAGE_OF_INCOME
                pct = alloc.percentage or 0.0
                budgeted = total_income_actual * Decimal(str(pct / 100))

            # Variance: positive means under-saved (saved less than budgeted)
            variance = budgeted - actual

            savings_comparisons.append(BudgetCategoryComparison(
                category=alloc.category,
                category_type="savings",
                budgeted=budgeted,
                actual=actual,
                variance=variance,
                variance_pct=float(variance / budgeted * 100) if budgeted > ZERO else 0.0,
                transfer_category=alloc.transfer_category,
            ))

        # Calculate totals
        total_income_budgeted = sum((c.budgeted for c in income_comparisons), start=ZERO)
        total_expenses_budgeted = sum((c.budgeted for c in expense_comparisons), start=ZERO)
        total_expenses_actual = sum((c.actual for c in expense_comparisons), start=ZERO)
        total_savings_budgeted = sum((c.budgeted for c in savings_comparisons), start=ZERO)
        total_savings_actual = sum((c.actual for c in savings_comparisons), start=ZERO)

        # Calculate unallocated (zero-based budgeting check)
        unallocated = total_income_budgeted - total_expenses_budgeted - total_savings_budgeted

        return BudgetComparison(
            budget=budget,
            period_start=period_start,
            period_end=period_end,
            income_comparisons=income_comparisons,
            expense_comparisons=expense_comparisons,
            savings_comparisons=savings_comparisons,
            total_income_budgeted=total_income_budgeted,
            total_income_actual=total_income_actual,
            total_expenses_budgeted=total_expenses_budgeted,
            total_expenses_actual=total_expenses_actual,
            total_savings_budgeted=total_savings_budgeted,
            total_savings_actual=total_savings_actual,
            unallocated=unallocated,
            net_budgeted=total_income_budgeted - total_expenses_budgeted,
            net_actual=total_income_actual - total_expenses_actual,
            days_elapsed=days_elapsed,
            days_in_month=total_days,
        )

    # --------------------------------------------------------------------------------------------------------
    # Month Finalization
    # --------------------------------------------------------------------------------------------------------

    def finalize_month(self, year: int, month: int) -> None:
        """
        Finalize a month's budget.

        Marks the budget as finalized (locked) to prevent further modifications.
        No rollover is calculated as each month starts fresh (zero-based budgeting).

        Args:
            year: Budget year.
            month: Budget month.

        Raises:
            ValueError: If budget not found or already finalized.
        """
        budget = self.load_budget(year, month)
        if not budget:
            raise ValueError(f"Budget for {year}-{month:02d} not found")

        if budget.is_finalized:
            raise ValueError(f"Budget for {year}-{month:02d} is already finalized")

        # Mark budget as finalized
        budget.is_finalized = True
        self.save_budget(budget)

    # --------------------------------------------------------------------------------------------------------
    # Allocation Updates
    # --------------------------------------------------------------------------------------------------------

    def delete_budget(self, year: int, month: int) -> bool:
        """
        Delete a budget.

        Args:
            year: Budget year.
            month: Budget month.

        Returns:
            True if deleted, False if not found.
        """
        path = self._get_budget_path(year, month)
        if not path.exists():
            return False

        path.unlink()
        return True

    def update_allocation(
            self,
            year: int,
            month: int,
            category: str,
            amount: Decimal | None = None,
            percentage: float | None = None,
    ) -> MonthlyBudget:
        """
        Update a single allocation in a budget.

        Args:
            year: Budget year.
            month: Budget month.
            category: Category to update.
            amount: New fixed amount (sets mode to FIXED).
            percentage: New percentage (sets mode to PERCENTAGE_OF_INCOME).

        Returns:
            Updated MonthlyBudget.

        Raises:
            ValueError: If budget not found, finalized, or category not found.
        """
        budget = self.load_budget(year, month)
        if not budget:
            raise ValueError(f"Budget for {year}-{month:02d} not found")

        if budget.is_finalized:
            raise ValueError(f"Budget for {year}-{month:02d} is finalized and cannot be modified")

        # Find the allocation
        alloc = budget.get_allocation(category)
        if not alloc:
            raise ValueError(f"Category '{category}' not found in budget")

        # Update values
        if amount is not None:
            alloc.mode = AllocationMode.FIXED
            alloc.amount = amount
            alloc.percentage = None

        if percentage is not None:
            alloc.mode = AllocationMode.PERCENTAGE_OF_INCOME
            alloc.percentage = percentage
            alloc.amount = None

        self.save_budget(budget)
        return budget

    def add_category(
            self,
            year: int,
            month: int,
            category: str,
            category_type: str,
            amount: Decimal | None = None,
            percentage: float | None = None,
            transfer_category: str | None = None,
            notes: str | None = None,
    ) -> MonthlyBudget:
        """
        Add a new category allocation to a budget.

        Args:
            year: Budget year.
            month: Budget month.
            category: Category key (e.g., "vacation", "emergency_fund").
            category_type: "expense", "income", or "savings".
            amount: Fixed dollar amount (sets mode to FIXED).
            percentage: Percentage of income (sets mode to PERCENTAGE_OF_INCOME).
            transfer_category: For savings, the TransferCategory value.
            notes: Optional notes about this allocation.

        Returns:
            Updated MonthlyBudget.

        Raises:
            ValueError: If budget not found, finalized, category already exists,
                or invalid parameters.
        """
        budget = self.load_budget(year, month)
        if not budget:
            raise ValueError(f"Budget for {year}-{month:02d} not found")

        if budget.is_finalized:
            raise ValueError(f"Budget for {year}-{month:02d} is finalized and cannot be modified")

        # Check if category already exists
        existing = budget.get_allocation(category)
        if existing:
            raise ValueError(f"Category '{category}' already exists in budget")

        # Validate category_type
        if category_type not in ("expense", "income", "savings"):
            raise ValueError(f"Invalid category_type: {category_type}")

        # Determine mode and validate
        if amount is not None and percentage is not None:
            raise ValueError("Specify either amount or percentage, not both")

        if amount is not None:
            mode = AllocationMode.FIXED
        elif percentage is not None:
            mode = AllocationMode.PERCENTAGE_OF_INCOME
        else:
            raise ValueError("Either amount or percentage must be specified")

        # For savings, set default transfer_category if not provided (they match by design)
        if category_type == "savings" and transfer_category is None:
            transfer_category = category

        # Create allocation
        allocation = BudgetAllocation(
            category=category,
            category_type=category_type,
            mode=mode,
            amount=amount,
            percentage=percentage,
            transfer_category=transfer_category,
            notes=notes,
        )

        budget.allocations.append(allocation)
        self.save_budget(budget)
        return budget

    def remove_category(
            self,
            year: int,
            month: int,
            category: str,
    ) -> MonthlyBudget:
        """
        Remove a category allocation from a budget.

        Args:
            year: Budget year.
            month: Budget month.
            category: Category key to remove.

        Returns:
            Updated MonthlyBudget.

        Raises:
            ValueError: If budget not found, finalized, or category not found.
        """
        budget = self.load_budget(year, month)
        if not budget:
            raise ValueError(f"Budget for {year}-{month:02d} not found")

        if budget.is_finalized:
            raise ValueError(f"Budget for {year}-{month:02d} is finalized and cannot be modified")

        # Find and remove the allocation
        original_count = len(budget.allocations)
        budget.allocations = [a for a in budget.allocations if a.category != category]

        if len(budget.allocations) == original_count:
            raise ValueError(f"Category '{category}' not found in budget")

        self.save_budget(budget)
        return budget
