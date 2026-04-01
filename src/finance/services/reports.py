# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                         Finance - Services - Statement Generator                                     #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Financial statement generation from journal entries.

This module generates Balance Sheets and Income Statements from the journal transaction layer.
All calculations are derived from journal entries, ensuring auditability and consistency with
the double-entry accounting system.

Key Components
--------------
BalanceSheet
    Point-in-time statement of financial position (Assets = Liabilities + Equity).
    Assets grouped by type; Liabilities and Equity shown as flat lists.
IncomeStatement
    Period-based statement of financial performance (Net Income = Income - Expenses).
    Uses exact category names from transaction.py enums.
StatementGenerator
    Service class that produces statements from journal data.

Categories
----------
Income categories (from IncomeCategory enum):
    salary, investment_return, tax_refund, cashback, gift_received, other

Expense categories (from ExpenseCategory enum):
    housing, utilities, groceries, transport, health, pet, dining, leisure,
    holidays, shopping, bless, other
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Any
from uuid import UUID

if TYPE_CHECKING:
    from finance.services.price_provider import PriceProvider

# %% 2. Constants --------------------------------------------------------------------------------------------
from utils.constants import (
    INCOME_CATEGORIES,
    EXPENSE_CATEGORIES,
    ASSET_GROUP_MAP,
    ASSET_GROUP_ORDER,
    TOLERANCE,
    ZERO,
)
from utils.money import quantize_currency


# %% 3. Enums ------------------------------------------------------------------------------------------------
class StatementAccountType(str, Enum):
    """Account classification for statement generation."""
    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"
    INCOME = "income"
    EXPENSE = "expense"


BALANCE_SHEET_TYPES = {StatementAccountType.ASSET, StatementAccountType.LIABILITY, StatementAccountType.EQUITY}
INCOME_STATEMENT_TYPES = {StatementAccountType.INCOME, StatementAccountType.EXPENSE}

# %% 4. Data Classes -----------------------------------------------------------------------------------------
@dataclass
class HoldingBalance:
    """Balance for a single investment holding."""
    symbol: str
    name: str = ""
    units: Decimal = ZERO
    cost_basis: Decimal = ZERO
    market_value: Decimal = ZERO
    unrealized_gain: Decimal = ZERO


@dataclass
class AccountBalance:
    """Balance for a single account."""
    account_id: UUID
    account_key: str
    account_name: str
    account_type: StatementAccountType
    sub_type: str = ""
    balance: Decimal = ZERO
    debit_total: Decimal = ZERO
    credit_total: Decimal = ZERO
    entry_count: int = 0
    holdings: list[HoldingBalance] = field(default_factory=list)
    contributing_entries: list[str] = field(default_factory=list)


@dataclass
class AccountGroup:
    """A group of related accounts."""
    name: str
    accounts: list[AccountBalance] = field(default_factory=list)
    subtotal: Decimal = ZERO

    def calculate_subtotal(self) -> Decimal:
        self.subtotal = sum((acc.balance for acc in self.accounts), start=ZERO)
        return self.subtotal


@dataclass
class StatementSection:
    """A section of a financial statement."""
    name: str
    groups: list[AccountGroup] = field(default_factory=list)
    accounts: list[AccountBalance] = field(default_factory=list)
    total: Decimal = ZERO

    def calculate_total(self) -> Decimal:
        if self.groups:
            for group in self.groups:
                group.calculate_subtotal()
            self.total = sum((g.subtotal for g in self.groups), start=ZERO)
        else:
            self.total = sum((acc.balance for acc in self.accounts), start=ZERO)
        return self.total


@dataclass
class CategoryTotal:
    """Total for an income or expense category."""
    category: str  # Exact enum value from transaction.py
    items: list[tuple[str, Decimal]] = field(default_factory=list)
    total: Decimal = ZERO

    def calculate_total(self) -> Decimal:
        self.total = sum((amt for _, amt in self.items), start=ZERO)
        return self.total


@dataclass
class BalanceSheet:
    """Balance Sheet - Statement of Financial Position."""
    as_of_date: date
    assets: StatementSection = field(default_factory=lambda: StatementSection(name="Assets"))
    liabilities: StatementSection = field(default_factory=lambda: StatementSection(name="Liabilities"))
    equity: StatementSection = field(default_factory=lambda: StatementSection(name="Equity"))
    total_assets: Decimal = ZERO
    total_liabilities: Decimal = ZERO
    total_equity: Decimal = ZERO
    liabilities_plus_equity: Decimal = ZERO
    difference: Decimal = ZERO
    is_balanced: bool = False
    generated_at: datetime = field(default_factory=datetime.now)
    journal_entry_count: int = 0

    def calculate_totals(self) -> None:
        self.total_assets = self.assets.calculate_total()
        self.total_liabilities = self.liabilities.calculate_total()
        self.total_equity = self.equity.calculate_total()
        self.liabilities_plus_equity = self.total_liabilities + self.total_equity
        self.difference = self.total_assets - self.liabilities_plus_equity
        self.is_balanced = abs(self.difference) <= TOLERANCE


@dataclass
class IncomeStatement:
    """Income Statement - Statement of Financial Performance."""
    start_date: date
    end_date: date
    income: StatementSection = field(default_factory=lambda: StatementSection(name="Income"))
    expenses: StatementSection = field(default_factory=lambda: StatementSection(name="Expenses"))
    total_income: Decimal = ZERO
    total_expenses: Decimal = ZERO
    net_income: Decimal = ZERO
    income_by_category: list[CategoryTotal] = field(default_factory=list)
    expenses_by_category: list[CategoryTotal] = field(default_factory=list)
    gifts_excluded: Decimal = ZERO
    generated_at: datetime = field(default_factory=datetime.now)
    journal_entry_count: int = 0

    def calculate_totals(self) -> None:
        if self.income_by_category:
            self.total_income = sum((cat.calculate_total() for cat in self.income_by_category), start=ZERO)
        else:
            self.total_income = self.income.calculate_total()

        if self.expenses_by_category:
            self.total_expenses = sum((cat.calculate_total() for cat in self.expenses_by_category), start=ZERO)
        else:
            self.total_expenses = self.expenses.calculate_total()

        self.net_income = self.total_income - self.total_expenses


# %% 5. Account Info Helper ----------------------------------------------------------------------------------
@dataclass
class AccountInfo:
    """Account metadata from configuration."""
    account_id: UUID
    key: str
    name: str
    account_type: StatementAccountType
    sub_type: str = ""


# %% 7. Statement Generator ----------------------------------------------------------------------------------
class StatementGenerator:
    """Generates financial statements from journal entries."""

    def __init__(
            self,
            accounts: dict[str, Any],
            journal_transactions: list[dict],
            holdings: dict[str, Any] | None = None,
            track_entries: bool = False,
            price_provider: "PriceProvider | None" = None,
    ):
        self.accounts = accounts
        self.journal_transactions = journal_transactions
        self.holdings = holdings or {}
        self.track_entries = track_entries
        self.price_provider = price_provider
        self._account_by_id: dict[str, AccountInfo] = {}
        self._account_by_key: dict[str, AccountInfo] = {}
        self._build_account_lookup()

    def _build_account_lookup(self) -> None:
        """Build account lookup dictionaries from accounts registry."""
        for key, acc in self.accounts.items():
            acc_id = self._get_attr(acc, "id")
            if acc_id is None:
                continue

            acc_id_str = str(acc_id)
            acc_type_raw = self._get_attr(acc, "account_type")
            acc_type_value = self._get_type_value(acc_type_raw)

            try:
                acc_type = StatementAccountType(acc_type_value) if acc_type_value else StatementAccountType.ASSET
            except ValueError:
                acc_type = StatementAccountType.ASSET

            # Get the account name properly
            acc_name = self._get_attr(acc, "name")
            if not acc_name or acc_name == key:
                acc_name = self._format_account_name(key)

            info = AccountInfo(
                account_id=UUID(acc_id_str) if isinstance(acc_id, str) else acc_id,
                key=key,
                name=acc_name,
                account_type=acc_type,
                sub_type=self._get_attr(acc, "sub_type") or self._infer_sub_type(key),
            )
            self._account_by_id[acc_id_str] = info
            self._account_by_key[key] = info

    def _get_attr(self, obj: Any, name: str) -> Any:
        if isinstance(obj, dict):
            return obj.get(name)
        return getattr(obj, name, None)

    def _get_type_value(self, type_obj: Any) -> str | None:
        if type_obj is None:
            return None
        if isinstance(type_obj, str):
            return type_obj
        if hasattr(type_obj, "value"):
            return type_obj.value
        return str(type_obj)

    def _get_account_info(self, entry: dict) -> AccountInfo:
        """Get account info from entry, with proper name resolution."""
        account_id = entry.get("account_id", "")
        account_key = entry.get("account_key", "")
        account_classification = entry.get("account_classification", "asset")

        # Try lookup by ID first
        if account_id in self._account_by_id:
            return self._account_by_id[account_id]

        # Try lookup by key
        if account_key in self._account_by_key:
            return self._account_by_key[account_key]

        # Fallback: create from entry data with proper name
        try:
            acc_type = StatementAccountType(account_classification)
        except ValueError:
            acc_type = StatementAccountType.ASSET

        # Generate a proper name from the key
        acc_name = self._format_account_name(account_key) if account_key else f"Account {account_id[:8]}"
        sub_type = self._infer_sub_type(account_key)

        return AccountInfo(
            account_id=UUID(account_id) if account_id else UUID(int=0),
            key=account_key,
            name=acc_name,
            account_type=acc_type,
            sub_type=sub_type,
        )

    def _infer_sub_type(self, account_key: str) -> str:
        """Infer account sub_type from key name."""
        if not account_key:
            return ""
        key_lower = account_key.lower()
        if "everyday" in key_lower or "transaction" in key_lower:
            return "bank_transaction"
        elif "saver" in key_lower or "savings" in key_lower:
            return "bank_savings"
        elif "equit" in key_lower or "stake" in key_lower or "brokerage" in key_lower:
            return "investment"
        elif "crypto" in key_lower or "exodus" in key_lower:
            return "crypto_wallet"
        elif "super" in key_lower:
            return "superannuation"
        elif "student" in key_lower or "hecs" in key_lower:
            return "student_loan"
        elif "personal" in key_lower and "loan" in key_lower:
            return "personal_loan"
        elif "credit" in key_lower:
            return "credit_card"
        return ""

    def _format_account_name(self, key: str) -> str:
        """Format account key into readable name."""
        if not key:
            return "Unknown Account"

        # Special handling for equity accounts - strip the "equity_" prefix
        # so "equity_retained_earnings" becomes "Retained Earnings" not "Equity Retained Earnings"
        if key.startswith("equity_"):
            key = key[7:]  # Remove "equity_" prefix

        # Handle keys like "anz_plus_everyday" -> "ANZ Plus Everyday"
        words = key.replace("_", " ").split()
        formatted = []
        for word in words:
            # Keep common acronyms uppercase
            if word.lower() in ["anz", "nab", "cba", "ing", "hsbc", "hecs"]:
                formatted.append(word.upper())
            else:
                formatted.append(word.capitalize())
        return " ".join(formatted)

    def _parse_date(self, date_str: str | date | None) -> date | None:
        if date_str is None:
            return None
        if isinstance(date_str, date):
            return date_str
        try:
            if "T" in date_str:
                return datetime.fromisoformat(date_str.replace("Z", "+00:00")).date()
            return datetime.strptime(date_str, "%Y-%m-%d").date()
        except (ValueError, AttributeError):
            return None

    def _parse_amount(self, amount: str | Decimal | float | int) -> Decimal:
        if isinstance(amount, Decimal):
            return amount
        return Decimal(str(amount))

    def _compute_signed_amount(self, entry: dict) -> Decimal:
        if "signed_amount" in entry:
            return self._parse_amount(entry["signed_amount"])

        amount = self._parse_amount(entry.get("amount", "0"))
        entry_type = entry.get("entry_type", "").lower()
        classification = entry.get("account_classification", "asset").lower()
        is_debit = entry_type == "debit"

        if classification == "asset":
            return amount if is_debit else -amount
        elif classification in ("liability", "equity"):
            return amount if not is_debit else -amount
        elif classification == "income":
            return amount if not is_debit else -amount
        elif classification == "expense":
            return amount if is_debit else -amount
        else:
            return amount if is_debit else -amount

    def _is_gift_transaction(self, journal_txn: dict) -> bool:
        """Check if a journal transaction represents a gift."""
        # Check entries for gift category
        for entry in journal_txn.get("entries", []):
            category = entry.get("category", "")
            if category and category.lower() in ("gift_received", "gift"):
                return True

        # Fallback to description check
        description = journal_txn.get("description", "").lower()
        return "gift" in description and ("received" in description or "income" in description)

    def _filter_entries_by_date(
            self,
            before_or_equal: date | None = None,
            after_or_equal: date | None = None,
            before: date | None = None,
    ) -> list[tuple[dict, dict]]:
        results = []
        for journal_txn in self.journal_transactions:
            txn_date = self._parse_date(journal_txn.get("transaction_date"))
            if txn_date is None:
                continue
            if before_or_equal is not None and txn_date > before_or_equal:
                continue
            if after_or_equal is not None and txn_date < after_or_equal:
                continue
            if before is not None and txn_date >= before:
                continue
            for entry in journal_txn.get("entries", []):
                results.append((journal_txn, entry))
        return results

    def _aggregate_balances(
            self,
            entries: list[tuple[dict, dict]],
            include_types: set[StatementAccountType] | None = None,
            exclude_gifts: bool = False,
    ) -> dict[str, AccountBalance]:
        balances: dict[str, AccountBalance] = {}

        for journal_txn, entry in entries:
            if exclude_gifts and self._is_gift_transaction(journal_txn):
                continue

            account_info = self._get_account_info(entry)
            if include_types is not None and account_info.account_type not in include_types:
                continue

            key = account_info.key
            if key not in balances:
                balances[key] = AccountBalance(
                    account_id=account_info.account_id,
                    account_key=key,
                    account_name=account_info.name,
                    account_type=account_info.account_type,
                    sub_type=account_info.sub_type,
                )

            signed_amount = self._compute_signed_amount(entry)
            amount = self._parse_amount(entry.get("amount", "0"))
            entry_type = entry.get("entry_type", "").lower()

            balances[key].balance += signed_amount
            balances[key].entry_count += 1

            if entry_type == "debit":
                balances[key].debit_total += amount
            else:
                balances[key].credit_total += amount

            if self.track_entries:
                entry_id = entry.get("id", "")
                if entry_id:
                    balances[key].contributing_entries.append(entry_id)

        return balances

    def _add_holdings_to_balance(
            self,
            acc_balance: AccountBalance,
            as_of_date: date | None = None,
    ) -> Decimal:
        """
        Add holdings to account balance and calculate market values.

        This method overwrites the journal-derived balance with the
        holdings-based market value. Returns the equity adjustment needed
        to maintain the accounting equation (Assets = Liabilities + Equity).

        Parameters
        ----------
        acc_balance : AccountBalance
            Account balance to add holdings to.
        as_of_date : date | None
            Date for price lookup. Uses today if None.

        Returns
        -------
        Decimal
            Equity adjustment: the difference between the new holdings-based
            balance and the original journal-derived balance. Zero when journal
            entries already capture gains (e.g. superannuation balance
            adjustments); equals unrealized gain when the journal only tracks
            cost basis.
        """
        account_key = acc_balance.account_key
        if account_key not in self.holdings:
            return ZERO

        holdings_data = self.holdings[account_key]
        holdings_list = holdings_data.get("holdings", []) if isinstance(holdings_data, dict) else []

        total_unrealized_gain = ZERO
        price_date = as_of_date or date.today()

        for h in holdings_list:
            symbol = h.get("symbol", "")
            market = h.get("market", "ASX")
            units = Decimal(str(h.get("units", 0)))
            cost_basis = Decimal(str(h.get("cost_basis", 0)))

            holding = HoldingBalance(
                symbol=symbol,
                name=h.get("name", ""),
                units=units,
                cost_basis=cost_basis,
            )

            # Determine market value:
            #   1. market_value_override (from journal data, e.g. superannuation)
            #   2. Live price from price provider
            #   3. Fallback to cost_basis
            mv_override = h.get("market_value_override")
            if mv_override is not None:
                holding.market_value = Decimal(str(mv_override))
                holding.unrealized_gain = holding.market_value - cost_basis
            elif self.price_provider and units > 0:
                current_price = self.price_provider.get_price(symbol, market, price_date)
                if current_price is not None:
                    holding.market_value = quantize_currency(units * current_price)
                    holding.unrealized_gain = holding.market_value - cost_basis
                else:
                    holding.market_value = cost_basis
                    holding.unrealized_gain = ZERO
            else:
                holding.market_value = cost_basis
                holding.unrealized_gain = ZERO

            total_unrealized_gain += holding.unrealized_gain
            acc_balance.holdings.append(holding)

        # Save journal-derived balance before overwriting with holdings data
        journal_balance = acc_balance.balance

        # For investment accounts, use holdings cost_basis as the authoritative balance
        total_cost_basis = sum(h.cost_basis for h in acc_balance.holdings)
        acc_balance.balance = total_cost_basis + total_unrealized_gain

        # Return equity adjustment needed: only gains not already in the journal
        return acc_balance.balance - journal_balance

    def _group_assets_by_type(
            self,
            balances: dict[str, AccountBalance],
            as_of_date: date | None = None,
    ) -> tuple[list[AccountGroup], Decimal]:
        """
        Group asset accounts by sub_type for display.

        Parameters
        ----------
        balances : dict[str, AccountBalance]
            Account balances to group.
        as_of_date : date | None
            Date for price lookup.

        Returns
        -------
        tuple[list[AccountGroup], Decimal]
            (grouped accounts, total equity adjustment for holdings revaluation)
        """
        groups: dict[str, AccountGroup] = {}
        total_equity_adjustment = ZERO

        for acc_balance in balances.values():
            acc_balance.balance = quantize_currency(acc_balance.balance)
            equity_adjustment = self._add_holdings_to_balance(acc_balance, as_of_date)
            total_equity_adjustment += equity_adjustment

            group_name = ASSET_GROUP_MAP.get(acc_balance.sub_type, "Other Assets")

            if group_name not in groups:
                groups[group_name] = AccountGroup(name=group_name)
            groups[group_name].accounts.append(acc_balance)

        for group in groups.values():
            group.accounts.sort(key=lambda x: x.account_name)

        # Sort groups by predefined order
        sorted_groups = sorted(
            groups.values(),
            key=lambda g: ASSET_GROUP_ORDER.index(g.name) if g.name in ASSET_GROUP_ORDER else 999
        )
        return sorted_groups, total_equity_adjustment

    def generate_balance_sheet(self, as_of_date: date) -> BalanceSheet:
        """Generate a Balance Sheet as of a specific date."""
        entries = self._filter_entries_by_date(before_or_equal=as_of_date)
        balances = self._aggregate_balances(entries, include_types=BALANCE_SHEET_TYPES)

        balance_sheet = BalanceSheet(as_of_date=as_of_date)
        balance_sheet.journal_entry_count = len(entries)

        asset_balances = {k: v for k, v in balances.items() if v.account_type == StatementAccountType.ASSET}
        liability_balances = {k: v for k, v in balances.items() if v.account_type == StatementAccountType.LIABILITY}
        equity_balances = {k: v for k, v in balances.items() if v.account_type == StatementAccountType.EQUITY}

        # Group assets and calculate equity adjustment for holdings revaluation
        balance_sheet.assets.groups, total_equity_adjustment = self._group_assets_by_type(
            asset_balances, as_of_date
        )

        # Liabilities as flat list (no grouping)
        for acc_balance in liability_balances.values():
            acc_balance.balance = quantize_currency(acc_balance.balance)
            balance_sheet.liabilities.accounts.append(acc_balance)
        balance_sheet.liabilities.accounts.sort(key=lambda x: x.account_name)

        # Equity as flat list (no grouping)
        for acc_balance in equity_balances.values():
            acc_balance.balance = quantize_currency(acc_balance.balance)
            balance_sheet.equity.accounts.append(acc_balance)
        balance_sheet.equity.accounts.sort(key=lambda x: x.account_key)

        # Add unrealized investment gains not already captured in journal entries
        if total_equity_adjustment != ZERO:
            unrealized_gains_account = AccountBalance(
                account_id=UUID(int=0),
                account_key="unrealized_investment_gains",
                account_name="Unrealized Investment Gains",
                account_type=StatementAccountType.EQUITY,
                balance=quantize_currency(total_equity_adjustment),
            )
            balance_sheet.equity.accounts.append(unrealized_gains_account)

        balance_sheet.calculate_totals()
        return balance_sheet

    def _get_category_from_entry(self, entry: dict) -> str | None:
        """Extract category from journal entry."""
        return entry.get("category")

    def _normalize_income_category(self, category: str | None, description: str) -> str:
        """Normalize category to match IncomeCategory enum values."""
        if category and category in INCOME_CATEGORIES:
            return category

        if category:
            cat_lower = category.lower()
            if "salary" in cat_lower or "wage" in cat_lower:
                return "salary"
            elif "invest" in cat_lower or "dividend" in cat_lower or "interest" in cat_lower:
                return "investment_return"
            elif "tax" in cat_lower and "refund" in cat_lower:
                return "tax_refund"
            elif "cashback" in cat_lower or "rebate" in cat_lower:
                return "cashback"
            elif "gift" in cat_lower:
                return "gift_received"

        return self._fallback_income_category(description)

    def _normalize_expense_category(self, category: str | None, description: str) -> str:
        """Normalize category to match ExpenseCategory enum values."""
        if category and category in EXPENSE_CATEGORIES:
            return category

        if category:
            cat_lower = category.lower()
            if "housing" in cat_lower or "rent" in cat_lower or "mortgage" in cat_lower:
                return "housing"
            elif "utilit" in cat_lower:
                return "utilities"
            elif "grocer" in cat_lower:
                return "groceries"
            elif "transport" in cat_lower:
                return "transport"
            elif "health" in cat_lower or "medical" in cat_lower:
                return "health"
            elif "pet" in cat_lower:
                return "pet"
            elif "dining" in cat_lower or "restaurant" in cat_lower or "cafe" in cat_lower:
                return "dining"
            elif "leisure" in cat_lower or "entertainment" in cat_lower:
                return "leisure"
            elif "holiday" in cat_lower or "travel" in cat_lower:
                return "holidays"
            elif "shopping" in cat_lower:
                return "shopping"
            elif "bless" in cat_lower or "charit" in cat_lower or "tithe" in cat_lower:
                return "bless"

        return self._fallback_expense_category(description)

    def _fallback_income_category(self, description: str) -> str:
        """Categorize income based on description keywords."""
        desc_lower = description.lower()

        if any(kw in desc_lower for kw in ["salary", "payroll", "wage", "pay"]):
            return "salary"
        elif any(kw in desc_lower for kw in ["dividend", "interest", "investment", "capital gain", "distribution"]):
            return "investment_return"
        elif "tax" in desc_lower and "refund" in desc_lower:
            return "tax_refund"
        elif any(kw in desc_lower for kw in ["cashback", "rebate", "refund", "reimbursement"]):
            return "cashback"
        elif "gift" in desc_lower:
            return "gift_received"

        return "other"

    def _fallback_expense_category(self, description: str) -> str:
        """Categorize expense based on description keywords."""
        desc_lower = description.lower()

        if any(kw in desc_lower for kw in ["rent", "mortgage", "property", "strata", "council"]):
            return "housing"
        elif any(kw in desc_lower for kw in
                 ["electric", "gas", "water", "internet", "phone", "mobile", "nbn", "energy"]):
            return "utilities"
        elif any(kw in desc_lower for kw in ["woolworths", "coles", "aldi", "iga", "grocery", "supermarket"]):
            return "groceries"
        elif any(kw in desc_lower for kw in
                 ["restaurant", "cafe", "dining", "uber eats", "doordash", "menulog", "takeaway", "mcdonald", "kfc"]):
            return "dining"
        elif any(kw in desc_lower for kw in
                 ["train", "bus", "opal", "myki", "fuel", "petrol", "parking", "toll", "uber", "didi", "ola"]):
            return "transport"
        elif any(kw in desc_lower for kw in
                 ["medical", "pharmacy", "chemist", "doctor", "dentist", "health", "hospital"]):
            return "health"
        elif any(kw in desc_lower for kw in ["pet", "vet", "petsure", "petbarn"]):
            return "pet"
        elif any(kw in desc_lower for kw in
                 ["netflix", "spotify", "movie", "cinema", "entertainment", "gaming", "subscription"]):
            return "leisure"
        elif any(kw in desc_lower for kw in ["flight", "hotel", "airbnb", "booking", "travel", "holiday", "vacation"]):
            return "holidays"
        elif any(kw in desc_lower for kw in
                 ["amazon", "ebay", "retail", "clothing", "jb hi-fi", "kmart", "target", "big w"]):
            return "shopping"
        elif any(kw in desc_lower for kw in ["donation", "charity", "tithe", "church", "giving"]):
            return "bless"

        return "other"

    def generate_income_statement(
            self,
            start_date: date,
            end_date: date,
            exclude_gifts: bool = True,
            exclude_super: bool = False,
    ) -> IncomeStatement:
        """Generate an Income Statement for a period."""
        entries = self._filter_entries_by_date(after_or_equal=start_date, before_or_equal=end_date)

        income_stmt = IncomeStatement(start_date=start_date, end_date=end_date)
        income_stmt.journal_entry_count = len(entries)

        # Use exact enum values as category keys
        income_categories: dict[str, CategoryTotal] = {}
        expense_categories: dict[str, CategoryTotal] = {}
        gifts_excluded = ZERO

        # Group entries by transaction
        entries_by_txn: dict[str, list[tuple[dict, dict]]] = {}
        for journal_txn, entry in entries:
            txn_id = journal_txn.get("id", "")
            if txn_id not in entries_by_txn:
                entries_by_txn[txn_id] = []
            entries_by_txn[txn_id].append((journal_txn, entry))

        for txn_id, txn_entries in entries_by_txn.items():
            if not txn_entries:
                continue

            journal_txn = txn_entries[0][0]
            description = journal_txn.get("description", "")

            # Skip year-end closing entries (equity transfers, not income/expense)
            source = journal_txn.get("source", "")
            if source in ("year_end_closing", "opening_balance"):
                continue

            # Skip transfer transactions (no equity entries)
            if self._is_transfer_transaction(txn_entries):
                continue

            # Handle gifts
            if exclude_gifts and self._is_gift_transaction(journal_txn):
                for _, entry in txn_entries:
                    classification = entry.get("account_classification", "")
                    if classification == "equity":
                        entry_type = entry.get("entry_type", "").lower()
                        amount = self._parse_amount(entry.get("amount", "0"))
                        if entry_type == "credit":
                            gifts_excluded += amount
                continue

            # Skip super transactions from budget if requested
            if exclude_super:
                is_super_txn = any(
                    e.get("account_key") == "superannuation"
                    for _, e in txn_entries
                )
                if is_super_txn:
                    continue

            # Process equity entries to determine income/expense
            # Only entries to retained_earnings count as income/expense
            # Entries to capital (e.g., capital contributions) are NOT income
            for _, entry in txn_entries:
                classification = entry.get("account_classification", "")
                if classification != "equity":
                    continue

                # Only count retained_earnings entries as income/expense
                # Exception: gifts go to capital but should still appear as income
                account_key = entry.get("account_key", "")
                raw_category = self._get_category_from_entry(entry)
                is_gift_capital = (account_key == "equity_capital" and raw_category == "gift_received")
                if account_key != "equity_retained_earnings" and not is_gift_capital:
                    continue

                entry_type = entry.get("entry_type", "").lower()
                amount = self._parse_amount(entry.get("amount", "0"))
                raw_category = self._get_category_from_entry(entry)

                if entry_type == "credit":  # Income
                    category = self._normalize_income_category(raw_category, description)
                    if category not in income_categories:
                        income_categories[category] = CategoryTotal(category=category)
                    income_categories[category].items.append((description, amount))

                elif entry_type == "debit":  # Expense
                    category = self._normalize_expense_category(raw_category, description)
                    if category not in expense_categories:
                        expense_categories[category] = CategoryTotal(category=category)
                    expense_categories[category].items.append((description, amount))

        income_stmt.gifts_excluded = gifts_excluded

        # Sort categories by total amount descending (highest first)
        income_stmt.income_by_category = sorted(
            income_categories.values(),
            key=lambda cat: cat.calculate_total(),
            reverse=True
        )
        income_stmt.expenses_by_category = sorted(
            expense_categories.values(),
            key=lambda cat: cat.calculate_total(),
            reverse=True
        )

        income_stmt.calculate_totals()
        return income_stmt

    def _is_transfer_transaction(self, txn_entries: list[tuple[dict, dict]]) -> bool:
        """Check if a transaction is a transfer (no equity entries)."""
        for _, entry in txn_entries:
            classification = entry.get("account_classification", "")
            if classification == "equity":
                return False
        return True

    def validate_journal_transactions(self) -> list[str]:
        """Validate journal transactions for consistency."""
        errors = []
        for i, journal_txn in enumerate(self.journal_transactions):
            txn_id = journal_txn.get("id", f"index_{i}")
            is_balanced = journal_txn.get("is_balanced", True)
            total_debits = self._parse_amount(journal_txn.get("total_debits", "0"))
            total_credits = self._parse_amount(journal_txn.get("total_credits", "0"))

            if not is_balanced or abs(total_debits - total_credits) > TOLERANCE:
                errors.append(f"Transaction {txn_id}: Unbalanced - debits={total_debits}, credits={total_credits}")

            for entry in journal_txn.get("entries", []):
                account_key = entry.get("account_key", "")
                if account_key.startswith("unknown_"):
                    errors.append(f"Transaction {txn_id}: Unknown account reference - {account_key}")

        return errors


# %% 8. Serialization Helpers --------------------------------------------------------------------------------
def _account_balance_to_dict(ab: AccountBalance) -> dict:
    result = {
        "account_id": str(ab.account_id),
        "account_key": ab.account_key,
        "account_name": ab.account_name,
        "account_type": ab.account_type.value,
        "sub_type": ab.sub_type,
        "balance": str(ab.balance),
        "debit_total": str(ab.debit_total),
        "credit_total": str(ab.credit_total),
        "entry_count": ab.entry_count,
    }
    if ab.holdings:
        result["holdings"] = [
            {
                "symbol": h.symbol,
                "name": h.name,
                "units": str(h.units),
                "cost_basis": str(h.cost_basis),
                "market_value": str(h.market_value),
                "unrealized_gain": str(h.unrealized_gain),
            }
            for h in ab.holdings
        ]
    if ab.contributing_entries:
        result["contributing_entries"] = ab.contributing_entries
    return result


def _account_group_to_dict(ag: AccountGroup) -> dict:
    return {
        "name": ag.name,
        "accounts": [_account_balance_to_dict(a) for a in ag.accounts],
        "subtotal": str(ag.subtotal),
    }


def _section_to_dict(section: StatementSection) -> dict:
    result = {"name": section.name, "total": str(section.total)}
    if section.groups:
        result["groups"] = [_account_group_to_dict(g) for g in section.groups]
    if section.accounts:
        result["accounts"] = [_account_balance_to_dict(a) for a in section.accounts]
    return result


def _category_total_to_dict(ct: CategoryTotal) -> dict:
    return {
        "category": ct.category,
        "items": [(desc, str(amt)) for desc, amt in ct.items],
        "total": str(ct.total),
    }


def balance_sheet_to_dict(bs: BalanceSheet) -> dict:
    return {
        "statement_type": "balance_sheet",
        "as_of_date": bs.as_of_date.isoformat(),
        "generated_at": bs.generated_at.isoformat(),
        "journal_entry_count": bs.journal_entry_count,
        "is_balanced": bs.is_balanced,
        "assets": _section_to_dict(bs.assets),
        "liabilities": _section_to_dict(bs.liabilities),
        "equity": _section_to_dict(bs.equity),
        "total_assets": str(bs.total_assets),
        "total_liabilities": str(bs.total_liabilities),
        "total_equity": str(bs.total_equity),
        "liabilities_plus_equity": str(bs.liabilities_plus_equity),
        "difference": str(bs.difference),
    }


def income_statement_to_dict(stmt: IncomeStatement) -> dict:
    return {
        "statement_type": "income_statement",
        "start_date": stmt.start_date.isoformat(),
        "end_date": stmt.end_date.isoformat(),
        "generated_at": stmt.generated_at.isoformat(),
        "journal_entry_count": stmt.journal_entry_count,
        "income": _section_to_dict(stmt.income),
        "expenses": _section_to_dict(stmt.expenses),
        "income_by_category": [_category_total_to_dict(c) for c in stmt.income_by_category],
        "expenses_by_category": [_category_total_to_dict(c) for c in stmt.expenses_by_category],
        "total_income": str(stmt.total_income),
        "total_expenses": str(stmt.total_expenses),
        "net_income": str(stmt.net_income),
        "gifts_excluded": str(stmt.gifts_excluded),
    }