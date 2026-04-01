#!/usr/bin/env python3
# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                                   Scripts - Reports                                                  #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Generate financial statements from journal transactions.

This script generates Balance Sheets, Income Statements, and Investment Reports
from journal entries, using proper double-entry accounting principles.

Usage
-----
    # Balance Sheet
    pf report balance                   # As of today
    pf report balance --as-of 2024-12-31

    # Income Statement
    pf report income                    # Current month
    pf report income --monthly 2024-01
    pf report income --yearly 2024
    pf report income --start 2024-01-01 --end 2024-06-30

    # Investment Report
    pf report investments               # Portfolio with live prices
    pf report investments --as-of 2026-02-28

    # Options
    pf report balance --validate        # Validate journal entries first
    pf report income --include-gifts    # Include gifts in operating income

Data Pipeline
-------------
    1. PDF Statement  →  TransactionRaw   (pf import)
    2. TransactionRaw →  Transaction      (pf enrich)
    3. Transaction    →  Journal Entry    (pf journal)
    4. Journal Entry  →  Statements       (this script)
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

import yaml

# Project root configuration
SCRIPT_PATH = Path(__file__).resolve()
PROJECT_ROOT = SCRIPT_PATH.parents[2]
SRC_DIR = PROJECT_ROOT / "src"
sys.path.insert(0, str(SRC_DIR))

from finance.services.reports import (
    BalanceSheet,
    IncomeStatement,
    StatementGenerator,
    balance_sheet_to_dict,
    income_statement_to_dict,
)
from finance.exporters.pdf import PDFExporter
from utils.dates import working_month_range
from utils.ui import Console, fmt_money, fmt_count, fmt_pct, truncate_path

# Try to import price provider (optional dependency)
try:
    from finance.services.price_provider import YahooFinancePriceProvider
    PRICE_PROVIDER_AVAILABLE = True
except ImportError:
    PRICE_PROVIDER_AVAILABLE = False

# %% 2. Constants --------------------------------------------------------------------------------------------
NAMESPACE_ACCOUNTS = UUID("12345678-1234-5678-1234-567812345678")

DATA_DIR = PROJECT_ROOT / "data"
CONFIG_DIR = SRC_DIR / "config"

JOURNAL_FILE = DATA_DIR / "enriched" / "journal_transactions.json"
HOLDINGS_FILE = DATA_DIR / "enriched" / "holdings.json"
MANUAL_TRANSACTIONS_FILE = DATA_DIR / "enriched" / "manual_transactions.json"
ACCOUNTS_FILE = CONFIG_DIR / "accounts.yaml"
OUTPUT_DIR = DATA_DIR / "statements"
PDF_OUTPUT_DIR = PROJECT_ROOT / "statements" / "reports"

ZERO = Decimal("0")

# Console instance
console = Console()


# %% 3. Data Loading -----------------------------------------------------------------------------------------
def load_journal_transactions() -> list[dict]:
    """Load journal transactions from JSON file."""
    if not JOURNAL_FILE.exists():
        raise FileNotFoundError(f"Journal transactions not found: {JOURNAL_FILE}")

    with open(JOURNAL_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, dict):
        return data.get("journal_transactions", [])
    return data


def load_accounts_config() -> dict:
    """Load accounts configuration from YAML file."""
    if not ACCOUNTS_FILE.exists():
        return {}

    with open(ACCOUNTS_FILE, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    accounts = {}
    section_type_map = {"assets": "asset", "liabilities": "liability", "equity": "equity"}

    for section, account_type in section_type_map.items():
        section_data = data.get(section, {})
        if not section_data:
            continue

        for key, acc_data in section_data.items():
            if not acc_data:
                continue

            acc_obj = type("Account", (), {})()
            acc_obj.key = key
            acc_obj.name = acc_data.get("name", key)
            acc_obj.account_type = type("AccountType", (), {"value": account_type})()
            acc_obj.sub_type = acc_data.get("sub_type", "")
            acc_obj.opening_balance = acc_data.get("opening_balance", 0)
            acc_obj.id = uuid5(NAMESPACE_ACCOUNTS, key)

            accounts[key] = acc_obj

    return accounts


def build_accounts_from_journal(journal_transactions: list[dict]) -> dict:
    """Build account registry from journal transaction data."""
    accounts = {}
    seen_ids: set[str] = set()

    def infer_sub_type(key: str) -> str:
        key_lower = key.lower()
        if "everyday" in key_lower or "transaction" in key_lower:
            return "bank_transaction"
        elif "saver" in key_lower or "savings" in key_lower:
            return "bank_savings"
        elif "equit" in key_lower or "stake" in key_lower or "brokerage" in key_lower:
            return "investment"
        elif "crypto" in key_lower:
            return "crypto_wallet"
        elif "super" in key_lower:
            return "superannuation"
        elif "student" in key_lower or "hecs" in key_lower:
            return "student_loan"
        return ""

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
                acc_obj.sub_type = infer_sub_type(account_key)

                accounts[account_key] = acc_obj

    return accounts


def load_holdings() -> dict:
    """Load holdings data from holdings.json."""
    if not HOLDINGS_FILE.exists():
        return {}

    with open(HOLDINGS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def _sync_super_holdings(
    holdings: dict,
    journal_transactions: list[dict],
    as_of_date: date | None = None,
) -> None:
    """Sync superannuation balance from journal entries into holdings dict.

    Computes cost_basis from journal entries (salary-category debits = actual
    contributions) and reads market_value from the latest balance_adjustment
    manual transaction for superannuation. This keeps unrealised gains
    consistent between the balance sheet and investment report.

    When as_of_date is provided, only contributions and balance adjustments
    dated on or before that date are included.
    """
    contributions = ZERO   # salary-category debits only (actual money in)

    for txn in journal_transactions:
        if as_of_date and txn.get("transaction_date", "") > as_of_date.isoformat():
            continue
        for entry in txn.get("entries", []):
            if entry.get("account_key") == "superannuation":
                amount = Decimal(str(entry.get("amount", 0)))
                if entry.get("entry_type") == "debit":
                    category = entry.get("category", "")
                    if category == "salary":
                        contributions += amount

    # Read market value from latest balance_adjustment manual transaction
    market_value = contributions  # fallback if no adjustment exists
    if MANUAL_TRANSACTIONS_FILE.exists():
        with open(MANUAL_TRANSACTIONS_FILE, "r", encoding="utf-8") as f:
            mt_data = json.load(f)
        mt_list = mt_data.get("transactions", []) if isinstance(mt_data, dict) else mt_data
        # Find the latest balance_adjustment for superannuation
        for mt in reversed(mt_list):
            if (mt.get("transaction_type") == "balance_adjustment"
                    and mt.get("account_key") == "superannuation"):
                if as_of_date and mt.get("date", "") > as_of_date.isoformat():
                    continue
                market_value = Decimal(str(mt["amount"]))
                break

    if contributions > ZERO or market_value > ZERO:
        # Load account name from accounts.yaml
        accounts_config = load_accounts_config()
        super_acc = accounts_config.get("superannuation")
        account_name = super_acc.name if super_acc else "UniSuper"

        holdings["superannuation"] = {
            "account_key": "superannuation",
            "holdings": [
                {
                    "symbol": "UNISUPER",
                    "name": account_name,
                    "asset_class": "superannuation",
                    "market": "SUPER",
                    "units": "1",
                    "cost_basis": str(contributions),
                    "market_value_override": str(market_value),
                    "fees_paid": "0",
                    "average_price": str(contributions),
                    "first_purchase": "",
                    "last_updated": "",
                }
            ],
            "cash_balance": "0",
            "last_updated": "",
        }

        # Write updated holdings back to file
        with open(HOLDINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(holdings, f, indent=2)


# %% 4. Date Parsing -----------------------------------------------------------------------------------------
def parse_date(date_str: str) -> date:
    """Parse date string in YYYY-MM-DD format."""
    return datetime.strptime(date_str, "%Y-%m-%d").date()


def parse_month(month_str: str) -> tuple[date, date]:
    """Parse month string in YYYY-MM format. Returns working-day month start and end."""
    year, month = map(int, month_str.split("-"))
    return working_month_range(year, month)


def parse_year(year_str: str) -> tuple[date, date]:
    """Parse year string in YYYY format. Returns start and end dates."""
    year = int(year_str)
    return date(year, 1, 1), date(year, 12, 31)


# %% 5. Display Functions ------------------------------------------------------------------------------------
def display_balance_sheet(bs: BalanceSheet) -> None:
    """Display Balance Sheet with consistent formatting."""
    console.header("Balance Sheet", f"As of {bs.as_of_date.strftime('%B %d, %Y')}")

    # Define column widths for alignment
    label_width = 35
    amount_width = 15

    # Assets
    console.tree_start("ASSETS")
    console.blank()

    if bs.assets.groups:
        for group in bs.assets.groups:
            if group.accounts:
                console.tree_branch(group.name)
                for acc in group.accounts:
                    console.tree_branch_item(f"{acc.account_name:<{label_width}} {fmt_money(acc.balance, width=amount_width)}")
                    if acc.holdings:
                        for h in acc.holdings:
                            holding_desc = f"  {h.symbol}"
                            if h.units > 0:
                                holding_desc += f" ({h.units:,.4f} units)"
                            # Show market value instead of cost basis
                            console.tree_branch_item(f"  {holding_desc:<{label_width - 2}} {fmt_money(h.market_value, width=amount_width)}")
                            # Show cost basis and unrealized gain on separate lines
                            if h.unrealized_gain != Decimal("0"):
                                console.tree_branch_item(f"    {'Cost basis:':<{label_width - 6}} {fmt_money(h.cost_basis, width=amount_width)}")
                                gain_prefix = "+" if h.unrealized_gain > 0 else ""
                                console.tree_branch_item(f"    {'Unrealized gain:':<{label_width - 6}} {gain_prefix}{fmt_money(h.unrealized_gain, width=amount_width - 1)}")
                console.tree_branch_item(f"{'─' * (label_width + amount_width + 1)}")
                console.tree_branch_item(f"{'Subtotal':<{label_width}} {fmt_money(group.subtotal, width=amount_width)}")
                console.tree_branch_end()
    elif bs.assets.accounts:
        for acc in bs.assets.accounts:
            console.tree_item(f"{acc.account_name:<{label_width}} {fmt_money(acc.balance, width=amount_width)}")
    else:
        console.tree_item("(No assets)")

    console.blank()
    console.tree_item(f"{'═' * (label_width + amount_width + 1)}")
    console.tree_item(f"{'TOTAL ASSETS':<{label_width}} {fmt_money(bs.total_assets, width=amount_width)}")
    console.tree_end()

    # Liabilities
    console.tree_start("LIABILITIES")
    console.blank()

    if bs.liabilities.accounts:
        for acc in bs.liabilities.accounts:
            console.tree_item(f"{acc.account_name:<{label_width}} {fmt_money(acc.balance, width=amount_width)}")
    else:
        console.tree_item("(No liabilities)")

    console.blank()
    console.tree_item(f"{'═' * (label_width + amount_width + 1)}")
    console.tree_item(f"{'TOTAL LIABILITIES':<{label_width}} {fmt_money(bs.total_liabilities, width=amount_width)}")
    console.tree_end()

    # Equity
    console.tree_start("EQUITY")
    console.blank()

    if bs.equity.accounts:
        for acc in bs.equity.accounts:
            console.tree_item(f"{acc.account_name:<{label_width}} {fmt_money(acc.balance, width=amount_width)}")
    else:
        console.tree_item("(No equity accounts)")

    console.blank()
    console.tree_item(f"{'═' * (label_width + amount_width + 1)}")
    console.tree_item(f"{'TOTAL EQUITY':<{label_width}} {fmt_money(bs.total_equity, width=amount_width)}")
    console.tree_end()

    # Summary
    console.summary_box("Summary", [
        ("Total Assets:", fmt_money(bs.total_assets, width=amount_width)),
        ("Total Liabilities:", fmt_money(bs.total_liabilities, width=amount_width)),
        ("Total Equity:", fmt_money(bs.total_equity, width=amount_width)),
        ("Liabilities + Equity:", fmt_money(bs.liabilities_plus_equity, width=amount_width)),
    ])

    if bs.is_balanced:
        console.success("Balance Sheet is balanced (Assets = Liabilities + Equity)")
    else:
        console.warning(f"Balance Sheet is NOT balanced! Difference: {fmt_money(bs.difference)}")

    console.blank()
    console.text(f"Journal entries included: {bs.journal_entry_count}")
    console.text(f"Generated at: {bs.generated_at.strftime('%Y-%m-%d %H:%M:%S')}")


def display_income_statement(stmt: IncomeStatement) -> None:
    """Display Income Statement with consistent formatting."""
    period_str = f"{stmt.start_date.strftime('%b %d, %Y')} to {stmt.end_date.strftime('%b %d, %Y')}"
    console.header("Income Statement", period_str)

    def format_category_name(category: str) -> str:
        return category.replace("_", " ").title()

    # Define column widths for alignment
    label_width = 35
    amount_width = 15

    # Income
    console.tree_start("INCOME")
    console.blank()

    if stmt.income_by_category:
        for cat in stmt.income_by_category:
            if cat.items:
                label = format_category_name(cat.category)
                amount = fmt_money(cat.total, width=amount_width)
                console.tree_item(f"{label:<{label_width}} {amount}")
    else:
        console.tree_item("(No income recorded)")

    console.blank()
    console.tree_item(f"{'─' * (label_width + amount_width + 1)}")
    console.tree_item(f"{'TOTAL INCOME':<{label_width}} {fmt_money(stmt.total_income, width=amount_width)}")
    console.tree_end()

    # Expenses
    console.tree_start("EXPENSES")
    console.blank()

    if stmt.expenses_by_category:
        for cat in stmt.expenses_by_category:
            if cat.items:
                label = format_category_name(cat.category)
                amount = fmt_money(cat.total, width=amount_width)
                console.tree_item(f"{label:<{label_width}} {amount}")
    else:
        console.tree_item("(No expenses recorded)")

    console.blank()
    console.tree_item(f"{'─' * (label_width + amount_width + 1)}")
    console.tree_item(f"{'TOTAL EXPENSES':<{label_width}} {fmt_money(stmt.total_expenses, width=amount_width)}")
    console.tree_end()

    # Net Income summary box
    console.summary_box("Net Income", [
        ("Total Income:", fmt_money(stmt.total_income, width=amount_width)),
        ("Total Expenses:", fmt_money(stmt.total_expenses, width=amount_width)),
        ("NET INCOME:", fmt_money(stmt.net_income, width=amount_width)),
    ])

    if stmt.net_income < 0:
        console.warning("Net loss for the period")
    else:
        console.success(f"Net savings: {fmt_money(stmt.net_income)}")

    if stmt.gifts_excluded > 0:
        console.info(f"Gifts excluded from operating income: {fmt_money(stmt.gifts_excluded)}")

    console.blank()
    console.text(f"Journal entries included: {stmt.journal_entry_count}")
    console.text(f"Generated at: {stmt.generated_at.strftime('%Y-%m-%d %H:%M:%S')}")


def display_investment_report(data: dict, as_of_date: date) -> None:
    """Display Investment Report with consistent formatting."""
    console.header("Investment Report", f"As of {as_of_date.strftime('%B %d, %Y')}")

    label_width = 35
    amount_width = 15

    # Section 1 — Portfolio Summary
    total_cost = data["total_cost_basis"]
    total_market = data["total_market_value"]
    total_pnl = data["total_unrealized_gain"]
    total_fees = data["total_fees_paid"]
    total_return_pct = (
        float(total_pnl / total_cost * 100) if total_cost != ZERO else 0.0
    )

    console.summary_box("Portfolio Summary", [
        ("Total Invested:", fmt_money(total_cost, width=amount_width)),
        ("Market Value:", fmt_money(total_market, width=amount_width)),
        ("Unrealised P&L:", fmt_money(total_pnl, width=amount_width, signed=True)),
        ("Total Return:", fmt_pct(total_return_pct)),
        ("Total Fees Paid:", fmt_money(total_fees, width=amount_width)),
    ])

    # Section 2 — Holdings by Account
    # Column widths (must match data preparation in cmd_investment_report)
    W_SYM = 7
    W_UNITS = 11
    W_AVG = 13
    W_PRICE = 11
    W_COST = 13
    W_VAL = 11
    W_PNL = 11
    W_RET = 8
    SP = "  "  # column separator

    def _row(*cols: str) -> str:
        return SP.join(cols)

    for account in data["accounts"]:
        account_name = account["account_key"].replace("_", " ").title()
        console.tree_start(account_name)
        console.blank()

        header = _row(
            f"{'Symbol':<{W_SYM}}",
            f"{'Units':>{W_UNITS}}",
            f"{'Avg Cost':>{W_AVG}}",
            f"{'Price':>{W_PRICE}}",
            f"{'Cost Basis':>{W_COST}}",
            f"{'Value':>{W_VAL}}",
            f"{'P&L':>{W_PNL}}",
            f"{'Return':>{W_RET}}",
        )
        console.tree_item(header)
        console.tree_item("─" * len(header))

        for h in account["holdings"]:
            row = _row(
                f"{h['symbol']:<{W_SYM}}",
                f"{h['units']:>{W_UNITS}}",
                f"{h['avg_cost']:>{W_AVG}}",
                f"{h['price']:>{W_PRICE}}",
                f"{h['cost_basis']:>{W_COST}}",
                f"{h['market_value']:>{W_VAL}}",
                f"{h['pnl']:>{W_PNL}}",
                f"{h['return_pct']:>{W_RET}}",
            )
            console.tree_item(row)

        console.tree_item("─" * len(header))

        # Account totals
        acc_cost = account["total_cost_basis"]
        acc_market = account["total_market_value"]
        acc_pnl = account["total_unrealized_gain"]
        acc_return_pct = (
            float(acc_pnl / acc_cost * 100) if acc_cost != ZERO else 0.0
        )

        total_row = _row(
            f"{'TOTAL':<{W_SYM}}",
            f"{'':>{W_UNITS}}",
            f"{'':>{W_AVG}}",
            f"{'':>{W_PRICE}}",
            fmt_money(acc_cost, width=W_COST),
            fmt_money(acc_market, width=W_VAL),
            fmt_money(acc_pnl, width=W_PNL, signed=True),
            fmt_pct(acc_return_pct, width=W_RET),
        )
        console.tree_item(total_row)
        console.tree_end()

    # Section 3 — Allocation by Asset Class
    console.tree_start("ALLOCATION BY ASSET CLASS")
    console.blank()

    for alloc in data["allocation"]:
        label = alloc["asset_class"].replace("_", " ").title()
        cost = alloc["cost_basis"]
        pct = alloc["percentage"]
        console.tree_item(f"{label:<{label_width}} {fmt_money(cost, width=amount_width)} {fmt_pct(pct, width=8)}")

    console.tree_item(f"{'─' * (label_width + amount_width + 9)}")
    console.tree_item(f"{'TOTAL':<{label_width}} {fmt_money(total_cost, width=amount_width)} {fmt_pct(100.0, width=8)}")
    console.tree_end()

    console.blank()
    console.text(f"Holdings accounts: {len(data['accounts'])}")
    console.text(f"Total positions: {data['total_positions']}")
    console.text(f"Price provider: {'available' if data['price_provider_available'] else 'unavailable'}")
    console.text(f"Generated at: {data['generated_at']}")


def cmd_investment_report(as_of_date: date, pdf: bool = False) -> None:
    """Generate and display an Investment Report."""
    if not pdf:
        console.header("Personal Finance", "Investment Report")

    # Load data
    if not pdf:
        console.tree_start("Loading Data")

    holdings = load_holdings()
    if not holdings:
        if not pdf:
            console.tree_item("✗ No holdings found")
            console.tree_item("  Record trades first via the web UI or manual entry.")
            console.tree_end()
        else:
            console.error("No holdings found. Record trades first.")
        return

    # Sync superannuation from journal entries into holdings
    try:
        journal_transactions = load_journal_transactions()
        _sync_super_holdings(holdings, journal_transactions, as_of_date=as_of_date)
        if not pdf:
            if "superannuation" in holdings:
                super_holding = holdings["superannuation"]["holdings"][0]
                super_total = Decimal(str(super_holding.get("market_value_override", super_holding["cost_basis"])))
                super_contrib = Decimal(str(super_holding["cost_basis"]))
                console.tree_item(f"✓ Superannuation synced: {fmt_money(super_total)} (contributed: {fmt_money(super_contrib)})")
    except FileNotFoundError:
        if not pdf:
            console.tree_item("⚠ Journal not found — superannuation not synced")

    total_positions = sum(
        len(acc.get("holdings", [])) for acc in holdings.values()
    )
    if not pdf:
        console.tree_item(f"✓ Holdings loaded: {len(holdings)} account(s), {total_positions} position(s)")
        console.tree_item(f"  From: {truncate_path(HOLDINGS_FILE, 55)}")

    # Initialize price provider
    price_provider = None
    if PRICE_PROVIDER_AVAILABLE:
        try:
            price_provider = YahooFinancePriceProvider()
            if not pdf:
                console.tree_item("✓ Price provider initialized (yfinance)")
        except Exception as e:
            if not pdf:
                console.tree_item(f"⚠ Price provider unavailable: {e}")
    else:
        if not pdf:
            console.tree_item("⚠ Price provider not installed (yfinance)")

    if not pdf:
        console.tree_end()

    # Compute investment data
    if not pdf:
        console.tree_start(f"Computing Investment Report (as of {as_of_date})")

    report_data = {
        "accounts": [],
        "allocation": [],
        "total_cost_basis": ZERO,
        "total_market_value": ZERO,
        "total_unrealized_gain": ZERO,
        "total_fees_paid": ZERO,
        "total_positions": total_positions,
        "price_provider_available": price_provider is not None,
        "as_of_date": as_of_date.isoformat(),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    allocation_map: dict[str, Decimal] = {}

    for account_key, account_data in holdings.items():
        account_holdings = []
        acc_cost = ZERO
        acc_market = ZERO
        acc_fees = ZERO

        for h in account_data.get("holdings", []):
            symbol = h.get("symbol", "")
            market = h.get("market", "ASX")
            units = Decimal(str(h.get("units", 0)))
            cost_basis = Decimal(str(h.get("cost_basis", 0)))
            fees_paid = Decimal(str(h.get("fees_paid", 0)))
            asset_class = h.get("asset_class", "other")

            # Compute average cost
            avg_price = (cost_basis / units).quantize(Decimal("0.01")) if units > 0 else ZERO

            # Determine market value:
            #   1. market_value_override (from journal data, e.g. superannuation)
            #   2. Live price from price provider
            #   3. Fallback to cost_basis
            current_price = None
            market_value = cost_basis  # fallback
            unrealized_gain = ZERO

            mv_override = h.get("market_value_override")
            if mv_override is not None:
                market_value = Decimal(str(mv_override))
                unrealized_gain = market_value - cost_basis
            elif price_provider and units > 0:
                try:
                    fetched = price_provider.get_price(symbol, market, as_of_date)
                    if fetched is not None:
                        current_price = fetched
                        market_value = (units * current_price).quantize(Decimal("0.01"))
                        unrealized_gain = market_value - cost_basis
                except Exception:
                    pass

            return_pct = float(unrealized_gain / cost_basis * 100) if cost_basis > 0 else 0.0

            # Pre-format display strings (widths match display_investment_report)
            account_holdings.append({
                "symbol": symbol,
                "name": h.get("name", ""),
                "asset_class": asset_class,
                "market": market,
                # Raw values for JSON serialization
                "units_raw": str(units),
                "cost_basis_raw": str(cost_basis),
                "market_value_raw": str(market_value),
                "current_price_raw": str(current_price) if current_price else None,
                "unrealized_gain": unrealized_gain,
                "return_pct_raw": return_pct,
                # Formatted display strings
                "units": f"{units:,.4f}",
                "avg_cost": fmt_money(avg_price, width=13),
                "cost_basis": fmt_money(cost_basis, width=13),
                "price": fmt_money(current_price, width=11) if current_price else "N/A",
                "market_value": fmt_money(market_value, width=11),
                "pnl": fmt_money(unrealized_gain, width=11, signed=True),
                "return_pct": fmt_pct(return_pct),
            })

            acc_cost += cost_basis
            acc_market += market_value
            acc_fees += fees_paid

            # Accumulate allocation
            if asset_class not in allocation_map:
                allocation_map[asset_class] = ZERO
            allocation_map[asset_class] += cost_basis

        acc_pnl = acc_market - acc_cost

        report_data["accounts"].append({
            "account_key": account_key,
            "holdings": account_holdings,
            "total_cost_basis": acc_cost,
            "total_market_value": acc_market,
            "total_unrealized_gain": acc_pnl,
            "total_fees_paid": acc_fees,
        })

        report_data["total_cost_basis"] += acc_cost
        report_data["total_market_value"] += acc_market
        report_data["total_fees_paid"] += acc_fees

    report_data["total_unrealized_gain"] = (
        report_data["total_market_value"] - report_data["total_cost_basis"]
    )

    # Build allocation list
    total_alloc = sum(allocation_map.values(), ZERO)
    report_data["allocation"] = sorted(
        [
            {
                "asset_class": ac,
                "cost_basis": value,
                "percentage": float(value / total_alloc * 100) if total_alloc > 0 else 0.0,
            }
            for ac, value in allocation_map.items()
        ],
        key=lambda x: x["cost_basis"],
        reverse=True,
    )

    if not pdf:
        console.tree_item("✓ Investment report computed")
        console.tree_end()

    # Display CLI output only when not generating PDF
    if not pdf:
        display_investment_report(report_data, as_of_date)

    # Save JSON (only when not generating PDF)
    if not pdf:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        output_filename = f"investment_report_{as_of_date.isoformat()}.json"
        output_path = OUTPUT_DIR / output_filename

    # Prepare serializable copy and save JSON (only when not generating PDF)
    if not pdf:
        save_data = {
            "report_type": "investment_report",
            "as_of_date": as_of_date.isoformat(),
            "generated_at": report_data["generated_at"],
            "total_cost_basis": str(report_data["total_cost_basis"]),
            "total_market_value": str(report_data["total_market_value"]),
            "total_unrealized_gain": str(report_data["total_unrealized_gain"]),
            "total_fees_paid": str(report_data["total_fees_paid"]),
            "total_positions": report_data["total_positions"],
            "price_provider_available": report_data["price_provider_available"],
            "accounts": [],
            "allocation": [
                {
                    "asset_class": a["asset_class"],
                    "cost_basis": str(a["cost_basis"]),
                    "percentage": round(a["percentage"], 2),
                }
                for a in report_data["allocation"]
            ],
        }

        for acc in report_data["accounts"]:
            save_acc = {
                "account_key": acc["account_key"],
                "total_cost_basis": str(acc["total_cost_basis"]),
                "total_market_value": str(acc["total_market_value"]),
                "total_unrealized_gain": str(acc["total_unrealized_gain"]),
                "total_fees_paid": str(acc["total_fees_paid"]),
                "holdings": [
                    {
                        "symbol": h["symbol"],
                        "name": h["name"],
                        "asset_class": h["asset_class"],
                        "market": h["market"],
                        "units": h["units_raw"],
                        "cost_basis": h["cost_basis_raw"],
                        "current_price": h["current_price_raw"],
                        "market_value": h["market_value_raw"],
                        "unrealized_gain": str(h["unrealized_gain"]),
                        "return_pct": round(h["return_pct_raw"], 2),
                    }
                    for h in acc["holdings"]
                ],
            }
            save_data["accounts"].append(save_acc)

        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(save_data, f, indent=2)

        console.success(f"Saved to: {truncate_path(output_path, 55)}")

        # Hints
        console.hint("Related reports you can generate:")
        console.next_step("pf report balance", "Balance Sheet")
        console.next_step("pf report income", "Income Statement")
        console.next_step("pf report investments --pdf", "Investment Report as PDF")

    # Export PDF if requested
    if pdf:
        try:
            PDF_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            exporter = PDFExporter(output_dir=PDF_OUTPUT_DIR)
            pdf_bytes = exporter.generate_investment_report(report_data, as_of_date)
            pdf_filename = f"investment_report_{as_of_date.isoformat()}.pdf"
            pdf_path = exporter.save(pdf_bytes, pdf_filename)
            console.success(f"PDF saved to: {truncate_path(pdf_path, 55)}")
        except ImportError as e:
            console.warning(f"Missing dependency: {e}")
            console.text("Install with: pip install 'personal-finance[reports]'")


# %% 6. Statement Saving -------------------------------------------------------------------------------------
def save_statement(statement: BalanceSheet | IncomeStatement, output_path: Path) -> None:
    """Save statement to JSON file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if isinstance(statement, BalanceSheet):
        data = balance_sheet_to_dict(statement)
    else:
        data = income_statement_to_dict(statement)

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def generate_output_filename(
    statement_type: str,
    as_of: date | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> str:
    """Generate output filename based on statement type and dates."""
    if statement_type == "balance" and as_of:
        return f"balance_sheet_{as_of.isoformat()}.json"
    elif statement_type == "income" and start_date and end_date:
        return f"income_statement_{start_date.isoformat()}_to_{end_date.isoformat()}.json"
    else:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"{statement_type}_{timestamp}.json"


# %% 7. Commands ---------------------------------------------------------------------------------------------
def cmd_balance_sheet(as_of_date: date, validate: bool = False, audit: bool = False, pdf: bool = False) -> None:
    """Generate and display a Balance Sheet."""
    # When generating PDF only, skip verbose CLI output
    if not pdf:
        console.header("Personal Finance", "Balance Sheet Generator")

    # Load data
    if not pdf:
        console.tree_start("Loading Data")
    try:
        journal_transactions = load_journal_transactions()
        if not pdf:
            console.tree_item(f"✓ Journal transactions: {len(journal_transactions)}")
            console.tree_item(f"  From: {truncate_path(JOURNAL_FILE, 55)}")
    except FileNotFoundError:
        if not pdf:
            console.tree_item("✗ Journal transactions not found")
            console.tree_item("  Run 'pf journal' first.")
            console.tree_end()
        else:
            console.error("Journal transactions not found. Run 'pf journal' first.")
        return

    accounts = build_accounts_from_journal(journal_transactions)
    if not pdf:
        console.tree_item(f"✓ Accounts found: {len(accounts)}")

    holdings = load_holdings()
    _sync_super_holdings(holdings, journal_transactions, as_of_date=as_of_date)
    if holdings and not pdf:
        console.tree_item(f"✓ Holdings loaded: {len(holdings)} accounts")

    # Initialize price provider if available
    price_provider = None
    if PRICE_PROVIDER_AVAILABLE and holdings:
        try:
            price_provider = YahooFinancePriceProvider()
            if not pdf:
                console.tree_item("✓ Price provider initialized (yfinance)")
        except Exception as e:
            if not pdf:
                console.tree_item(f"⚠ Price provider unavailable: {e}")

    # Merge YAML config
    yaml_accounts = load_accounts_config()
    if yaml_accounts:
        for key, yaml_acc in yaml_accounts.items():
            if key in accounts and hasattr(yaml_acc, 'sub_type'):
                accounts[key].sub_type = yaml_acc.sub_type
    if not pdf:
        console.tree_end()

    # Create generator
    generator = StatementGenerator(
        accounts=accounts,
        journal_transactions=journal_transactions,
        holdings=holdings,
        track_entries=audit,
        price_provider=price_provider,
    )

    # Validate if requested
    if validate and not pdf:
        console.tree_start("Validating Journal Entries")
        errors = generator.validate_journal_transactions()
        if errors:
            for error in errors[:10]:
                console.tree_item(f"⚠ {error}")
            if len(errors) > 10:
                console.tree_item(f"... and {len(errors) - 10} more errors")
        else:
            console.tree_item("✓ All journal entries are valid")
        console.tree_end()

    # Generate
    if not pdf:
        console.tree_start(f"Generating Balance Sheet (as of {as_of_date})")
    balance_sheet = generator.generate_balance_sheet(as_of_date)
    if not pdf:
        console.tree_item("✓ Balance sheet generated")
        console.tree_end()

    # Display CLI output only when not generating PDF
    if not pdf:
        display_balance_sheet(balance_sheet)

        # Save JSON
        output_filename = generate_output_filename("balance", as_of=as_of_date)
        output_path = OUTPUT_DIR / output_filename
        save_statement(balance_sheet, output_path)
        console.success(f"Saved to: {truncate_path(output_path, 55)}")

        # Hint for related reports
        console.hint("Related reports you can generate:")
        console.next_step("pf report income", "Income Statement")
        console.next_step("pf report balance --pdf", "Balance Sheet as PDF")

    # Export PDF if requested
    if pdf:
        try:
            PDF_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            exporter = PDFExporter(output_dir=PDF_OUTPUT_DIR)
            pdf_bytes = exporter.generate_balance_sheet(balance_sheet)
            pdf_filename = f"balance_sheet_{as_of_date.isoformat()}.pdf"
            pdf_path = exporter.save(pdf_bytes, pdf_filename)
            console.success(f"PDF saved to: {truncate_path(pdf_path, 55)}")
        except ImportError as e:
            console.warning(f"Missing dependency: {e}")
            console.text("Install with: pip install 'personal-finance[reports]'")


def cmd_income_statement(
    start_date: date,
    end_date: date,
    include_gifts: bool = False,
    validate: bool = False,
    audit: bool = False,
    pdf: bool = False,
) -> None:
    """Generate and display an Income Statement."""
    # When generating PDF only, skip verbose CLI output
    if not pdf:
        console.header("Personal Finance", "Income Statement Generator")

    # Load data
    if not pdf:
        console.tree_start("Loading Data")
    try:
        journal_transactions = load_journal_transactions()
        if not pdf:
            console.tree_item(f"✓ Journal transactions: {len(journal_transactions)}")
            console.tree_item(f"  From: {truncate_path(JOURNAL_FILE, 55)}")
    except FileNotFoundError:
        if not pdf:
            console.tree_item("✗ Journal transactions not found")
            console.tree_item("  Run 'pf journal' first.")
            console.tree_end()
        else:
            console.error("Journal transactions not found. Run 'pf journal' first.")
        return

    accounts = build_accounts_from_journal(journal_transactions)
    if not pdf:
        console.tree_item(f"✓ Accounts found: {len(accounts)}")
        console.tree_end()

    # Create generator
    generator = StatementGenerator(
        accounts=accounts,
        journal_transactions=journal_transactions,
        track_entries=audit,
    )

    # Validate if requested
    if validate and not pdf:
        console.tree_start("Validating Journal Entries")
        errors = generator.validate_journal_transactions()
        if errors:
            for error in errors[:10]:
                console.tree_item(f"⚠ {error}")
        else:
            console.tree_item("✓ All journal entries are valid")
        console.tree_end()

    # Generate
    if not pdf:
        console.tree_start(f"Generating Income Statement ({start_date} to {end_date})")
    income_statement = generator.generate_income_statement(
        start_date=start_date,
        end_date=end_date,
        exclude_gifts=not include_gifts,
    )
    if not pdf:
        console.tree_item("✓ Income statement generated")
        console.tree_end()

    # Display CLI output only when not generating PDF
    if not pdf:
        display_income_statement(income_statement)

        # Save JSON
        output_filename = generate_output_filename("income", start_date=start_date, end_date=end_date)
        output_path = OUTPUT_DIR / output_filename
        save_statement(income_statement, output_path)
        console.success(f"Saved to: {truncate_path(output_path, 55)}")

        # Hint for related reports
        console.hint("Related reports you can generate:")
        console.next_step("pf report balance", "Balance Sheet")
        console.next_step("pf report income --pdf", "Income Statement as PDF")

    # Export PDF if requested
    if pdf:
        try:
            PDF_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            exporter = PDFExporter(output_dir=PDF_OUTPUT_DIR)
            pdf_bytes = exporter.generate_income_statement(income_statement)
            pdf_filename = f"income_statement_{start_date.isoformat()}_to_{end_date.isoformat()}.pdf"
            pdf_path = exporter.save(pdf_bytes, pdf_filename)
            console.success(f"PDF saved to: {truncate_path(pdf_path, 55)}")
        except ImportError as e:
            console.warning(f"Missing dependency: {e}")
            console.text("Install with: pip install 'personal-finance[reports]'")


def cmd_list_statements() -> None:
    """List available statement files."""
    console.header("Personal Finance", "Available Statements")

    if not OUTPUT_DIR.exists():
        console.warning("No statements directory found")
        return

    statements = list(OUTPUT_DIR.glob("*.json"))
    if not statements:
        console.pending("No statements generated yet")
        console.text("Run 'pf report balance' or 'pf report income' to generate statements.")
        return

    statements.sort(key=lambda p: p.stat().st_mtime, reverse=True)

    console.tree_start(f"Found {len(statements)} statements")
    console.blank()

    for stmt_path in statements[:20]:
        mtime = datetime.fromtimestamp(stmt_path.stat().st_mtime)
        size_kb = stmt_path.stat().st_size / 1024
        console.tree_item(f"{stmt_path.name:<50} {mtime.strftime('%Y-%m-%d %H:%M'):>16} {size_kb:>6.1f} KB")

    if len(statements) > 20:
        console.tree_item(f"... and {len(statements) - 20} more")

    console.tree_end()

    console.hint("Generate new reports:")
    console.next_step("pf report balance", "Balance Sheet")
    console.next_step("pf report income", "Income Statement")


# %% 8. Main -------------------------------------------------------------------------------------------------
def parse_arguments() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Generate financial statements from journal transactions.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  pf report balance                     Balance Sheet as of today
  pf report balance --as-of 2024-12-31  Balance Sheet at specific date
  pf report balance --pdf               Balance Sheet exported to PDF
  pf report income                      Income Statement for current month
  pf report income --monthly 2024-01    Income Statement for January 2024
  pf report income --yearly 2024        Income Statement for full year
  pf report income --pdf                Income Statement exported to PDF
  pf report investments                  Investment Report with live prices
  pf report investments --as-of 2026-02-28  Investment Report at specific date
  pf report investments --pdf             Investment Report exported to PDF
  pf report list                        List available statements

Data Pipeline:
  1. PDF Statement  →  TransactionRaw   (pf import)
  2. TransactionRaw →  Transaction      (pf enrich)
  3. Transaction    →  Journal Entry    (pf journal)
  4. Journal Entry  →  Statements       (this script)
"""
    )

    subparsers = parser.add_subparsers(dest="statement_type")

    # Balance Sheet
    bs_parser = subparsers.add_parser("balance", help="Generate Balance Sheet")
    bs_parser.add_argument("--as-of", type=str, help="As-of date (YYYY-MM-DD, default: today)")
    bs_parser.add_argument("--validate", action="store_true", help="Validate journal entries first")
    bs_parser.add_argument("--audit", action="store_true", help="Include audit trail in output")
    bs_parser.add_argument("--pdf", action="store_true", help="Export to PDF")

    # Income Statement
    is_parser = subparsers.add_parser("income", help="Generate Income Statement")
    is_parser.add_argument("--monthly", type=str, help="Month (YYYY-MM)")
    is_parser.add_argument("--yearly", type=str, help="Year (YYYY)")
    is_parser.add_argument("--start", type=str, help="Start date (YYYY-MM-DD)")
    is_parser.add_argument("--end", type=str, help="End date (YYYY-MM-DD)")
    is_parser.add_argument("--include-gifts", action="store_true", help="Include gifts in income")
    is_parser.add_argument("--validate", action="store_true", help="Validate journal entries first")
    is_parser.add_argument("--audit", action="store_true", help="Include audit trail in output")
    is_parser.add_argument("--pdf", action="store_true", help="Export to PDF")

    # List statements
    subparsers.add_parser("list", help="List available statements")

    # Investment Report
    inv_parser = subparsers.add_parser("investments", help="Generate Investment Report")
    inv_parser.add_argument("--as-of", type=str, help="As-of date (YYYY-MM-DD, default: today)")
    inv_parser.add_argument("--pdf", action="store_true", help="Export to PDF")

    # Global options
    parser.add_argument("--quiet", "-q", action="store_true", help="Minimal output")
    parser.add_argument("--verbose", "-v", action="store_true", help="Verbose output")

    return parser.parse_args()


def main() -> None:
    """Main entry point."""
    args = parse_arguments()

    global console
    console = Console(quiet=getattr(args, 'quiet', False), verbose=getattr(args, 'verbose', False))

    try:
        if args.statement_type == "balance":
            as_of_date = parse_date(args.as_of) if args.as_of else date.today()
            cmd_balance_sheet(
                as_of_date=as_of_date,
                validate=args.validate,
                audit=args.audit,
                pdf=args.pdf,
            )

        elif args.statement_type == "income":
            if args.monthly:
                start_date, end_date = parse_month(args.monthly)
            elif args.yearly:
                start_date, end_date = parse_year(args.yearly)
            elif args.start and args.end:
                start_date = parse_date(args.start)
                end_date = parse_date(args.end)
            else:
                today = date.today()
                start_date, end_date = working_month_range(today.year, today.month)

            cmd_income_statement(
                start_date=start_date,
                end_date=end_date,
                include_gifts=args.include_gifts,
                validate=args.validate,
                audit=args.audit,
                pdf=args.pdf,
            )

        elif args.statement_type == "list":
            cmd_list_statements()

        elif args.statement_type == "investments":
            as_of_date = parse_date(args.as_of) if args.as_of else date.today()
            cmd_investment_report(as_of_date=as_of_date, pdf=args.pdf)

        else:
            # Default to balance sheet if no subcommand
            cmd_balance_sheet(as_of_date=date.today())

    except FileNotFoundError as e:
        console.error(str(e))
        sys.exit(1)
    except ValueError as e:
        console.error(str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()