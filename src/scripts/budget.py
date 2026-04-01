#!/usr/bin/env python3
# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                                   Scripts - Budget                                                   #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Budget management CLI for personal finance.

This script provides commands for creating, viewing, and managing monthly budgets,
including comparison against actual spending and PDF export.

Zero-Based Budgeting Philosophy:
  Income = Expenses + Savings
  Each month starts fresh - no rollover between months
  When Expenses > Income, savings becomes negative (dissaving)

Savings Tracking:
  Savings are tracked via manually tagged transfers (TransferCategory).
  To count toward savings, tag transfers as: savings_emergency, savings_home,
  savings_vacation, savings_vehicle, savings_general, or investment.

Usage
-----
    # View budget vs actuals
    pf budget                          # Current month
    pf budget --monthly 2026-01        # Specific month

    # Create budgets (interactive by default)
    pf budget create                   # Interactive: asks for each category
    pf budget create --defaults        # Use defaults from budgets.yaml
    pf budget create --template conservative
    pf budget create --copy-from 2025-12

    # Edit allocations
    pf budget set dining 500           # Fixed amount
    pf budget set dining 10%           # Percentage of income

    # Other commands
    pf budget list                     # List all budgets
    pf budget finalize --monthly 2025-12  # Finalize and lock budget
    pf budget explain                  # Explain budgeting philosophy
    pf budget explain savings          # Explain how savings are tracked

    # Export
    pf budget export --monthly 2026-01 --pdf
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid5

# Project root configuration
SCRIPT_PATH = Path(__file__).resolve()
PROJECT_ROOT = SCRIPT_PATH.parents[2]
SRC_DIR = PROJECT_ROOT / "src"
sys.path.insert(0, str(SRC_DIR))

from finance.models.budget import AllocationMode, BudgetComparison
from finance.services.budget import BudgetService
from finance.services.reports import StatementGenerator
from utils.ui import BACK, Console, fmt_money, fmt_pct, truncate_path, progress_bar

# %% 2. Constants --------------------------------------------------------------------------------------------
NAMESPACE_ACCOUNTS = UUID("12345678-1234-5678-1234-567812345678")

DATA_DIR = PROJECT_ROOT / "data"
CONFIG_DIR = SRC_DIR / "config"

JOURNAL_FILE = DATA_DIR / "enriched" / "journal_transactions.json"
HOLDINGS_FILE = DATA_DIR / "enriched" / "holdings.json"
BUDGETS_DIR = DATA_DIR / "budgets"
PDF_OUTPUT_DIR = PROJECT_ROOT / "statements" / "reports"

ZERO = Decimal("0")

# Console instance
console = Console()


# %% 3. Data Loading -----------------------------------------------------------------------------------------
def load_journal_transactions() -> list[dict]:
    """Load journal transactions from JSON file."""
    if not JOURNAL_FILE.exists():
        return []

    with open(JOURNAL_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, dict):
        return data.get("journal_transactions", [])
    return data


def build_accounts_from_journal(journal_transactions: list[dict]) -> dict:
    """Build account registry from journal transaction data."""
    accounts = {}
    seen_ids: set[str] = set()

    def format_account_name(key: str) -> str:
        if not key or key.startswith("unknown_"):
            return "Unknown Account"
        if key.startswith("equity_"):
            key = key[7:]
        words = key.replace("_", " ").split()
        formatted = []
        for word in words:
            if word.lower() in ["anz", "nab", "cba", "ing", "hsbc", "hecs"]:
                formatted.append(word.upper())
            else:
                formatted.append(word.capitalize())
        return " ".join(formatted)

    for journal_txn in journal_transactions:
        for entry in journal_txn.get("entries", []):
            account_id = entry.get("account_id", "")
            account_key = entry.get("account_key", "")
            account_classification = entry.get("account_classification", "asset")

            if account_id and account_id not in seen_ids:
                seen_ids.add(account_id)

                acc_obj = type("Account", (), {})()
                acc_obj.id = UUID(account_id) if isinstance(account_id, str) else account_id
                acc_obj.key = account_key
                acc_obj.name = format_account_name(account_key)
                acc_obj.account_type = type("AccountType", (), {"value": account_classification})()
                acc_obj.sub_type = ""

                accounts[account_key] = acc_obj

    return accounts


def create_budget_service() -> BudgetService:
    """Create a BudgetService with statement generator."""
    journal_transactions = load_journal_transactions()
    accounts = build_accounts_from_journal(journal_transactions)

    generator = None
    if journal_transactions:
        generator = StatementGenerator(
            accounts=accounts,
            journal_transactions=journal_transactions,
        )

    return BudgetService(
        budgets_dir=BUDGETS_DIR,
        config_dir=CONFIG_DIR,
        statement_generator=generator,
    )


# %% 4. Date Parsing -----------------------------------------------------------------------------------------
def parse_month(month_str: str) -> tuple[int, int]:
    """Parse month string in YYYY-MM format. Returns (year, month)."""
    parts = month_str.split("-")
    if len(parts) != 2:
        raise ValueError(f"Invalid month format: {month_str}. Use YYYY-MM.")
    return int(parts[0]), int(parts[1])


def get_current_month() -> tuple[int, int]:
    """Get current year and month."""
    today = date.today()
    return today.year, today.month


# %% 5. Display Functions ------------------------------------------------------------------------------------
def format_category_name(category: str) -> str:
    """Format category key as readable name."""
    return category.replace("_", " ").title()


def display_comparison(comparison: BudgetComparison) -> None:
    """Display budget vs actual comparison."""
    budget = comparison.budget
    period_str = f"{budget.year}-{budget.month:02d}"

    # Header
    console.header("Budget Report", period_str)

    # Progress through month
    progress_pct = comparison.month_progress_pct
    console.tree_start(f"Month Progress ({comparison.days_elapsed}/{comparison.days_in_month} days)")
    console.tree_item(progress_bar(comparison.days_elapsed, comparison.days_in_month, width=40))
    console.tree_end()

    # Summary
    console.summary_box("Summary", [
        ("Income (Budgeted):", fmt_money(comparison.total_income_budgeted)),
        ("Income (Actual):", fmt_money(comparison.total_income_actual)),
        ("Expenses (Budgeted):", fmt_money(comparison.total_expenses_budgeted)),
        ("Expenses (Actual):", fmt_money(comparison.total_expenses_actual)),
        ("Savings (Budgeted):", fmt_money(comparison.total_savings_budgeted)),
        ("Savings (Actual):", fmt_money(comparison.total_savings_actual)),
        ("Net (Actual):", fmt_money(comparison.net_actual)),
    ])

    # Income breakdown
    if comparison.income_comparisons:
        console.tree_start("Income")
        console.blank()

        label_width = 25
        amount_width = 12

        console.tree_item(
            f"{'Category':<{label_width}} {'Budget':>{amount_width}} {'Actual':>{amount_width}} {'Variance':>{amount_width}}"
        )
        console.tree_item("-" * (label_width + amount_width * 3 + 3))

        for comp in comparison.income_comparisons:
            name = format_category_name(comp.category)
            budgeted = fmt_money(comp.budgeted, width=amount_width)
            actual = fmt_money(comp.actual, width=amount_width)

            # Variance: positive is good for income (earned more)
            var_str = fmt_money(comp.variance, width=amount_width)
            if comp.variance > ZERO:
                var_str = f"+{var_str.strip()}"

            console.tree_item(f"{name:<{label_width}} {budgeted} {actual} {var_str:>{amount_width}}")

        console.tree_end()

    # Expense breakdown
    if comparison.expense_comparisons:
        console.tree_start("Expenses")
        console.blank()

        label_width = 25
        amount_width = 12

        console.tree_item(
            f"{'Category':<{label_width}} {'Budget':>{amount_width}} {'Actual':>{amount_width}} {'Variance':>{amount_width}}"
        )
        console.tree_item("-" * (label_width + amount_width * 3 + 3))

        for comp in comparison.expense_comparisons:
            name = format_category_name(comp.category)

            budgeted = fmt_money(comp.budgeted, width=amount_width)
            actual = fmt_money(comp.actual, width=amount_width)

            # Variance: positive is good for expenses (spent less)
            var_str = fmt_money(comp.variance, width=amount_width)
            if comp.variance > ZERO:
                var_str = f"+{var_str.strip()}"
            elif comp.variance < ZERO:
                var_str = f"-{fmt_money(abs(comp.variance), width=amount_width - 1).strip()}"

            console.tree_item(
                f"{name:<{label_width}} {budgeted} {actual} {var_str:>{amount_width}}"
            )

        console.tree_end()

    # Savings breakdown
    if comparison.savings_comparisons:
        console.tree_start("Savings")
        console.blank()

        label_width = 25
        amount_width = 12

        console.tree_item(
            f"{'Category':<{label_width}} {'Budget':>{amount_width}} {'Actual':>{amount_width}} {'Variance':>{amount_width}}"
        )
        console.tree_item("-" * (label_width + amount_width * 3 + 3))

        for comp in comparison.savings_comparisons:
            name = format_category_name(comp.category)

            budgeted = fmt_money(comp.budgeted, width=amount_width)
            actual = fmt_money(comp.actual, width=amount_width)

            # Variance: negative means saved more than budget (good for savings)
            var_str = fmt_money(comp.variance, width=amount_width)
            if comp.variance < ZERO:
                # Saved more than budgeted - show as positive
                var_str = f"+{fmt_money(abs(comp.variance), width=amount_width - 1).strip()}"
            elif comp.variance > ZERO:
                # Saved less than budgeted - show as negative
                var_str = f"-{fmt_money(comp.variance, width=amount_width - 1).strip()}"

            console.tree_item(
                f"{name:<{label_width}} {budgeted} {actual} {var_str:>{amount_width}}"
            )

        console.tree_end()

    # Budget Balance (zero-based budgeting check)
    console.tree_start("Budget Balance")
    console.blank()

    label_width = 25
    amount_width = 15

    console.tree_item(f"{'Income Budgeted:':<{label_width}} {fmt_money(comparison.total_income_budgeted):>{amount_width}}")
    console.tree_item(f"{'Expenses Budgeted:':<{label_width}} {fmt_money(comparison.total_expenses_budgeted):>{amount_width}}")
    console.tree_item(f"{'Savings Budgeted:':<{label_width}} {fmt_money(comparison.total_savings_budgeted):>{amount_width}}")
    console.tree_item("-" * (label_width + amount_width + 1))

    unallocated = comparison.unallocated
    unallocated_str = fmt_money(unallocated)
    if unallocated == ZERO:
        console.tree_item(f"{'Unallocated:':<{label_width}} {unallocated_str:>{amount_width}} \u2713")
    elif unallocated > ZERO:
        console.tree_item(f"{'Unallocated:':<{label_width}} {unallocated_str:>{amount_width}} (surplus)")
    else:
        console.tree_item(f"{'Unallocated:':<{label_width}} {unallocated_str:>{amount_width}} (over-allocated)")

    console.tree_end()

    # Status and next steps
    if budget.is_finalized:
        console.info("This budget is finalized")
    else:
        console.hint("Next steps:")
        console.next_step("pf budget export --pdf", "Export budget report as PDF")
        console.next_step("pf budget finalize", "Finalize this month")


def display_budget_list(budgets: list[tuple[int, int, bool]]) -> None:
    """Display list of budgets."""
    console.header("Personal Finance", "Budget List")

    if not budgets:
        console.pending("No budgets found")
        console.text("Create your first budget with: pf budget create")
        return

    console.tree_start(f"Found {len(budgets)} budgets")
    console.blank()

    for year, month, is_finalized in budgets:
        status = "Finalized" if is_finalized else "Active"
        console.tree_item(f"{year}-{month:02d}  [{status}]")

    console.tree_end()


# %% 6. Commands ---------------------------------------------------------------------------------------------
def cmd_view(year: int, month: int) -> None:
    """View budget vs actuals for a month."""
    console.header("Personal Finance", "Budget Comparison")

    service = create_budget_service()

    # Load or show message if not found
    budget = service.load_budget(year, month)
    if not budget:
        console.warning(f"No budget found for {year}-{month:02d}")
        console.text(f"Create one with: pf budget create --monthly {year}-{month:02d}")
        return

    # Generate comparison
    console.tree_start("Generating Comparison")
    comparison = service.get_comparison(year, month)
    if not comparison:
        console.tree_item("Failed to generate comparison")
        console.tree_end()
        return
    console.tree_item("Comparison generated")
    console.tree_end()

    # Display
    display_comparison(comparison)


def prompt_amount(label: str, default: Decimal = ZERO, allow_back: bool = False) -> Decimal | str:
    """Prompt for a dollar amount. Returns BACK sentinel if back is selected."""
    default_str = f"{default:.2f}" if default != ZERO else "0"
    response = console.prompt_text(label, default=default_str, allow_back=allow_back)
    if response == BACK:
        return BACK
    try:
        return Decimal(response.replace(",", "").replace("$", ""))
    except (ValueError, ArithmeticError):
        console.warning(f"Invalid amount '{response}', using {default}")
        return default


def cmd_create_interactive(year: int, month: int) -> None:
    """Create a budget interactively by asking for each allocation."""
    from finance.models.budget import AllocationMode, BudgetAllocation, MonthlyBudget
    from finance.services.budget import (
        INCOME_CATEGORIES, EXPENSE_CATEGORIES, SAVINGS_CATEGORIES, SAVINGS_TRANSFER_MAP
    )

    console.header("Personal Finance", f"Create Budget {year}-{month:02d}")

    service = create_budget_service()

    # Check if budget already exists
    existing = service.load_budget(year, month)
    if existing:
        console.warning(f"Budget for {year}-{month:02d} already exists")
        if not console.prompt_yes_no("Delete and recreate?", default=False):
            console.info("Cancelled")
            return
        service.delete_budget(year, month)

    console.text("")
    console.text("Zero-based budgeting: Income = Expenses + Savings")
    console.text("Enter amounts for each category. Press Enter for $0. Type 'back' to go back.")
    console.text("")

    # Flatten all categories into a single list with phase tags
    all_categories = (
        [(c, "income") for c in INCOME_CATEGORIES]
        + [(c, "expense") for c in EXPENSE_CATEGORIES]
        + [(c, "savings") for c in SAVINGS_CATEGORIES]
    )

    # Track amounts per entry (parallel to all_categories)
    amounts: list[Decimal] = [ZERO] * len(all_categories)

    # Phase boundaries for section headers
    income_end = len(INCOME_CATEGORIES)
    expense_end = income_end + len(EXPENSE_CATEGORIES)

    current_phase = None
    idx = 0
    while idx < len(all_categories):
        category, phase = all_categories[idx]

        # Print section headers when entering a new phase
        if phase != current_phase:
            if current_phase is not None:
                console.tree_end()
                # Print phase totals for the phase we're leaving
                if current_phase == "income":
                    total_income = sum(amounts[:income_end])
                    console.text(f"\n  Total Expected Income: {fmt_money(total_income)}")
                    console.text("")
                elif current_phase == "expense":
                    total_income = sum(amounts[:income_end])
                    total_expenses = sum(amounts[income_end:expense_end])
                    console.text(f"\n  Total Expenses: {fmt_money(total_expenses)}")
                    console.text(f"  Remaining for Savings: {fmt_money(total_income - total_expenses)}")
                    console.text("")
            current_phase = phase
            console.tree_start(phase.title() if phase != "expense" else "Expenses")
            console.blank()

        # Show remaining for expense/savings phases
        total_income = sum(amounts[:income_end])
        if phase == "expense":
            total_expenses = sum(amounts[income_end:expense_end])
            console.text(f"  Remaining to allocate: {fmt_money(total_income - total_expenses)}")
        elif phase == "savings":
            total_expenses = sum(amounts[income_end:expense_end])
            total_savings = sum(amounts[expense_end:])
            console.text(f"  Remaining to allocate: {fmt_money(total_income - total_expenses - total_savings)}")

        name = format_category_name(category)
        result = prompt_amount(f"{name}", default=ZERO, allow_back=(idx > 0))

        if result == BACK:
            # If we're at the first item of a new phase, go back to the previous phase
            idx -= 1
            prev_phase = all_categories[idx][1]
            if prev_phase != phase:
                # Re-entering previous phase — close current section header
                console.tree_end()
                current_phase = None  # force re-print of section header
            continue

        amounts[idx] = result
        idx += 1

    # Close the last section
    if current_phase is not None:
        console.tree_end()
        if current_phase == "savings":
            total_savings = sum(amounts[expense_end:])
            console.text(f"\n  Total Savings: {fmt_money(total_savings)}")
            console.text("")

    # Compute final totals
    total_income = sum(amounts[:income_end])
    total_expenses = sum(amounts[income_end:expense_end])
    total_savings = sum(amounts[expense_end:])

    # Build allocations
    allocations: list[BudgetAllocation] = []
    for i, (category, phase) in enumerate(all_categories):
        amount = amounts[i]
        if phase == "savings":
            transfer_category = SAVINGS_TRANSFER_MAP.get(category)
            allocations.append(BudgetAllocation(
                category=category,
                category_type="savings",
                mode=AllocationMode.FIXED,
                amount=amount,
                transfer_category=transfer_category,
            ))
        else:
            allocations.append(BudgetAllocation(
                category=category,
                category_type=phase,
                mode=AllocationMode.FIXED,
                amount=amount,
            ))

    # ---- SUMMARY ----
    console.divider()
    console.tree_start("Budget Summary")
    console.blank()

    label_width = 25
    amount_width = 15

    console.tree_item(f"{'Total Income:':<{label_width}} {fmt_money(total_income):>{amount_width}}")
    console.tree_item(f"{'Total Expenses:':<{label_width}} {fmt_money(total_expenses):>{amount_width}}")
    console.tree_item(f"{'Total Savings:':<{label_width}} {fmt_money(total_savings):>{amount_width}}")
    console.tree_item("-" * (label_width + amount_width + 1))

    unallocated = total_income - total_expenses - total_savings
    if unallocated == ZERO:
        console.tree_item(f"{'Unallocated:':<{label_width}} {fmt_money(unallocated):>{amount_width}} ✓ Balanced")
    elif unallocated > ZERO:
        console.tree_item(f"{'Unallocated:':<{label_width}} {fmt_money(unallocated):>{amount_width}} (surplus)")
        console.warning("You have unallocated income. Consider adding to savings.")
    else:
        console.tree_item(f"{'Unallocated:':<{label_width}} {fmt_money(unallocated):>{amount_width}} (over-allocated)")
        console.warning("You've allocated more than your income (dissaving).")

    console.tree_end()
    console.text("")

    # ---- CONFIRM ----
    if not console.prompt_yes_no("Create this budget?", default=True):
        console.info("Cancelled")
        return

    # Create the budget
    try:
        budget = MonthlyBudget(
            year=year,
            month=month,
            allocations=allocations,
        )
        service.save_budget(budget)
        console.success(f"Budget created for {year}-{month:02d}")
        console.hint("Next steps:")
        console.next_step("pf budget", "View budget vs actuals")
        console.next_step("pf budget export --pdf", "Export as PDF")
    except Exception as e:
        console.error(f"Failed to create budget: {e}")


def cmd_create(year: int, month: int, template: str | None = None, copy_from: str | None = None,
               use_defaults: bool = False) -> None:
    """Create a new budget."""
    # If no template or copy_from specified and not using defaults, use interactive mode
    if template is None and copy_from is None and not use_defaults:
        cmd_create_interactive(year, month)
        return

    console.header("Personal Finance", "Create Budget")

    service = create_budget_service()

    # Parse copy_from if provided
    copy_from_tuple = None
    if copy_from:
        try:
            copy_from_tuple = parse_month(copy_from)
        except ValueError as e:
            console.error(str(e))
            return

    try:
        console.tree_start(f"Creating Budget for {year}-{month:02d}")

        if copy_from_tuple:
            console.tree_item(f"Copying from {copy_from}")
        elif template:
            console.tree_item(f"Using template: {template}")
        else:
            console.tree_item("Using default allocations")

        budget = service.create_budget(year, month, template=template, copy_from=copy_from_tuple)

        console.tree_item(f"Created with {len(budget.allocations)} allocations")
        console.tree_end()

        console.success(f"Budget created for {year}-{month:02d}")
        console.hint("View it with: pf budget")

    except ValueError as e:
        console.tree_end()
        console.error(str(e))


def cmd_set(
        year: int,
        month: int,
        category: str,
        value: str | None = None,
) -> None:
    """Update a budget allocation."""
    console.header("Personal Finance", "Update Allocation")

    service = create_budget_service()

    # Parse value if provided
    amount = None
    percentage = None

    if value:
        if value.endswith("%"):
            try:
                percentage = float(value[:-1])
            except ValueError:
                console.error(f"Invalid percentage: {value}")
                return
        else:
            try:
                amount = Decimal(value)
            except ValueError:
                console.error(f"Invalid amount: {value}")
                return

    try:
        budget = service.update_allocation(
            year, month, category,
            amount=amount,
            percentage=percentage,
        )

        alloc = budget.get_allocation(category)
        if alloc:
            console.success(f"Updated {format_category_name(category)}")
            if alloc.mode == AllocationMode.FIXED:
                console.text(f"  Mode: Fixed amount")
                console.text(f"  Amount: {fmt_money(alloc.amount)}")
            else:
                console.text(f"  Mode: {alloc.percentage}% of income")

    except ValueError as e:
        console.error(str(e))


def cmd_add(
        year: int,
        month: int,
        category: str,
        category_type: str,
        value: str | None = None,
) -> None:
    """Add a new category to the budget."""
    console.header("Personal Finance", "Add Category")

    service = create_budget_service()

    # Parse value
    amount = None
    percentage = None

    if value:
        if value.endswith("%"):
            try:
                percentage = float(value[:-1])
            except ValueError:
                console.error(f"Invalid percentage: {value}")
                return
        else:
            try:
                amount = Decimal(value)
            except ValueError:
                console.error(f"Invalid amount: {value}")
                return
    else:
        console.error("Amount or percentage must be specified")
        return

    # For savings, get the transfer_category from the map
    transfer_category = None
    if category_type == "savings":
        from finance.services.budget import SAVINGS_TRANSFER_MAP
        transfer_category = SAVINGS_TRANSFER_MAP.get(category)

    try:
        budget = service.add_category(
            year, month, category,
            category_type=category_type,
            amount=amount,
            percentage=percentage,
            transfer_category=transfer_category,
        )

        alloc = budget.get_allocation(category)
        if alloc:
            console.success(f"Added {format_category_name(category)} ({category_type})")
            if alloc.mode == AllocationMode.FIXED:
                console.text(f"  Mode: Fixed amount")
                console.text(f"  Amount: {fmt_money(alloc.amount)}")
            else:
                console.text(f"  Mode: {alloc.percentage}% of income")
            if alloc.transfer_category:
                console.text(f"  Transfer Category: {alloc.transfer_category}")

    except ValueError as e:
        console.error(str(e))


def cmd_remove(year: int, month: int, category: str) -> None:
    """Remove a category from the budget."""
    console.header("Personal Finance", "Remove Category")

    service = create_budget_service()

    try:
        service.remove_category(year, month, category)
        console.success(f"Removed {format_category_name(category)}")

    except ValueError as e:
        console.error(str(e))


def cmd_list() -> None:
    """List all budgets."""
    service = create_budget_service()
    budgets = service.list_budgets()
    display_budget_list(budgets)


def cmd_finalize(year: int, month: int) -> None:
    """Finalize a month's budget."""
    console.header("Personal Finance", "Finalize Budget")

    service = create_budget_service()

    try:
        console.tree_start(f"Finalizing {year}-{month:02d}")

        service.finalize_month(year, month)

        console.tree_item("Budget finalized and locked")
        console.tree_end()
        console.success(f"Budget for {year}-{month:02d} has been finalized")

    except ValueError as e:
        console.tree_end()
        console.error(str(e))


def cmd_delete(year: int, month: int) -> None:
    """Delete a budget."""
    console.header("Personal Finance", "Delete Budget")

    service = create_budget_service()

    budget = service.load_budget(year, month)
    if not budget:
        console.warning(f"No budget found for {year}-{month:02d}")
        return

    if budget.is_finalized:
        console.warning(f"Budget for {year}-{month:02d} is finalized")
        if not console.prompt_yes_no("Delete anyway?", default=False):
            console.info("Cancelled")
            return

    deleted = service.delete_budget(year, month)
    if deleted:
        console.success(f"Deleted budget for {year}-{month:02d}")
    else:
        console.error(f"Failed to delete budget for {year}-{month:02d}")


def cmd_explain(topic: str | None = None) -> None:
    """Explain budgeting philosophy and how things work."""
    console.header("Personal Finance", "Budget Explained")

    if topic is None or topic == "":
        # General explanation
        console.tree_start("Zero-Based Budgeting Philosophy")
        console.blank()
        console.tree_item("Income = Expenses + Savings")
        console.tree_item("")
        console.tree_item("Every dollar of income is allocated to either expenses or savings.")
        console.tree_item("When your budget balances: Unallocated = $0.00")
        console.tree_item("")
        console.tree_item("Key principles:")
        console.tree_item("  - Each month starts fresh (no rollover)")
        console.tree_item("  - Budget is a planning tool, not an accumulation system")
        console.tree_item("  - Expenses > Income means negative savings (dissaving)")
        console.tree_end()

        console.tree_start("Handling Negative Savings (Dissaving)")
        console.blank()
        console.tree_item("When Expenses > Income, savings becomes negative:")
        console.tree_item("")
        console.tree_item("  Implied Savings = Income - Expenses")
        console.tree_item("  Example: Income $1000, Expenses $2000")
        console.tree_item("           Implied Savings = -$1000 (dissaving)")
        console.tree_item("")
        console.tree_item("This correctly represents drawing down savings to cover")
        console.tree_item("the shortfall.")
        console.tree_end()

        console.hint("Learn more: pf budget explain savings")

    elif topic == "savings":
        console.tree_start("How Savings Are Tracked")
        console.blank()
        console.tree_item("Savings = manually tagged transfers from bank to savings/investment")
        console.tree_item("")
        console.tree_item("TransferCategory values that count as savings:")
        console.tree_item("  savings_emergency  -> Budget: Emergency Fund")
        console.tree_item("  savings_home       -> Budget: Home Deposit")
        console.tree_item("  savings_vacation   -> Budget: Vacation")
        console.tree_item("  savings_vehicle    -> Budget: Vehicle")
        console.tree_item("  savings_general    -> Budget: General Savings")
        console.tree_item("  investment         -> Budget: Investments")
        console.tree_item("")
        console.tree_item("Workflow:")
        console.tree_item("  1. Transfer money from Everyday to savings/investment account")
        console.tree_item("  2. Run 'pf enrich' - transfer may be auto-tagged or need review")
        console.tree_item("  3. Manually tag the transfer with one of the above categories")
        console.tree_item("  4. Tagged transfers appear in budget savings actuals")
        console.tree_item("")
        console.tree_item("Why manual tagging?")
        console.tree_item("  - Not all transfers are savings (some are just moving money)")
        console.tree_item("  - You decide what counts toward your savings goals")
        console.tree_item("  - Capital contributions (equity) are not savings")
        console.tree_end()

    elif topic == "categories":
        console.tree_start("Budget Categories")
        console.blank()
        console.tree_item("INCOME (from IncomeCategory):")
        console.tree_item("  salary, investment_return, tax_refund, cashback,")
        console.tree_item("  gift_received, other")
        console.tree_item("")
        console.tree_item("EXPENSES (from ExpenseCategory):")
        console.tree_item("  housing, utilities, groceries, transport, health, pet,")
        console.tree_item("  dining, leisure, holidays, shopping, bless, other")
        console.tree_item("")
        console.tree_item("SAVINGS (from TransferCategory, subset):")
        console.tree_item("  emergency_fund, home_deposit, investments,")
        console.tree_item("  vacation, vehicle, general")
        console.tree_end()

    else:
        console.warning(f"Unknown topic: {topic}")
        console.text("Available topics: savings, categories")


def cmd_export(year: int, month: int, pdf: bool = False) -> None:
    """Export budget comparison."""
    console.header("Personal Finance", "Export Budget")

    service = create_budget_service()

    comparison = service.get_comparison(year, month)
    if not comparison:
        console.error(f"No budget found for {year}-{month:02d}")
        return

    if pdf:
        console.tree_start("Generating PDF Report")
        try:
            from finance.exporters.pdf import PDFExporter

            PDF_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            exporter = PDFExporter(output_dir=PDF_OUTPUT_DIR)

            pdf_bytes = exporter.generate_budget_comparison(comparison)
            pdf_filename = f"budget_{year}_{month:02d}.pdf"
            pdf_path = exporter.save(pdf_bytes, pdf_filename)

            console.tree_item("PDF generated")
            console.tree_end()
            console.success(f"PDF saved to: {truncate_path(pdf_path, 55)}")

        except ImportError as e:
            console.tree_item("PDF generation failed")
            console.tree_end()
            console.warning(f"Missing dependency: {e}")
            console.text("Install with: pip install 'personal-finance[reports]'")
        except AttributeError:
            console.tree_item("PDF generation not yet implemented")
            console.tree_end()
            console.warning("Budget PDF export coming soon")
    else:
        # JSON export
        output_path = BUDGETS_DIR / f"comparison_{year}_{month:02d}.json"
        console.tree_start("Exporting JSON")

        data = {
            "budget_year": year,
            "budget_month": month,
            "period_start": comparison.period_start.isoformat(),
            "period_end": comparison.period_end.isoformat(),
            "total_income_budgeted": str(comparison.total_income_budgeted),
            "total_income_actual": str(comparison.total_income_actual),
            "total_expenses_budgeted": str(comparison.total_expenses_budgeted),
            "total_expenses_actual": str(comparison.total_expenses_actual),
            "income_comparisons": [
                {
                    "category": c.category,
                    "budgeted": str(c.budgeted),
                    "actual": str(c.actual),
                    "variance": str(c.variance),
                }
                for c in comparison.income_comparisons
            ],
            "expense_comparisons": [
                {
                    "category": c.category,
                    "budgeted": str(c.budgeted),
                    "actual": str(c.actual),
                    "variance": str(c.variance),
                }
                for c in comparison.expense_comparisons
            ],
            "generated_at": comparison.generated_at.isoformat(),
        }

        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        console.tree_item("JSON exported")
        console.tree_end()
        console.success(f"Saved to: {truncate_path(output_path, 55)}")


# %% 7. Main -------------------------------------------------------------------------------------------------
def parse_arguments() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Manage monthly budgets and compare against actual spending.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  pf budget                          View current month
  pf budget --monthly 2026-01        View specific month
  pf budget create                   Interactive budget creation
  pf budget create --defaults        Use defaults from budgets.yaml
  pf budget create --template conservative
  pf budget create --copy-from 2025-12
  pf budget set dining 500           Set fixed amount
  pf budget set dining 10%           Set percentage of income
  pf budget add vacation --type savings --amount 200
  pf budget add gifts --type expense --amount 100
  pf budget remove vacation          Remove a category
  pf budget list                     List all budgets
  pf budget finalize                 Finalize current month
  pf budget explain                  Learn about zero-based budgeting
  pf budget explain savings          Learn how savings are tracked
  pf budget export --pdf             Export to PDF
"""
    )

    subparsers = parser.add_subparsers(dest="command")

    # Create command
    create_parser = subparsers.add_parser("create", help="Create a new budget")
    create_parser.add_argument("--monthly", type=str, help="Month (YYYY-MM)")
    create_parser.add_argument("--template", type=str, help="Template name (conservative, balanced, generous)")
    create_parser.add_argument("--copy-from", type=str, help="Copy from month (YYYY-MM)")
    create_parser.add_argument("--defaults", action="store_true", help="Use defaults instead of interactive mode")

    # Set command
    set_parser = subparsers.add_parser("set", help="Update an allocation")
    set_parser.add_argument("category", type=str, help="Category to update")
    set_parser.add_argument("value", type=str, nargs="?", help="Amount (e.g., 500) or percentage (e.g., 10%)")
    set_parser.add_argument("--monthly", type=str, help="Month (YYYY-MM)")

    # Add command
    add_parser = subparsers.add_parser("add", help="Add a new category")
    add_parser.add_argument("category", type=str, help="Category key (e.g., vacation, gifts)")
    add_parser.add_argument("--type", type=str, required=True, dest="category_type",
                           choices=["expense", "income", "savings"],
                           help="Category type (expense, income, or savings)")
    add_parser.add_argument("--amount", type=str, help="Fixed amount (e.g., 500)")
    add_parser.add_argument("--pct", type=str, help="Percentage of income (e.g., 10)")
    add_parser.add_argument("--monthly", type=str, help="Month (YYYY-MM)")

    # Remove command
    remove_parser = subparsers.add_parser("remove", help="Remove a category")
    remove_parser.add_argument("category", type=str, help="Category to remove")
    remove_parser.add_argument("--monthly", type=str, help="Month (YYYY-MM)")

    # List command
    subparsers.add_parser("list", help="List all budgets")

    # Delete command
    delete_parser = subparsers.add_parser("delete", help="Delete a budget")
    delete_parser.add_argument("--monthly", type=str, help="Month (YYYY-MM)")

    # Finalize command
    finalize_parser = subparsers.add_parser("finalize", help="Finalize a month")
    finalize_parser.add_argument("--monthly", type=str, help="Month (YYYY-MM)")

    # Export command
    export_parser = subparsers.add_parser("export", help="Export budget comparison")
    export_parser.add_argument("--monthly", type=str, help="Month (YYYY-MM)")
    export_parser.add_argument("--pdf", action="store_true", help="Export to PDF")

    # Explain command
    explain_parser = subparsers.add_parser("explain", help="Explain budgeting philosophy")
    explain_parser.add_argument("topic", type=str, nargs="?", help="Topic to explain (savings)")

    # Show command (alias for view)
    show_parser = subparsers.add_parser("show", help="Show budget details")
    show_parser.add_argument("--monthly", type=str, help="Month (YYYY-MM)")

    # Global options for default view
    parser.add_argument("--monthly", type=str, help="Month (YYYY-MM)")
    parser.add_argument("--quiet", "-q", action="store_true", help="Minimal output")
    parser.add_argument("--verbose", "-v", action="store_true", help="Verbose output")

    return parser.parse_args()


def main() -> None:
    """Main entry point."""
    args = parse_arguments()

    global console
    console = Console(quiet=getattr(args, 'quiet', False), verbose=getattr(args, 'verbose', False))

    # Get year/month from args or use current
    year, month = get_current_month()
    monthly_arg = getattr(args, 'monthly', None)
    if monthly_arg:
        try:
            year, month = parse_month(monthly_arg)
        except ValueError as e:
            console.error(str(e))
            sys.exit(1)

    try:
        if args.command == "create":
            cmd_create(year, month, template=args.template, copy_from=getattr(args, 'copy_from', None),
                       use_defaults=getattr(args, 'defaults', False))

        elif args.command == "set":
            cmd_set(year, month, args.category, args.value)

        elif args.command == "add":
            # Determine the value from --amount or --pct
            value = None
            if getattr(args, 'amount', None):
                value = args.amount
            elif getattr(args, 'pct', None):
                value = f"{args.pct}%"

            cmd_add(
                year, month, args.category,
                category_type=args.category_type,
                value=value,
            )

        elif args.command == "remove":
            cmd_remove(year, month, args.category)

        elif args.command == "list":
            cmd_list()

        elif args.command == "delete":
            cmd_delete(year, month)

        elif args.command == "finalize":
            cmd_finalize(year, month)

        elif args.command == "export":
            cmd_export(year, month, pdf=args.pdf)

        elif args.command == "explain":
            cmd_explain(getattr(args, 'topic', None))

        elif args.command == "show":
            cmd_view(year, month)

        else:
            # Default: view comparison
            cmd_view(year, month)

    except FileNotFoundError as e:
        console.error(str(e))
        sys.exit(1)
    except ValueError as e:
        console.error(str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
