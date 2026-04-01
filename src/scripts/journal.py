#!/usr/bin/env python3
# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                                  Scripts - Journal                                                   #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Generate double-entry journal entries from enriched and manual transactions.

This script converts enriched bank transactions and manual entries (investments,
loans, balance adjustments) into proper double-entry journal entries for financial
statement generation.

Usage
-----
    pf journal                          # Generate journal entries from all sources
    pf journal --bank-only              # Process only bank transactions
    pf journal --validate               # Validate journal entries

    # Investment transactions
    pf journal add buy --account equities --symbol VGS --units 10 --price 105.50 --fee 3.00
    pf journal add sell --account equities --symbol VGS --units 5 --price 110.00 --fee 3.00
    pf journal add units --account crypto --symbol SOL --units 65.2  # staking adjustment
    pf journal add dividend --account equities --symbol VGS --amount 45.50

    # Capital contributions / investment additions
    pf journal add capital --account crypto --symbol BTC --units 0.5 --price 95000
    pf journal add capital --account crypto --symbol BTC --units 0.5  # auto-fetch price
    pf journal add capital --account crypto --symbol ETH --units 2 --from anz_everyday

    # Loan transactions
    pf journal add loan-payment --account student_loan --amount 500.00
    pf journal add loan-adjust --account student_loan --new-balance 28500 --reason "Indexation"

    # Balance adjustments
    pf journal add adjust --account superannuation --balance 45000 --reason "Quarterly update"
    pf journal add opening-balance --account equities --balance 0

    # Year-end closing
    pf journal close-year --year 2024   # Transfer retained earnings to capital

    # View data
    pf journal list                     # List manual transactions
    pf journal holdings                 # Show investment holdings
    pf journal delete --index 0         # Delete a manual transaction

Capital Contribution Command
----------------------------
The `add capital` command records investment holdings with flexible credit options:

    pf journal add capital [options]

Options:
    --account, -a       Asset account (required): crypto, equities, superannuation
    --symbol, -s        Ticker symbol: BTC, ETH, SOL, VGS, AAPL, etc.
    --units, -u         Number of units
    --price, -p         Price per unit (auto-fetched if omitted, requires yfinance)
    --amount            Total value (alternative to units * price)
    --from              Credit account:
                          - Omit or 'capital' → DR asset / CR equity_capital
                          - Bank account      → DR asset / CR bank (regular buy)
    --fee, -f           Transaction fee (only with --from bank)
    --date, -d          Transaction date (YYYY-MM-DD, default: today)
    --asset-class       etf, stock, crypto, managed_fund (default: crypto)
    --market            Market: CRYPTO, ASX, NYSE, etc. (default: CRYPTO)
    --name              Full investment name
    --description       Custom description
    --notes             Additional notes
    --yes, -y           Skip confirmation prompt

Examples:
    # Record existing crypto as capital contribution (no bank debit)
    pf journal add capital -a crypto -s BTC -u 0.5 -p 95000

    # Auto-fetch current price (requires: pip install yfinance)
    pf journal add capital -a crypto -s ETH -u 2.5

    # Regular buy from bank account
    pf journal add capital -a crypto -s SOL -u 50 -p 200 --from anz_everyday

    # With historical date
    pf journal add capital -a crypto -s BTC -u 1.0 -p 60000 -d 2024-01-15

Journal Entry Logic:
    --from omitted/capital:  DR asset / CR equity_capital  (capital contribution)
    --from anz_everyday:     DR asset / CR anz_everyday    (regular purchase)

Data Pipeline
-------------
    1. PDF Statement  →  TransactionRaw   (pf import)
    2. TransactionRaw →  Transaction      (pf enrich)
    3. Transaction    →  Journal Entry    (this script)
    4. Journal Entry  →  Statements       (pf report)
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4, uuid5

import yaml

# Project root configuration
SCRIPT_PATH = Path(__file__).resolve()
PROJECT_ROOT = SCRIPT_PATH.parents[2]
SRC_DIR = PROJECT_ROOT / "src"
sys.path.insert(0, str(SRC_DIR))

from finance.models.account import AccountType
from finance.services.journal import (
    DoubleEntryConverter,
    EntryType,
    JournalEntry,
    JournalSource,
    JournalTransaction,
    LiabilityAccountConfig,
    is_double_entry_required,
)
from finance.models.manual import (
    ManualTransaction,
    ManualTransactionType,
    InvestmentDetails,
    LoanDetails,
    manual_transaction_to_dict,
    dict_to_manual_transaction,
)
from finance.services.holdings import (
    Holding,
    AccountHoldings,
    HoldingsRegistry,
    holding_to_dict,
    dict_to_holding,
    account_holdings_to_dict,
    dict_to_account_holdings,
)
from utils.ui import Console, fmt_count, fmt_money, fmt_label, truncate_path


# %% 2. Constants --------------------------------------------------------------------------------------------
NAMESPACE_ACCOUNTS = UUID("12345678-1234-5678-1234-567812345678")

DATA_DIR = PROJECT_ROOT / "data"
CONFIG_DIR = SRC_DIR / "config"

TRANSACTIONS_ENRICHED_FILE = DATA_DIR / "enriched" / "transactions_enriched.json"
JOURNAL_OUTPUT_FILE = DATA_DIR / "enriched" / "journal_transactions.json"
MANUAL_TRANSACTIONS_FILE = DATA_DIR / "enriched" / "manual_transactions.json"
HOLDINGS_FILE = DATA_DIR / "enriched" / "holdings.json"
ACCOUNTS_FILE = CONFIG_DIR / "accounts.yaml"

ZERO = Decimal("0")

# Console instance
console = Console()


# %% 3. Data Loading/Saving ----------------------------------------------------------------------------------
def load_enriched_transactions(path: Path) -> list[dict]:
    """Load enriched transactions from JSON file."""
    if not path.exists():
        raise FileNotFoundError(f"Enriched transactions not found: {path}")

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, dict):
        return data.get("transactions", [])
    return data


def load_manual_transactions() -> list[ManualTransaction]:
    """Load manual transactions from JSON file."""
    if not MANUAL_TRANSACTIONS_FILE.exists():
        return []

    with open(MANUAL_TRANSACTIONS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    transactions = data.get("transactions", []) if isinstance(data, dict) else data
    return [dict_to_manual_transaction(t) for t in transactions]


def save_manual_transactions(transactions: list[ManualTransaction]) -> None:
    """Save manual transactions to JSON file."""
    MANUAL_TRANSACTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)

    data = {
        "metadata": {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "transaction_count": len(transactions),
        },
        "transactions": [manual_transaction_to_dict(t) for t in transactions],
    }

    with open(MANUAL_TRANSACTIONS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_holdings() -> dict[str, AccountHoldings]:
    """Load holdings from JSON file."""
    if not HOLDINGS_FILE.exists():
        return {}

    with open(HOLDINGS_FILE, "r", encoding="utf-8") as f:
        content = f.read().strip()
        if not content:
            return {}
        data = json.loads(content)

    result = {}
    for account_key, account_data in data.items():
        holdings = []
        for h in account_data.get("holdings", []):
            holdings.append(
                Holding(
                    symbol=h["symbol"],
                    name=h.get("name", ""),
                    asset_class=h.get("asset_class", "etf"),
                    market=h.get("market", "ASX"),
                    units=Decimal(str(h.get("units", 0))),
                    cost_basis=Decimal(str(h.get("cost_basis", 0))),
                    fees_paid=Decimal(str(h.get("fees_paid", 0))),
                    first_purchase=date.fromisoformat(h["first_purchase"]) if h.get("first_purchase") else None,
                )
            )

        result[account_key] = AccountHoldings(
            account_key=account_key,
            holdings=holdings,
            cash_balance=Decimal(str(account_data.get("cash_balance", 0))),
        )

    return result


def save_holdings(holdings: dict[str, AccountHoldings]) -> None:
    """Save holdings to JSON file."""
    HOLDINGS_FILE.parent.mkdir(parents=True, exist_ok=True)

    data = {key: account_holdings_to_dict(ah) for key, ah in holdings.items()}

    with open(HOLDINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_accounts_config() -> dict:
    """Load account configuration from YAML."""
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


def get_account_id(account_key: str) -> UUID:
    """Generate a deterministic UUID for an account."""
    return uuid5(NAMESPACE_ACCOUNTS, account_key)


# %% 4. Transaction Reconstruction ---------------------------------------------------------------------------
class SimpleTransaction:
    """Simple container to hold transaction data for double-entry conversion."""

    def __init__(self, data: dict):
        self._data = data
        self.transaction_raw = self._build_raw(data.get("transaction_raw", data))
        self.enrichment = self._build_enrichment(data.get("enrichment"))

    def _build_raw(self, raw_data: dict) -> Any:
        if not raw_data:
            return None

        raw = type("TransactionRaw", (), {})()
        raw.id = UUID(raw_data["id"]) if "id" in raw_data else None
        raw.date = self._parse_date(raw_data.get("date"))
        raw.amount = Decimal(str(raw_data.get("amount", "0")))
        raw.direction = type("Direction", (), {"value": raw_data.get("direction", "outflow")})()
        raw.account_id = UUID(raw_data["account_id"]) if "account_id" in raw_data else None
        raw.description = raw_data.get("description", "")
        raw.transfer_link_id = UUID(raw_data["transfer_link_id"]) if raw_data.get("transfer_link_id") else None
        raw.account_name = raw_data.get("account_name", "")
        raw.transfer_counterpart_account_name = raw_data.get("transfer_counterpart_account_name", "")
        raw.transfer_counterpart_account_id = (
            UUID(raw_data["transfer_counterpart_account_id"])
            if raw_data.get("transfer_counterpart_account_id")
            else None
        )

        return raw

    def _build_enrichment(self, enrich_data: dict | None) -> Any:
        if not enrich_data:
            return None

        enrich = type("Enrichment", (), {})()
        enrich.transaction_id = UUID(enrich_data["transaction_id"]) if "transaction_id" in enrich_data else None
        enrich.description = enrich_data.get("description", "")
        enrich.transaction_type = type("TxnType", (), {"value": enrich_data.get("transaction_type", "")})() if enrich_data.get("transaction_type") else None
        enrich.category = enrich_data.get("category")
        enrich.counterparty_id = UUID(enrich_data["counterparty_id"]) if enrich_data.get("counterparty_id") else None
        enrich.from_account_id = UUID(enrich_data["from_account_id"]) if enrich_data.get("from_account_id") else None
        enrich.to_account_id = UUID(enrich_data["to_account_id"]) if enrich_data.get("to_account_id") else None

        return enrich

    @staticmethod
    def _parse_date(date_str: str | None) -> date | None:
        if not date_str:
            return None
        if isinstance(date_str, date):
            return date_str
        try:
            return datetime.fromisoformat(date_str.replace("Z", "+00:00")).date()
        except (ValueError, AttributeError):
            return None


# %% 5. Account Registry Building ----------------------------------------------------------------------------
def build_account_registry_from_transactions(transactions: list[dict]) -> dict:
    """Build an account registry from transaction data."""
    accounts = {}
    seen_ids: set[str] = set()
    accounts_by_id: dict[str, Any] = {}

    for txn in transactions:
        raw_data = txn.get("transaction_raw", txn)

        account_id = raw_data.get("account_id") or txn.get("account_id")
        account_name = raw_data.get("account_name") or txn.get("account_name", "")

        if account_id and account_id not in seen_ids:
            seen_ids.add(account_id)
            key = account_name.lower().replace(" - ", "_").replace(" ", "_") if account_name else f"account_{account_id[:8]}"

            acc_obj = type("Account", (), {})()
            acc_obj.id = UUID(account_id) if isinstance(account_id, str) else account_id
            acc_obj.key = key
            acc_obj.name = account_name or key.replace("_", " ").title()
            acc_obj.account_type = type("AccountType", (), {"value": "asset"})()

            accounts[key] = acc_obj
            accounts_by_id[account_id] = acc_obj

        counterpart_id = raw_data.get("transfer_counterpart_account_id") or txn.get("transfer_counterpart_account_id")
        counterpart_name = raw_data.get("transfer_counterpart_account_name") or txn.get("transfer_counterpart_account_name", "")

        if counterpart_id and counterpart_id not in seen_ids:
            seen_ids.add(counterpart_id)
            key = counterpart_name.lower().replace(" - ", "_").replace(" ", "_") if counterpart_name else f"account_{counterpart_id[:8]}"

            acc_obj = type("Account", (), {})()
            acc_obj.id = UUID(counterpart_id) if isinstance(counterpart_id, str) else counterpart_id
            acc_obj.key = key
            acc_obj.name = counterpart_name or key.replace("_", " ").title()
            acc_obj.account_type = type("AccountType", (), {"value": "asset"})()

            accounts[key] = acc_obj
            accounts_by_id[counterpart_id] = acc_obj

    return accounts


# %% 6. Journal Serialization --------------------------------------------------------------------------------
def journal_to_dict(journal: JournalTransaction) -> dict:
    """Convert JournalTransaction to JSON-serializable dict."""
    return {
        "id": str(journal.id),
        "source_transaction_id": str(journal.source_transaction_id) if journal.source_transaction_id else None,
        "source": journal.source.value,
        "transaction_date": journal.transaction_date.isoformat(),
        "posted_date": journal.posted_date.isoformat(),
        "description": journal.description,
        "total_debits": str(journal.total_debits),
        "total_credits": str(journal.total_credits),
        "is_balanced": journal.is_balanced,
        "created_at": journal.created_at.isoformat(),
        "entries": [entry_to_dict(e) for e in journal.entries],
    }


def entry_to_dict(entry: JournalEntry) -> dict:
    """Convert JournalEntry to JSON-serializable dict."""
    return {
        "id": str(entry.id),
        "journal_transaction_id": str(entry.journal_transaction_id),
        "account_id": str(entry.account_id),
        "account_key": entry.account_key,
        "account_classification": entry.account_classification.value,
        "entry_type": entry.entry_type.value,
        "amount": str(entry.amount),
        "signed_amount": str(entry.signed_amount),
        "entry_date": entry.entry_date.isoformat(),
        "description": entry.description,
        "category": entry.category,
    }


def save_journal_transactions(journals: list[JournalTransaction], metadata: dict | None = None) -> None:
    """Save journal transactions to JSON file."""
    output = {
        "metadata": {
            "generated_at": datetime.now().isoformat(),
            "transaction_count": len(journals),
            "entry_count": sum(len(j.entries) for j in journals),
            **(metadata or {}),
        },
        "journal_transactions": [journal_to_dict(j) for j in journals],
    }

    JOURNAL_OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(JOURNAL_OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)


# %% 7. Manual Transaction Processing ------------------------------------------------------------------------
def process_manual_to_journal(
    txn: ManualTransaction,
    accounts: dict,
    equity_key: str = "equity_retained_earnings",
    account_balances: dict[str, Decimal] | None = None,
) -> JournalTransaction | None:
    """Convert a manual transaction to a journal transaction."""
    txn_id = uuid5(NAMESPACE_ACCOUNTS, f"manual_{txn.id}")
    txn_date = txn.date
    amount = txn.amount
    description = txn.description
    txn_type = txn.transaction_type.value

    # Get account IDs
    account_id = get_account_id(txn.account_key)
    account_key = txn.account_key
    counterpart_id = get_account_id(txn.counterpart_account_key) if txn.counterpart_account_key else None
    counterpart_key = txn.counterpart_account_key

    # Get equity account
    equity_id = get_account_id(equity_key)

    # Determine account classification
    account_class = _get_account_classification(account_key, accounts)

    entries = []

    if txn_type == "investment_buy":
        # DR Investment Asset, CR Cash Asset
        entries = [
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=account_id,
                account_key=account_key,
                account_classification=AccountType.ASSET,
                entry_type=EntryType.DEBIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Investment purchase: {description}",
                category="investment",
            ),
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=counterpart_id or equity_id,
                account_key=counterpart_key or equity_key,
                account_classification=AccountType.ASSET if counterpart_key else AccountType.EQUITY,
                entry_type=EntryType.CREDIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Investment purchase payment: {description}",
                category="investment",
            ),
        ]

    elif txn_type == "investment_sell":
        # DR Cash Asset, CR Investment Asset
        entries = [
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=counterpart_id or equity_id,
                account_key=counterpart_key or equity_key,
                account_classification=AccountType.ASSET if counterpart_key else AccountType.EQUITY,
                entry_type=EntryType.DEBIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Investment sale proceeds: {description}",
                category="investment",
            ),
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=account_id,
                account_key=account_key,
                account_classification=AccountType.ASSET,
                entry_type=EntryType.CREDIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Investment sale: {description}",
                category="investment",
            ),
        ]

    elif txn_type == "investment_dividend":
        # DR Cash Asset, CR Equity (income)
        entries = [
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=counterpart_id or account_id,
                account_key=counterpart_key or account_key,
                account_classification=AccountType.ASSET,
                entry_type=EntryType.DEBIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Dividend received: {description}",
                category="investment_return",
            ),
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=equity_id,
                account_key=equity_key,
                account_classification=AccountType.EQUITY,
                entry_type=EntryType.CREDIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Dividend income: {description}",
                category="investment_return",
            ),
        ]

    elif txn_type == "loan_payment":
        # DR Liability (decrease), CR Asset (cash out)
        entries = [
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=account_id,
                account_key=account_key,
                account_classification=AccountType.LIABILITY,
                entry_type=EntryType.DEBIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Loan payment: {description}",
                category="loan_payment",
            ),
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=counterpart_id or equity_id,
                account_key=counterpart_key or equity_key,
                account_classification=AccountType.ASSET if counterpart_key else AccountType.EQUITY,
                entry_type=EntryType.CREDIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Loan payment from cash: {description}",
                category="loan_payment",
            ),
        ]

    elif txn_type == "loan_adjustment":
        # For indexation: DR Equity (expense), CR Liability (increase)
        entries = [
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=equity_id,
                account_key=equity_key,
                account_classification=AccountType.EQUITY,
                entry_type=EntryType.DEBIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Loan adjustment expense: {description}",
                category="loan_interest",
            ),
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=account_id,
                account_key=account_key,
                account_classification=AccountType.LIABILITY,
                entry_type=EntryType.CREDIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Loan balance adjustment: {description}",
                category="loan_interest",
            ),
        ]

    elif txn_type == "balance_adjustment":
        # amount holds the TARGET balance; compute delta from current book value
        target_balance = amount
        current_balance = (account_balances or {}).get(account_key, ZERO)
        delta = target_balance - current_balance

        if delta == ZERO:
            return None  # already at target

        asset_class = account_class or AccountType.ASSET

        if account_key == "superannuation":
            return None  # super gains tracked via holdings, not journal
        else:
            adj_equity_key = equity_key
            adj_equity_id = equity_id
            adj_category = "investment_return"

        if delta > ZERO:
            # Balance needs to increase: DR Asset, CR Equity
            entries = [
                JournalEntry(
                    journal_transaction_id=txn_id,
                    account_id=account_id,
                    account_key=account_key,
                    account_classification=asset_class,
                    entry_type=EntryType.DEBIT,
                    amount=delta,
                    entry_date=txn_date,
                    description=f"Balance adjustment: {description}",
                    category=adj_category,
                ),
                JournalEntry(
                    journal_transaction_id=txn_id,
                    account_id=adj_equity_id,
                    account_key=adj_equity_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.CREDIT,
                    amount=delta,
                    entry_date=txn_date,
                    description=f"Balance adjustment offset: {description}",
                    category=adj_category,
                ),
            ]
        else:
            # Balance needs to decrease: CR Asset, DR Equity
            abs_delta = abs(delta)
            entries = [
                JournalEntry(
                    journal_transaction_id=txn_id,
                    account_id=account_id,
                    account_key=account_key,
                    account_classification=asset_class,
                    entry_type=EntryType.CREDIT,
                    amount=abs_delta,
                    entry_date=txn_date,
                    description=f"Balance adjustment: {description}",
                    category=adj_category,
                ),
                JournalEntry(
                    journal_transaction_id=txn_id,
                    account_id=adj_equity_id,
                    account_key=adj_equity_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.DEBIT,
                    amount=abs_delta,
                    entry_date=txn_date,
                    description=f"Balance adjustment offset: {description}",
                    category=adj_category,
                ),
            ]

    elif txn_type == "opening_balance":
        is_liability = account_class == AccountType.LIABILITY

        if is_liability:
            entries = [
                JournalEntry(
                    journal_transaction_id=txn_id,
                    account_id=account_id,
                    account_key=account_key,
                    account_classification=AccountType.LIABILITY,
                    entry_type=EntryType.CREDIT,
                    amount=amount,
                    entry_date=txn_date,
                    description="Opening balance",
                    category="opening_balance",
                ),
                JournalEntry(
                    journal_transaction_id=txn_id,
                    account_id=equity_id,
                    account_key=equity_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.DEBIT,
                    amount=amount,
                    entry_date=txn_date,
                    description="Opening balance offset",
                    category="opening_balance",
                ),
            ]
        else:
            entries = [
                JournalEntry(
                    journal_transaction_id=txn_id,
                    account_id=account_id,
                    account_key=account_key,
                    account_classification=account_class or AccountType.ASSET,
                    entry_type=EntryType.DEBIT,
                    amount=amount,
                    entry_date=txn_date,
                    description="Opening balance",
                    category="opening_balance",
                ),
                JournalEntry(
                    journal_transaction_id=txn_id,
                    account_id=equity_id,
                    account_key=equity_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.CREDIT,
                    amount=amount,
                    entry_date=txn_date,
                    description="Opening balance offset",
                    category="opening_balance",
                ),
            ]

    elif txn_type == "capital_contribution":
        # Capital contribution: DR Asset, CR Capital (not Retained Earnings)
        # Used for recording existing holdings/assets as capital contributions (like gifts)
        capital_key = "equity_capital"
        capital_id = get_account_id(capital_key)

        entries = [
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=account_id,
                account_key=account_key,
                account_classification=account_class or AccountType.ASSET,
                entry_type=EntryType.DEBIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Capital contribution: {description}",
                category="capital_contribution",
            ),
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=capital_id,
                account_key=capital_key,
                account_classification=AccountType.EQUITY,
                entry_type=EntryType.CREDIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Capital contribution: {description}",
                category="capital_contribution",
            ),
        ]

    elif txn_type == "super_contribution":
        # Super contribution: DR Superannuation (asset), CR Retained Earnings (income)
        # This is INCOME (like salary) - employer/salary sacrifice contributions
        retained_earnings_key = "equity_retained_earnings"
        retained_earnings_id = get_account_id(retained_earnings_key)

        entries = [
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=account_id,
                account_key=account_key,
                account_classification=account_class or AccountType.ASSET,
                entry_type=EntryType.DEBIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Super contribution: {description}",
                category="salary",
            ),
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=retained_earnings_id,
                account_key=retained_earnings_key,
                account_classification=AccountType.EQUITY,
                entry_type=EntryType.CREDIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Super contribution income: {description}",
                category="salary",
            ),
        ]

    elif txn_type == "super_earnings":
        # Super earnings: DR Superannuation (asset), CR Capital (NOT income)
        # Investment returns go to equity (capital), NOT the income statement
        capital_key = "equity_capital"
        capital_id = get_account_id(capital_key)

        entries = [
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=account_id,
                account_key=account_key,
                account_classification=account_class or AccountType.ASSET,
                entry_type=EntryType.DEBIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Super earnings: {description}",
                category="investment_return",
            ),
            JournalEntry(
                journal_transaction_id=txn_id,
                account_id=capital_id,
                account_key=capital_key,
                account_classification=AccountType.EQUITY,
                entry_type=EntryType.CREDIT,
                amount=amount,
                entry_date=txn_date,
                description=f"Super earnings: {description}",
                category="investment_return",
            ),
        ]

    elif txn_type == "year_end_closing":
        # Year-end closing entry: transfer retained earnings to capital
        # account_key should be equity_retained_earnings
        # counterpart_account_key should be equity_capital
        capital_key = txn.counterpart_account_key or "equity_capital"
        capital_id = get_account_id(capital_key)

        # Amount is always positive; the direction depends on whether RE is profit or loss
        # For closing a profit (positive RE): DR Retained Earnings, CR Capital
        # For closing a loss (negative RE): DR Capital, CR Retained Earnings
        # Check description to determine direction
        is_profit = "profit" in description.lower()

        if is_profit:
            # Profit: DR Retained Earnings (decrease), CR Capital (increase)
            entries = [
                JournalEntry(
                    journal_transaction_id=txn_id,
                    account_id=account_id,
                    account_key=account_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.DEBIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=f"Year-end closing: {description}",
                    category="year_end_closing",
                ),
                JournalEntry(
                    journal_transaction_id=txn_id,
                    account_id=capital_id,
                    account_key=capital_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.CREDIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=f"Year-end closing: {description}",
                    category="year_end_closing",
                ),
            ]
        else:
            # Loss: DR Capital (decrease), CR Retained Earnings (increase)
            entries = [
                JournalEntry(
                    journal_transaction_id=txn_id,
                    account_id=capital_id,
                    account_key=capital_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.DEBIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=f"Year-end closing: {description}",
                    category="year_end_closing",
                ),
                JournalEntry(
                    journal_transaction_id=txn_id,
                    account_id=account_id,
                    account_key=account_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.CREDIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=f"Year-end closing: {description}",
                    category="year_end_closing",
                ),
            ]

    if not entries:
        return None

    # Use appropriate source based on transaction type
    source = JournalSource.YEAR_END_CLOSING if txn_type == "year_end_closing" else JournalSource.MANUAL

    return JournalTransaction(
        id=txn_id,
        source_transaction_id=txn_id,
        source=source,
        transaction_date=txn_date,
        posted_date=txn_date,
        description=description,
        entries=entries,
    )


def _get_account_classification(account_key: str | None, accounts: dict) -> AccountType | None:
    """Get account classification from accounts registry."""
    if not account_key:
        return None

    acc = accounts.get(account_key)
    if acc:
        acc_type = getattr(acc, "account_type", None)
        if acc_type:
            type_value = getattr(acc_type, "value", str(acc_type))
            try:
                return AccountType(type_value)
            except ValueError:
                pass

    if "loan" in account_key or "debt" in account_key:
        return AccountType.LIABILITY
    elif "equity" in account_key or "capital" in account_key or "earnings" in account_key:
        return AccountType.EQUITY
    else:
        return AccountType.ASSET


# %% 8. Transaction Creation Helpers -------------------------------------------------------------------------
def create_investment_buy(
    account_key: str, symbol: str, units: Decimal, price: Decimal, fee: Decimal,
    from_account: str, txn_date: date, name: str = "", asset_class: str = "etf",
    market: str = "ASX", notes: str = "",
) -> ManualTransaction:
    """Create an investment purchase transaction."""
    total = (units * price) + fee
    investment = InvestmentDetails(
        symbol=symbol.upper(), name=name, asset_class=asset_class, market=market,
        units=units, unit_price=price, fees=fee,
    )
    return ManualTransaction(
        transaction_type=ManualTransactionType.INVESTMENT_BUY,
        date=txn_date, account_key=account_key, counterpart_account_key=from_account,
        amount=total, description=f"Buy {units} {symbol.upper()} @ ${price:.2f}",
        investment=investment, notes=notes,
    )


def create_investment_sell(
    account_key: str, symbol: str, units: Decimal, price: Decimal, fee: Decimal,
    to_account: str, txn_date: date, notes: str = "",
) -> ManualTransaction:
    """Create an investment sale transaction."""
    net = (units * price) - fee
    investment = InvestmentDetails(symbol=symbol.upper(), units=units, unit_price=price, fees=fee)
    return ManualTransaction(
        transaction_type=ManualTransactionType.INVESTMENT_SELL,
        date=txn_date, account_key=account_key, counterpart_account_key=to_account,
        amount=net, description=f"Sell {units} {symbol.upper()} @ ${price:.2f}",
        investment=investment, notes=notes,
    )


def create_unit_adjustment(
    account_key: str, symbol: str, new_units: Decimal,
    txn_date: date, notes: str = "",
) -> ManualTransaction:
    """Create a unit adjustment transaction (e.g., staking rewards). Zero-cost, cost basis unchanged."""
    investment = InvestmentDetails(symbol=symbol.upper(), units=new_units, unit_price=ZERO, fees=ZERO)
    return ManualTransaction(
        transaction_type=ManualTransactionType.INVESTMENT_UNIT_ADJUST,
        date=txn_date, account_key=account_key, amount=ZERO,
        description=f"Adjust {symbol.upper()} units to {new_units}",
        investment=investment, notes=notes,
    )


def create_dividend(
    account_key: str, symbol: str, amount: Decimal, to_account: str, txn_date: date, notes: str = "",
) -> ManualTransaction:
    """Create a dividend receipt transaction."""
    investment = InvestmentDetails(symbol=symbol.upper(), units=ZERO, unit_price=ZERO, fees=ZERO)
    return ManualTransaction(
        transaction_type=ManualTransactionType.INVESTMENT_DIVIDEND,
        date=txn_date, account_key=account_key, counterpart_account_key=to_account,
        amount=amount, description=f"Dividend from {symbol.upper()}",
        investment=investment, notes=notes,
    )


def create_loan_payment(
    account_key: str, amount: Decimal, from_account: str, txn_date: date, notes: str = "",
) -> ManualTransaction:
    """Create a loan payment transaction."""
    return ManualTransaction(
        transaction_type=ManualTransactionType.LOAN_PAYMENT,
        date=txn_date, account_key=account_key, counterpart_account_key=from_account,
        amount=amount, description="Loan payment", notes=notes,
    )


def create_loan_adjustment(
    account_key: str, previous_balance: Decimal, new_balance: Decimal,
    txn_date: date, reason: str = "", notes: str = "",
) -> ManualTransaction:
    """Create a loan balance adjustment transaction."""
    adjustment = new_balance - previous_balance
    loan = LoanDetails(previous_balance=previous_balance, new_balance=new_balance, reason=reason)
    return ManualTransaction(
        transaction_type=ManualTransactionType.LOAN_ADJUSTMENT,
        date=txn_date, account_key=account_key, amount=abs(adjustment),
        description=f"Loan adjustment: {reason}" if reason else "Loan adjustment",
        loan=loan, notes=notes,
    )


def create_balance_adjustment(
    account_key: str, new_balance: Decimal, txn_date: date, reason: str = "", notes: str = "",
) -> ManualTransaction:
    """Create a general balance adjustment transaction."""
    return ManualTransaction(
        transaction_type=ManualTransactionType.BALANCE_ADJUSTMENT,
        date=txn_date, account_key=account_key, amount=new_balance,
        description=f"Balance adjustment: {reason}" if reason else "Balance adjustment", notes=notes,
    )


def create_opening_balance(
    account_key: str, balance: Decimal, txn_date: date, notes: str = "",
) -> ManualTransaction:
    """Create an opening balance transaction."""
    return ManualTransaction(
        transaction_type=ManualTransactionType.OPENING_BALANCE,
        date=txn_date, account_key=account_key, amount=balance,
        description="Opening balance", notes=notes,
    )


def create_capital_contribution(
    account_key: str,
    amount: Decimal,
    txn_date: date,
    description: str = "",
    symbol: str | None = None,
    units: Decimal | None = None,
    unit_price: Decimal | None = None,
    name: str = "",
    asset_class: str = "crypto",
    market: str = "CRYPTO",
    notes: str = "",
) -> ManualTransaction:
    """
    Create a capital contribution transaction.

    This records an asset received as a capital contribution (like a gift),
    credited to Capital instead of Retained Earnings. Useful for recording
    existing holdings that weren't purchased through tracked accounts.

    Parameters
    ----------
    account_key : str
        The asset account receiving the contribution (e.g., 'crypto').
    amount : Decimal
        The value of the contribution.
    txn_date : date
        The date of the contribution.
    description : str
        Description of the contribution.
    symbol : str | None
        Ticker symbol if this is an investment (e.g., 'BTC', 'ETH').
    units : Decimal | None
        Number of units if this is an investment.
    unit_price : Decimal | None
        Price per unit (for cost basis tracking).
    name : str
        Full name of the investment.
    asset_class : str
        Type of asset (default: 'crypto').
    market : str
        Market identifier (default: 'CRYPTO').
    notes : str
        Additional notes.

    Returns
    -------
    ManualTransaction
        The capital contribution transaction.
    """
    investment = None
    if symbol:
        investment = InvestmentDetails(
            symbol=symbol.upper(),
            name=name,
            asset_class=asset_class,
            market=market,
            units=units or ZERO,
            unit_price=unit_price or ZERO,
            fees=ZERO,
        )

    if not description:
        if symbol and units:
            description = f"{units} {symbol.upper()} (capital contribution)"
        else:
            description = "Capital contribution"

    return ManualTransaction(
        transaction_type=ManualTransactionType.CAPITAL_CONTRIBUTION,
        date=txn_date,
        account_key=account_key,
        amount=amount,
        description=description,
        investment=investment,
        notes=notes,
    )


def create_super_contribution(
    account_key: str,
    amount: Decimal,
    txn_date: date,
    description: str = "",
    notes: str = "",
) -> ManualTransaction:
    """
    Create a superannuation contribution transaction.

    This records a super contribution as income, credited to Retained Earnings.
    Use for employer contributions, salary sacrifice, or personal contributions
    that should be treated as income.

    Parameters
    ----------
    account_key : str
        The superannuation account (e.g., 'superannuation').
    amount : Decimal
        The contribution amount.
    txn_date : date
        The date of the contribution.
    description : str
        Description of the contribution.
    notes : str
        Additional notes.

    Returns
    -------
    ManualTransaction
        The super contribution transaction.
    """
    if not description:
        description = "Superannuation contribution"

    return ManualTransaction(
        transaction_type=ManualTransactionType.SUPER_CONTRIBUTION,
        date=txn_date,
        account_key=account_key,
        amount=amount,
        description=description,
        notes=notes,
    )


def create_super_earnings(
    account_key: str,
    amount: Decimal,
    txn_date: date,
    description: str = "",
    notes: str = "",
) -> ManualTransaction:
    """
    Create a superannuation earnings transaction.

    This records investment returns within superannuation as income,
    credited to Retained Earnings.

    Parameters
    ----------
    account_key : str
        The superannuation account (e.g., 'superannuation').
    amount : Decimal
        The earnings amount.
    txn_date : date
        The date of the earnings.
    description : str
        Description of the earnings.
    notes : str
        Additional notes.

    Returns
    -------
    ManualTransaction
        The super earnings transaction.
    """
    if not description:
        description = "Superannuation earnings"

    return ManualTransaction(
        transaction_type=ManualTransactionType.SUPER_EARNINGS,
        date=txn_date,
        account_key=account_key,
        amount=amount,
        description=description,
        notes=notes,
    )


def create_year_end_closing(
    year: int,
    retained_earnings_balance: Decimal,
    closing_date: date | None = None,
    retained_earnings_key: str = "equity_retained_earnings",
    capital_key: str = "equity_capital",
    notes: str = "",
) -> ManualTransaction | None:
    """
    Create a year-end closing entry to transfer retained earnings to capital.

    This zeros out retained earnings for the year and transfers the balance
    to capital, so that retained earnings tracks only the current year's
    profit/loss.

    Parameters
    ----------
    year : int
        The year being closed.
    retained_earnings_balance : Decimal
        The retained earnings balance at year end (can be positive or negative).
    closing_date : date | None
        The date for the closing entry (defaults to Jan 1 of next year).
    retained_earnings_key : str
        The account key for retained earnings.
    capital_key : str
        The account key for capital.
    notes : str
        Additional notes.

    Returns
    -------
    ManualTransaction | None
        The closing entry transaction, or None if balance is zero.
    """
    if retained_earnings_balance == ZERO:
        return None

    # Default closing date is December 31 of the year being closed
    if closing_date is None:
        closing_date = date(year, 12, 31)

    # Amount is always positive
    amount = abs(retained_earnings_balance)

    description = f"Close {year} retained earnings to capital"
    if retained_earnings_balance > ZERO:
        description = f"Close {year} profit (${amount:,.2f}) to capital"
    else:
        description = f"Close {year} loss (${amount:,.2f}) to capital"

    return ManualTransaction(
        transaction_type=ManualTransactionType.YEAR_END_CLOSING,
        date=closing_date,
        account_key=retained_earnings_key,
        counterpart_account_key=capital_key,
        amount=amount,
        description=description,
        notes=notes or f"Year-end closing for {year}",
    )


# %% 9. Year-End Closing Helpers -----------------------------------------------------------------------------
def calculate_retained_earnings_for_year(
    journals: list[JournalTransaction],
    year: int,
    retained_earnings_key: str = "equity_retained_earnings",
) -> Decimal:
    """
    Calculate the retained earnings balance for a specific year.

    This sums all debits and credits to the retained earnings account
    for transactions in the given year.

    Parameters
    ----------
    journals : list[JournalTransaction]
        All journal transactions.
    year : int
        The year to calculate for.
    retained_earnings_key : str
        The account key for retained earnings.

    Returns
    -------
    Decimal
        The retained earnings balance for the year (positive = profit, negative = loss).
    """
    balance = ZERO

    for journal in journals:
        # Only include transactions from the specified year
        if journal.transaction_date.year != year:
            continue

        # Skip year-end closing entries (don't double count)
        if journal.source == JournalSource.YEAR_END_CLOSING:
            continue

        for entry in journal.entries:
            if entry.account_key == retained_earnings_key:
                # For equity: credits increase (income), debits decrease (expense)
                if entry.entry_type == EntryType.CREDIT:
                    balance += entry.amount
                else:
                    balance -= entry.amount

    return balance


def load_journal_transactions() -> list[JournalTransaction]:
    """Load journal transactions from JSON file."""
    if not JOURNAL_OUTPUT_FILE.exists():
        return []

    with open(JOURNAL_OUTPUT_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    journals = data.get("journal_transactions", [])
    result = []

    for j in journals:
        entries = []
        for e in j.get("entries", []):
            entries.append(
                JournalEntry(
                    id=UUID(e["id"]),
                    journal_transaction_id=UUID(e["journal_transaction_id"]),
                    account_id=UUID(e["account_id"]),
                    account_key=e["account_key"],
                    account_classification=AccountType(e["account_classification"]),
                    entry_type=EntryType(e["entry_type"]),
                    amount=Decimal(str(e["amount"])),
                    entry_date=date.fromisoformat(e["entry_date"]),
                    description=e.get("description", ""),
                    category=e.get("category"),
                )
            )

        result.append(
            JournalTransaction(
                id=UUID(j["id"]),
                source_transaction_id=UUID(j["source_transaction_id"]) if j.get("source_transaction_id") else None,
                source=JournalSource(j["source"]),
                transaction_date=date.fromisoformat(j["transaction_date"]),
                posted_date=date.fromisoformat(j["posted_date"]),
                description=j.get("description", ""),
                entries=entries,
                created_at=datetime.fromisoformat(j["created_at"]) if j.get("created_at") else datetime.now(timezone.utc),
            )
        )

    return result


def get_years_with_transactions() -> list[int]:
    """Get list of years that have transactions."""
    journals = load_journal_transactions()
    years = set()
    for j in journals:
        years.add(j.transaction_date.year)
    return sorted(years)


def get_closed_years() -> set[int]:
    """Get set of years that have already been closed."""
    transactions = load_manual_transactions()
    closed = set()
    for txn in transactions:
        if txn.transaction_type == ManualTransactionType.YEAR_END_CLOSING:
            # Extract year from notes or description
            notes = txn.notes or ""
            if "for" in notes:
                try:
                    year_str = notes.split("for")[-1].strip()
                    closed.add(int(year_str))
                except (ValueError, IndexError):
                    pass
    return closed


# %% 10. Holdings Helpers ------------------------------------------------------------------------------------
def update_holdings_for_buy(
    holdings: dict[str, AccountHoldings], account_key: str, symbol: str,
    units: Decimal, cost: Decimal, fees: Decimal, name: str = "",
    asset_class: str = "etf", market: str = "ASX", purchase_date: date | None = None,
) -> None:
    """Update holdings after a purchase."""
    if account_key not in holdings:
        holdings[account_key] = AccountHoldings(account_key=account_key)

    holdings[account_key].add_or_update_holding(
        symbol=symbol, units=units, cost=cost, fees=fees,
        name=name, asset_class=asset_class, market=market, purchase_date=purchase_date,
    )


def update_holdings_for_sell(
    holdings: dict[str, AccountHoldings], account_key: str, symbol: str,
    units: Decimal, proceeds: Decimal,
) -> tuple[Decimal, Decimal]:
    """Update holdings after a sale. Returns (cost_basis_sold, capital_gain)."""
    if account_key not in holdings:
        raise ValueError(f"No holdings for account: {account_key}")

    return holdings[account_key].reduce_holding(symbol, units, proceeds)


# %% 10. Commands --------------------------------------------------------------------------------------------
def cmd_generate(bank_only: bool = False, validate: bool = False) -> None:
    """Generate journal entries from all transaction sources."""
    console.header("Personal Finance", "Generate Journal Entries")

    # Load enriched transactions
    console.tree_start("Loading Enriched Transactions")
    try:
        transactions = load_enriched_transactions(TRANSACTIONS_ENRICHED_FILE)
        console.tree_item(f"✓ Loaded {len(transactions)} transactions")
        console.tree_item(f"  From: {truncate_path(TRANSACTIONS_ENRICHED_FILE, 55)}")
    except FileNotFoundError:
        console.tree_item(f"⚠ No enriched transactions found")
        console.tree_item("  Run 'pf enrich' first.")
        console.tree_end()
        return
    console.tree_end()

    # Build account registry
    console.tree_start("Building Account Registry")
    yaml_accounts = load_accounts_config()
    accounts = build_account_registry_from_transactions(transactions)

    # Merge YAML config
    if yaml_accounts:
        for yaml_key, yaml_acc in yaml_accounts.items():
            yaml_name = getattr(yaml_acc, "name", yaml_key)
            for txn_key, txn_acc in accounts.items():
                txn_name = getattr(txn_acc, "name", txn_key)
                if yaml_name.lower().replace(" ", "_") == txn_name.lower().replace(" ", "_"):
                    if hasattr(yaml_acc, "account_type"):
                        txn_acc.account_type = yaml_acc.account_type
                    break
            else:
                accounts[yaml_key] = yaml_acc

    # Ensure equity accounts exist
    equity_key = "equity_retained_earnings"
    if equity_key not in accounts:
        acc_obj = type("Account", (), {})()
        acc_obj.id = uuid5(NAMESPACE_ACCOUNTS, equity_key)
        acc_obj.key = equity_key
        acc_obj.name = "Retained Earnings"
        acc_obj.account_type = type("AccountType", (), {"value": "equity"})()
        accounts[equity_key] = acc_obj

    capital_key = "equity_capital"
    if capital_key not in accounts:
        acc_obj = type("Account", (), {})()
        acc_obj.id = uuid5(NAMESPACE_ACCOUNTS, capital_key)
        acc_obj.key = capital_key
        acc_obj.name = "Capital"
        acc_obj.account_type = type("AccountType", (), {"value": "equity"})()
        accounts[capital_key] = acc_obj

    console.tree_item(f"✓ {len(accounts)} accounts in registry")
    console.tree_end()

    # Create converter
    converter = DoubleEntryConverter(
        accounts=accounts,
        equity_account_key=equity_key,
        capital_account_key=capital_key,
    )

    # Process bank transactions
    console.tree_start("Processing Bank Transactions")
    journals: list[JournalTransaction] = []
    processed_transfer_links: set[UUID] = set()
    stats = {"income": 0, "expense": 0, "transfer": 0, "skipped": 0, "errors": 0}

    for i, txn_data in enumerate(transactions):
        try:
            txn = SimpleTransaction(txn_data)

            transfer_link_id = getattr(txn.transaction_raw, "transfer_link_id", None)
            if transfer_link_id is not None:
                if transfer_link_id in processed_transfer_links:
                    stats["skipped"] += 1
                    continue
                processed_transfer_links.add(transfer_link_id)

            journal = converter.convert_transaction(txn)
            if journal:
                journals.append(journal)
                if txn.enrichment:
                    txn_type = getattr(txn.enrichment, "transaction_type", None)
                    if txn_type:
                        type_value = txn_type.value if hasattr(txn_type, "value") else str(txn_type)
                        if type_value in stats:
                            stats[type_value] += 1

        except Exception as e:
            stats["errors"] += 1
            if console.verbose:
                console.tree_item(f"⚠ Error processing transaction {i}: {e}")

    console.tree_item(f"✓ Income:   {stats['income']:>6}")
    console.tree_item(f"✓ Expense:  {stats['expense']:>6}")
    console.tree_item(f"✓ Transfer: {stats['transfer']:>6}")
    console.tree_item(f"○ Skipped:  {stats['skipped']:>6}")
    if stats["errors"] > 0:
        console.tree_item(f"⚠ Errors:   {stats['errors']:>6}")
    console.tree_end()

    # Process manual transactions (unless bank_only)
    if not bank_only:
        console.tree_start("Processing Manual Transactions")

        # Build account balances from bank journal entries so balance_adjustment
        # can compute the delta from the current book value
        account_balances: dict[str, Decimal] = {}
        for j in journals:
            for entry in j.entries:
                key = entry.account_key
                if entry.account_classification == AccountType.ASSET:
                    if entry.entry_type == EntryType.DEBIT:
                        account_balances[key] = account_balances.get(key, ZERO) + entry.amount
                    else:
                        account_balances[key] = account_balances.get(key, ZERO) - entry.amount
                elif entry.account_classification == AccountType.LIABILITY:
                    if entry.entry_type == EntryType.CREDIT:
                        account_balances[key] = account_balances.get(key, ZERO) + entry.amount
                    else:
                        account_balances[key] = account_balances.get(key, ZERO) - entry.amount
                elif entry.account_classification == AccountType.EQUITY:
                    if entry.entry_type == EntryType.CREDIT:
                        account_balances[key] = account_balances.get(key, ZERO) + entry.amount
                    else:
                        account_balances[key] = account_balances.get(key, ZERO) - entry.amount

        manual_transactions = load_manual_transactions()
        manual_transactions.sort(key=lambda t: t.date)
        if manual_transactions:
            manual_count = 0
            for mtxn in manual_transactions:
                journal = process_manual_to_journal(mtxn, accounts, equity_key, account_balances)
                if journal:
                    # Update running balances from the new journal entries
                    for entry in journal.entries:
                        key = entry.account_key
                        if entry.account_classification == AccountType.ASSET:
                            if entry.entry_type == EntryType.DEBIT:
                                account_balances[key] = account_balances.get(key, ZERO) + entry.amount
                            else:
                                account_balances[key] = account_balances.get(key, ZERO) - entry.amount
                        elif entry.account_classification == AccountType.LIABILITY:
                            if entry.entry_type == EntryType.CREDIT:
                                account_balances[key] = account_balances.get(key, ZERO) + entry.amount
                            else:
                                account_balances[key] = account_balances.get(key, ZERO) - entry.amount
                        elif entry.account_classification == AccountType.EQUITY:
                            if entry.entry_type == EntryType.CREDIT:
                                account_balances[key] = account_balances.get(key, ZERO) + entry.amount
                            else:
                                account_balances[key] = account_balances.get(key, ZERO) - entry.amount
                    journals.append(journal)
                    manual_count += 1
            console.tree_item(f"✓ Created {manual_count} journal entries from {len(manual_transactions)} manual transactions")
        else:
            console.tree_item("○ No manual transactions found")
        console.tree_end()

    # Sort and save
    journals.sort(key=lambda j: j.transaction_date)

    console.tree_start("Saving Journal Transactions")
    save_journal_transactions(journals, metadata={"stats": stats})
    total_entries = sum(len(j.entries) for j in journals)
    console.tree_item(f"✓ Saved {len(journals)} journal transactions")
    console.tree_item(f"  {total_entries} total entries")
    console.tree_item(f"  To: {truncate_path(JOURNAL_OUTPUT_FILE, 55)}")
    console.tree_end()

    # Validate if requested
    if validate:
        console.tree_start("Validating Journal Entries")
        errors = []
        for j in journals:
            if not j.is_balanced:
                errors.append(f"Unbalanced: {j.id} (DR={j.total_debits}, CR={j.total_credits})")
        if errors:
            for err in errors[:10]:
                console.tree_item(f"⚠ {err}")
        else:
            console.tree_item("✓ All journal entries are balanced")
        console.tree_end()

    # Summary with consistent styling
    console.summary_box("Journal Generation Complete", [
        ("Journal transactions:", fmt_count(len(journals))),
        ("Total entries:", fmt_count(total_entries)),
        ("Income:", fmt_count(stats["income"])),
        ("Expense:", fmt_count(stats["expense"])),
        ("Transfer:", fmt_count(stats["transfer"])),
    ])

    console.hint("Next step: Generate financial statements.")
    console.next_step("pf report balance", "Balance Sheet")
    console.next_step("pf report income", "Income Statement")


def cmd_add_buy(args: argparse.Namespace) -> None:
    """Add an investment purchase transaction."""
    console.header("Personal Finance", "Add Investment Purchase")

    txn_date = date.fromisoformat(args.date) if args.date else date.today()

    try:
        units = Decimal(args.units)
        price = Decimal(args.price)
        fee = Decimal(args.fee)
    except InvalidOperation as e:
        console.error(f"Invalid number format: {e}")
        return

    txn = create_investment_buy(
        account_key=args.account, symbol=args.symbol, units=units, price=price,
        fee=fee, from_account=args.from_account, txn_date=txn_date,
        name=args.name or "", asset_class=args.asset_class, market=args.market,
        notes=args.notes or "",
    )

    # Display
    console.tree_start("Transaction Details")
    console.tree_item(f"Type:    Investment Buy")
    console.tree_item(f"Date:    {txn_date}")
    console.tree_item(f"Account: {args.account}")
    console.tree_item(f"Symbol:  {args.symbol.upper()}")
    console.tree_item(f"Units:   {units}")
    console.tree_item(f"Price:   ${price:,.2f}")
    console.tree_item(f"Fee:     ${fee:,.2f}")
    console.tree_item(f"Total:   ${txn.amount:,.2f}")
    console.tree_end()

    if not args.yes:
        if not console.prompt_yes_no("  Save transaction?", default=True):
            console.warning("Cancelled")
            return

    # Save transaction
    transactions = load_manual_transactions()
    transactions.append(txn)
    save_manual_transactions(transactions)

    # Update holdings
    holdings = load_holdings()
    update_holdings_for_buy(
        holdings, args.account, args.symbol, units, units * price, fee,
        name=args.name or "", asset_class=args.asset_class, market=args.market,
        purchase_date=txn_date,
    )
    save_holdings(holdings)

    console.success(f"Saved transaction: {txn.description}")
    console.success("Holdings updated")

    console.hint("Next steps:")
    console.next_step("pf journal", "Regenerate journal entries")
    console.next_step("pf journal list", "View all manual transactions")


def cmd_add_sell(args: argparse.Namespace) -> None:
    """Add an investment sale transaction."""
    console.header("Personal Finance", "Add Investment Sale")

    txn_date = date.fromisoformat(args.date) if args.date else date.today()

    try:
        units = Decimal(args.units)
        price = Decimal(args.price)
        fee = Decimal(args.fee)
    except InvalidOperation as e:
        console.error(f"Invalid number format: {e}")
        return

    # Check holdings
    holdings = load_holdings()
    if args.account not in holdings:
        console.error(f"No holdings for account: {args.account}")
        return

    holding = holdings[args.account].get_holding(args.symbol)
    if not holding or holding.units < units:
        console.error(f"Insufficient holdings: have {holding.units if holding else 0}, need {units}")
        return

    txn = create_investment_sell(
        account_key=args.account, symbol=args.symbol, units=units, price=price,
        fee=fee, to_account=args.to_account, txn_date=txn_date, notes=args.notes or "",
    )

    # Display
    console.tree_start("Transaction Details")
    console.tree_item(f"Type:     Investment Sell")
    console.tree_item(f"Date:     {txn_date}")
    console.tree_item(f"Account:  {args.account}")
    console.tree_item(f"Symbol:   {args.symbol.upper()}")
    console.tree_item(f"Units:    {units}")
    console.tree_item(f"Price:    ${price:,.2f}")
    console.tree_item(f"Fee:      ${fee:,.2f}")
    console.tree_item(f"Proceeds: ${txn.amount:,.2f}")
    console.tree_end()

    if not args.yes:
        if not console.prompt_yes_no("  Save transaction?", default=True):
            console.warning("Cancelled")
            return

    # Save transaction
    transactions = load_manual_transactions()
    transactions.append(txn)
    save_manual_transactions(transactions)

    # Update holdings
    cost_basis, gain = update_holdings_for_sell(holdings, args.account, args.symbol, units, txn.amount)
    save_holdings(holdings)

    console.success(f"Saved transaction: {txn.description}")
    console.success(f"Capital gain/loss: ${gain:,.2f}")

    console.hint("Next steps:")
    console.next_step("pf journal", "Regenerate journal entries")
    console.next_step("pf journal list", "View all manual transactions")


def cmd_add_units(args: argparse.Namespace) -> None:
    """Adjust investment units (e.g., staking rewards). Cost basis unchanged."""
    console.header("Personal Finance", "Adjust Investment Units")

    txn_date = date.fromisoformat(args.date) if args.date else date.today()

    try:
        new_units = Decimal(args.units)
    except InvalidOperation as e:
        console.error(f"Invalid number format: {e}")
        return

    if new_units <= 0:
        console.error("Units must be positive")
        return

    # Check existing holding
    holdings = load_holdings()
    if args.account not in holdings:
        console.error(f"No holdings for account: {args.account}")
        return

    holding = holdings[args.account].get_holding(args.symbol)
    if not holding:
        console.error(f"No holding found for {args.symbol.upper()} in {args.account}")
        return

    # Display
    console.tree_start("Unit Adjustment Details")
    console.tree_item(f"Type:          Unit Adjustment")
    console.tree_item(f"Date:          {txn_date}")
    console.tree_item(f"Account:       {args.account}")
    console.tree_item(f"Symbol:        {args.symbol.upper()}")
    console.tree_item(f"Current units: {holding.units}")
    console.tree_item(f"New units:     {new_units}")
    console.tree_item(f"Change:        {new_units - holding.units:+}")
    console.tree_item(f"Cost basis:    ${holding.cost_basis:,.2f} (unchanged)")
    console.tree_end()

    if not args.yes:
        if not console.prompt_yes_no("  Save adjustment?", default=True):
            console.warning("Cancelled")
            return

    # Save audit trail
    txn = create_unit_adjustment(
        account_key=args.account, symbol=args.symbol, new_units=new_units,
        txn_date=txn_date, notes=args.notes or "",
    )
    transactions = load_manual_transactions()
    transactions.append(txn)
    save_manual_transactions(transactions)

    # Update holdings
    holdings[args.account].adjust_units(args.symbol, new_units)
    save_holdings(holdings)

    console.success(f"Saved: {txn.description}")
    console.success("Holdings updated")

    console.hint("Next steps:")
    console.next_step("pf journal", "Regenerate journal entries")
    console.next_step("pf journal holdings", "View holdings")


def cmd_add_dividend(args: argparse.Namespace) -> None:
    """Add a dividend receipt transaction."""
    console.header("Personal Finance", "Add Dividend")

    txn_date = date.fromisoformat(args.date) if args.date else date.today()

    try:
        amount = Decimal(args.amount)
    except InvalidOperation as e:
        console.error(f"Invalid number format: {e}")
        return

    txn = create_dividend(
        account_key=args.account, symbol=args.symbol, amount=amount,
        to_account=args.to_account, txn_date=txn_date, notes=args.notes or "",
    )

    console.tree_start("Transaction Details")
    console.tree_item(f"Type:    Dividend")
    console.tree_item(f"Date:    {txn_date}")
    console.tree_item(f"Symbol:  {args.symbol.upper()}")
    console.tree_item(f"Amount:  ${amount:,.2f}")
    console.tree_item(f"To:      {args.to_account}")
    console.tree_end()

    if not args.yes:
        if not console.prompt_yes_no("  Save transaction?", default=True):
            console.warning("Cancelled")
            return

    transactions = load_manual_transactions()
    transactions.append(txn)
    save_manual_transactions(transactions)

    console.success(f"Saved transaction: {txn.description}")

    console.hint("Next steps:")
    console.next_step("pf journal", "Regenerate journal entries")
    console.next_step("pf journal list", "View all manual transactions")


def cmd_add_loan_payment(args: argparse.Namespace) -> None:
    """Add a loan payment transaction."""
    console.header("Personal Finance", "Add Loan Payment")

    txn_date = date.fromisoformat(args.date) if args.date else date.today()

    try:
        amount = Decimal(args.amount)
    except InvalidOperation as e:
        console.error(f"Invalid number format: {e}")
        return

    txn = create_loan_payment(
        account_key=args.account, amount=amount, from_account=args.from_account,
        txn_date=txn_date, notes=args.notes or "",
    )

    console.tree_start("Transaction Details")
    console.tree_item(f"Type:    Loan Payment")
    console.tree_item(f"Date:    {txn_date}")
    console.tree_item(f"Account: {args.account}")
    console.tree_item(f"Amount:  ${amount:,.2f}")
    console.tree_item(f"From:    {args.from_account}")
    console.tree_end()

    if not args.yes:
        if not console.prompt_yes_no("  Save transaction?", default=True):
            console.warning("Cancelled")
            return

    transactions = load_manual_transactions()
    transactions.append(txn)
    save_manual_transactions(transactions)

    console.success(f"Saved transaction: {txn.description}")

    console.hint("Next steps:")
    console.next_step("pf journal", "Regenerate journal entries")
    console.next_step("pf journal list", "View all manual transactions")


def cmd_add_loan_adjust(args: argparse.Namespace) -> None:
    """Add a loan balance adjustment."""
    console.header("Personal Finance", "Add Loan Adjustment")

    txn_date = date.fromisoformat(args.date) if args.date else date.today()

    try:
        new_balance = Decimal(args.new_balance)
        previous_balance = Decimal(args.previous_balance) if args.previous_balance else ZERO
    except InvalidOperation as e:
        console.error(f"Invalid number format: {e}")
        return

    txn = create_loan_adjustment(
        account_key=args.account, previous_balance=previous_balance, new_balance=new_balance,
        txn_date=txn_date, reason=args.reason or "", notes=args.notes or "",
    )

    adjustment = new_balance - previous_balance

    console.tree_start("Transaction Details")
    console.tree_item(f"Type:       Loan Adjustment")
    console.tree_item(f"Date:       {txn_date}")
    console.tree_item(f"Account:    {args.account}")
    console.tree_item(f"Previous:   ${previous_balance:,.2f}")
    console.tree_item(f"New:        ${new_balance:,.2f}")
    console.tree_item(f"Adjustment: ${adjustment:,.2f}")
    if args.reason:
        console.tree_item(f"Reason:     {args.reason}")
    console.tree_end()

    if not args.yes:
        if not console.prompt_yes_no("  Save transaction?", default=True):
            console.warning("Cancelled")
            return

    transactions = load_manual_transactions()
    transactions.append(txn)
    save_manual_transactions(transactions)

    console.success(f"Saved transaction: {txn.description}")

    console.hint("Next steps:")
    console.next_step("pf journal", "Regenerate journal entries")
    console.next_step("pf journal list", "View all manual transactions")


def cmd_add_adjust(args: argparse.Namespace) -> None:
    """Add a balance adjustment."""
    console.header("Personal Finance", "Add Balance Adjustment")

    txn_date = date.fromisoformat(args.date) if args.date else date.today()

    try:
        balance = Decimal(args.balance)
    except InvalidOperation as e:
        console.error(f"Invalid number format: {e}")
        return

    txn = create_balance_adjustment(
        account_key=args.account, new_balance=balance, txn_date=txn_date,
        reason=args.reason or "", notes=args.notes or "",
    )

    console.tree_start("Transaction Details")
    console.tree_item(f"Type:    Balance Adjustment")
    console.tree_item(f"Date:    {txn_date}")
    console.tree_item(f"Account: {args.account}")
    console.tree_item(f"Balance: ${balance:,.2f}")
    if args.reason:
        console.tree_item(f"Reason:  {args.reason}")
    console.tree_end()

    if not args.yes:
        if not console.prompt_yes_no("  Save transaction?", default=True):
            console.warning("Cancelled")
            return

    transactions = load_manual_transactions()
    transactions.append(txn)
    save_manual_transactions(transactions)

    console.success(f"Saved transaction: {txn.description}")

    console.hint("Next steps:")
    console.next_step("pf journal", "Regenerate journal entries")
    console.next_step("pf journal list", "View all manual transactions")


def cmd_add_opening_balance(args: argparse.Namespace) -> None:
    """Add an opening balance."""
    console.header("Personal Finance", "Add Opening Balance")

    txn_date = date.fromisoformat(args.date) if args.date else date.today()

    try:
        balance = Decimal(args.balance)
    except InvalidOperation as e:
        console.error(f"Invalid number format: {e}")
        return

    txn = create_opening_balance(
        account_key=args.account, balance=balance, txn_date=txn_date, notes=args.notes or "",
    )

    console.tree_start("Transaction Details")
    console.tree_item(f"Type:    Opening Balance")
    console.tree_item(f"Date:    {txn_date}")
    console.tree_item(f"Account: {args.account}")
    console.tree_item(f"Balance: ${balance:,.2f}")
    console.tree_end()

    if not args.yes:
        if not console.prompt_yes_no("  Save transaction?", default=True):
            console.warning("Cancelled")
            return

    transactions = load_manual_transactions()
    transactions.append(txn)
    save_manual_transactions(transactions)

    console.success(f"Saved transaction: {txn.description}")

    console.hint("Next steps:")
    console.next_step("pf journal", "Regenerate journal entries")
    console.next_step("pf journal list", "View all manual transactions")


def cmd_add_capital(args: argparse.Namespace) -> None:
    """Add a capital contribution or investment purchase."""
    # Determine if this is a capital contribution or a regular buy (from bank)
    from_account = getattr(args, 'from_account', None)
    is_capital_contribution = from_account is None or from_account == "capital"

    title = "Add Capital Contribution" if is_capital_contribution else "Add Investment Purchase"
    console.header("Personal Finance", title)

    txn_date = date.fromisoformat(args.date) if args.date else date.today()

    try:
        units = Decimal(args.units) if args.units else None
        price = Decimal(args.price) if args.price else None

        # If no price provided but we have symbol and units, try to fetch price
        if args.symbol and units and price is None:
            console.tree_start("Fetching Price")
            try:
                # Suppress pandas version warnings
                import warnings
                warnings.filterwarnings("ignore", message="Pandas requires version")
                warnings.filterwarnings("ignore", category=UserWarning, module="pandas")

                from finance.services.price_provider import YahooFinancePriceProvider
                provider = YahooFinancePriceProvider()
                fetched_price = provider.get_price(args.symbol, args.market, txn_date)
                if fetched_price:
                    price = fetched_price
                    console.tree_item(f"✓ Fetched {args.symbol.upper()} price: ${price:,.2f}")
                else:
                    console.tree_item(f"⚠ Could not fetch price for {args.symbol.upper()}")
                    console.tree_end()
                    console.error("Please provide --price manually")
                    return
            except ImportError:
                console.tree_item("⚠ yfinance not installed")
                console.tree_end()
                console.error("Install with: pip install yfinance")
                console.error("Or provide --price manually")
                return
            except Exception as e:
                console.tree_item(f"⚠ Price fetch failed: {e}")
                console.tree_end()
                console.error("Please provide --price manually")
                return
            console.tree_end()

        # Calculate amount
        if units and price:
            amount = units * price
        elif args.amount:
            amount = Decimal(args.amount)
        else:
            console.error("Must provide either --amount or both --units and --price (or --units with fetchable --symbol)")
            return

    except InvalidOperation as e:
        console.error(f"Invalid number format: {e}")
        return

    # Determine credit account
    if is_capital_contribution:
        credit_account = "equity_capital"
        credit_label = "equity_capital"
    else:
        credit_account = from_account
        credit_label = from_account

    # Create appropriate transaction type
    if is_capital_contribution:
        txn = create_capital_contribution(
            account_key=args.account,
            amount=amount,
            txn_date=txn_date,
            description=args.description or "",
            symbol=args.symbol,
            units=units,
            unit_price=price,
            name=args.name or "",
            asset_class=args.asset_class,
            market=args.market,
            notes=args.notes or "",
        )
    else:
        # Regular investment buy from bank account
        fee = Decimal(args.fee) if hasattr(args, 'fee') and args.fee else ZERO
        txn = create_investment_buy(
            account_key=args.account,
            symbol=args.symbol or "UNKNOWN",
            units=units or ZERO,
            price=price or ZERO,
            fee=fee,
            from_account=from_account,
            txn_date=txn_date,
            name=args.name or "",
            asset_class=args.asset_class,
            market=args.market,
            notes=args.notes or "",
        )
        amount = txn.amount  # includes fee

    # Display
    console.tree_start("Transaction Details")
    console.tree_item(f"Type:    {'Capital Contribution' if is_capital_contribution else 'Investment Buy'}")
    console.tree_item(f"Date:    {txn_date}")
    console.tree_item(f"Account: {args.account}")
    if args.symbol:
        console.tree_item(f"Symbol:  {args.symbol.upper()}")
    if units:
        console.tree_item(f"Units:   {units}")
    if price:
        console.tree_item(f"Price:   ${price:,.2f}")
    console.tree_item(f"Value:   ${amount:,.2f}")
    console.tree_item(f"Entry:   DR {args.account} / CR {credit_label}")
    console.tree_end()

    if not args.yes:
        if not console.prompt_yes_no("  Save transaction?", default=True):
            console.warning("Cancelled")
            return

    # Save transaction (unless holdings-only mode)
    holdings_only = getattr(args, 'holdings_only', False)

    if not holdings_only:
        transactions = load_manual_transactions()
        transactions.append(txn)
        save_manual_transactions(transactions)
    else:
        console.text("  Holdings-only mode: skipping journal entry")

    # Update holdings if this is an investment with symbol
    if args.symbol and units:
        holdings = load_holdings()
        update_holdings_for_buy(
            holdings,
            args.account,
            args.symbol,
            units,
            units * price if price else amount,  # cost basis
            ZERO,    # no fees for capital contribution
            name=args.name or "",
            asset_class=args.asset_class,
            market=args.market,
            purchase_date=txn_date,
        )
        save_holdings(holdings)
        console.success(f"Holdings updated: {units} {args.symbol.upper()}")

    console.success(f"Saved transaction: {txn.description}")

    console.hint("Next steps:")
    console.next_step("pf journal", "Regenerate journal entries")
    console.next_step("pf journal list", "View all manual transactions")


def _compute_super_balance(account_key: str) -> Decimal:
    """Compute current super balance from manual transactions."""
    transactions = load_manual_transactions()
    transactions.sort(key=lambda t: t.date)
    balance = ZERO
    for txn in transactions:
        if txn.account_key != account_key:
            continue
        if txn.transaction_type in (ManualTransactionType.OPENING_BALANCE, ManualTransactionType.BALANCE_ADJUSTMENT):
            balance = txn.amount  # amount is the target balance
        elif txn.transaction_type in (
            ManualTransactionType.SUPER_CONTRIBUTION,
            ManualTransactionType.SUPER_EARNINGS,
            ManualTransactionType.CAPITAL_CONTRIBUTION,
        ):
            balance += txn.amount
    return balance


def cmd_add_super(args: argparse.Namespace) -> None:
    """Add a superannuation contribution, earnings, or balance update."""
    balance_mode = getattr(args, 'balance', None) is not None
    is_earnings = getattr(args, 'earnings', False)
    has_amount = getattr(args, 'amount', None) is not None

    # Validate: need exactly one of --amount or --balance
    if balance_mode and has_amount:
        console.error("Cannot specify both --amount and --balance")
        return
    if not balance_mode and not has_amount:
        console.error("Must specify either --amount or --balance")
        return
    if balance_mode and is_earnings:
        console.error("Cannot use --earnings with --balance (balance implies earnings)")
        return

    txn_date = date.fromisoformat(args.date) if args.date else date.today()

    if balance_mode:
        # --balance mode: compute delta from current balance
        title = "Set Super Balance"
        console.header("Personal Finance", title)

        try:
            new_balance = Decimal(args.balance)
        except InvalidOperation as e:
            console.error(f"Invalid balance: {e}")
            return

        current_balance = _compute_super_balance(args.account)
        delta = new_balance - current_balance

        if delta == ZERO:
            console.info(f"Super balance is already ${new_balance:,.2f} — nothing to do")
            return

        sign = "+" if delta > ZERO else ""
        console.tree_start("Balance Update")
        console.tree_item(f"Account:  {args.account}")
        console.tree_item(f"Date:     {txn_date}")
        console.tree_item(f"Current:  ${current_balance:,.2f}")
        console.tree_item(f"New:      ${new_balance:,.2f}")
        console.tree_item(f"Earnings: {sign}${delta:,.2f}")
        console.tree_end()

        if not args.yes:
            if not console.prompt_yes_no("  Save balance adjustment?", default=True):
                console.warning("Cancelled")
                return

        txn = create_balance_adjustment(
            account_key=args.account,
            new_balance=new_balance,
            txn_date=txn_date,
            reason=args.description or f"Super balance update to ${new_balance:,.2f}",
            notes=args.notes or "",
        )
    else:
        # --amount mode: existing contribution/earnings flow
        title = "Add Super Earnings" if is_earnings else "Add Super Contribution"
        console.header("Personal Finance", title)

        try:
            amount = Decimal(args.amount)
        except InvalidOperation as e:
            console.error(f"Invalid amount: {e}")
            return

        if amount <= ZERO:
            console.error("Amount must be positive")
            return

        if is_earnings:
            txn = create_super_earnings(
                account_key=args.account,
                amount=amount,
                txn_date=txn_date,
                description=args.description or "",
                notes=args.notes or "",
            )
        else:
            txn = create_super_contribution(
                account_key=args.account,
                amount=amount,
                txn_date=txn_date,
                description=args.description or "",
                notes=args.notes or "",
            )

        console.tree_start("Transaction Details")
        console.tree_item(f"Type:    {'Super Earnings' if is_earnings else 'Super Contribution'}")
        console.tree_item(f"Date:    {txn_date}")
        console.tree_item(f"Account: {args.account}")
        console.tree_item(f"Amount:  ${amount:,.2f}")
        console.tree_item(f"Entry:   DR {args.account} / CR equity_retained_earnings")
        if args.description:
            console.tree_item(f"Description: {args.description}")
        console.tree_end()

        if not args.yes:
            if not console.prompt_yes_no("  Save transaction?", default=True):
                console.warning("Cancelled")
                return

    # Save transaction
    transactions = load_manual_transactions()
    transactions.append(txn)
    save_manual_transactions(transactions)

    console.success(f"Saved transaction: {txn.description}")

    console.hint("Next steps:")
    console.next_step("pf journal", "Regenerate journal entries")
    console.next_step("pf journal list", "View all manual transactions")


def cmd_list(args: argparse.Namespace) -> None:
    """List manual transactions."""
    console.header("Personal Finance", "Manual Transactions")

    transactions = load_manual_transactions()

    if args.account:
        transactions = [t for t in transactions if t.account_key == args.account]

    if not transactions:
        console.pending("No manual transactions found")
        return

    console.text(f"Found {len(transactions)} transactions")
    console.blank()

    for i, txn in enumerate(transactions):
        console.tree_start(f"[{i}] {txn.transaction_type.value}")
        console.tree_item(f"ID:      {str(txn.id)[:8]}...")
        console.tree_item(f"Date:    {txn.date}")
        console.tree_item(f"Account: {txn.account_key}")
        console.tree_item(f"Amount:  ${txn.amount:,.2f}")
        console.tree_item(f"Desc:    {txn.description}")
        console.tree_end()

    console.hint("Next steps:")
    console.next_step("pf journal holdings", "View investment holdings")
    console.next_step("pf report balance", "Generate Balance Sheet")


def cmd_holdings(args: argparse.Namespace) -> None:
    """Show investment holdings."""
    console.header("Personal Finance", "Investment Holdings")

    holdings = load_holdings()

    if args.account:
        holdings = {k: v for k, v in holdings.items() if k == args.account}

    if not holdings:
        console.pending("No holdings found")
        return

    for account_key, account in holdings.items():
        console.tree_start(account_key)

        if account.cash_balance > 0:
            console.tree_item(f"Cash Balance: ${account.cash_balance:,.2f}")
            console.blank()

        if not account.holdings:
            console.tree_item("(no holdings)")
            console.tree_end()
            continue

        console.tree_item(f"{'Symbol':<8} {'Units':>12} {'Avg Price':>12} {'Cost Basis':>14} {'Fees':>10}")
        console.tree_item(f"{'-'*8} {'-'*12} {'-'*12} {'-'*14} {'-'*10}")

        total_cost = ZERO
        total_fees = ZERO

        for h in account.holdings:
            console.tree_item(f"{h.symbol:<8} {h.units:>12.4f} ${h.average_price:>10.2f} ${h.cost_basis:>12.2f} ${h.fees_paid:>8.2f}")
            total_cost += h.cost_basis
            total_fees += h.fees_paid

        console.tree_item(f"{'-'*8} {'-'*12} {'-'*12} {'-'*14} {'-'*10}")
        console.tree_item(f"{'TOTAL':<8} {' ':>12} {' ':>12} ${total_cost:>12.2f} ${total_fees:>8.2f}")
        console.tree_end()

    console.hint("Next steps:")
    console.next_step("pf report balance", "Generate Balance Sheet")


def cmd_delete(args: argparse.Namespace) -> None:
    """Delete a manual transaction."""
    console.header("Personal Finance", "Delete Transaction")

    transactions = load_manual_transactions()

    target = None
    target_idx = None

    if args.id:
        for i, txn in enumerate(transactions):
            if str(txn.id) == args.id or str(txn.id).startswith(args.id):
                target = txn
                target_idx = i
                break
    elif args.index is not None:
        if 0 <= args.index < len(transactions):
            target = transactions[args.index]
            target_idx = args.index

    if not target:
        console.warning("Transaction not found")
        return

    console.tree_start("Transaction to Delete")
    console.tree_item(f"ID:      {str(target.id)}")
    console.tree_item(f"Type:    {target.transaction_type.value}")
    console.tree_item(f"Date:    {target.date}")
    console.tree_item(f"Account: {target.account_key}")
    console.tree_item(f"Amount:  ${target.amount:,.2f}")
    console.tree_item(f"Desc:    {target.description}")
    console.tree_end()

    if not args.yes:
        if not console.prompt_yes_no("  Delete this transaction?", default=False):
            console.warning("Cancelled")
            return

    transactions.pop(target_idx)
    save_manual_transactions(transactions)
    console.success("Transaction deleted")
    console.warning("Holdings were NOT automatically updated. Verify with 'pf journal holdings'.")

    console.hint("Next steps:")
    console.next_step("pf journal", "Regenerate journal entries")
    console.next_step("pf journal holdings", "Verify holdings")


def cmd_close_year(args: argparse.Namespace) -> None:
    """Close a year by transferring retained earnings to capital."""
    console.header("Personal Finance", "Year-End Closing")

    # Get the year to close
    current_year = date.today().year
    target_year = args.year if args.year else current_year - 1

    # Check if already closed
    closed_years = get_closed_years()
    if target_year in closed_years and not args.force:
        console.warning(f"Year {target_year} has already been closed.")
        console.text("Use --force to create another closing entry.")
        return

    # Load journal transactions to calculate retained earnings
    journals = load_journal_transactions()
    if not journals:
        console.warning("No journal transactions found. Run 'pf journal' first.")
        return

    # Calculate retained earnings for the year
    retained_earnings = calculate_retained_earnings_for_year(journals, target_year)

    console.tree_start(f"Year {target_year} Summary")
    console.tree_item(f"Retained Earnings: {fmt_money(retained_earnings)}")
    if retained_earnings > ZERO:
        console.tree_item(f"Result: Profit")
    elif retained_earnings < ZERO:
        console.tree_item(f"Result: Loss")
    else:
        console.tree_item(f"Result: Break-even")
    console.tree_end()

    if retained_earnings == ZERO:
        console.success("No closing entry needed (zero balance).")
        return

    # Create the closing entry
    closing_date = date(target_year, 12, 31)
    if args.date:
        closing_date = date.fromisoformat(args.date)

    txn = create_year_end_closing(
        year=target_year,
        retained_earnings_balance=retained_earnings,
        closing_date=closing_date,
        notes=args.notes or "",
    )

    if not txn:
        console.success("No closing entry needed.")
        return

    console.tree_start("Closing Entry")
    console.tree_item(f"Date:    {txn.date}")
    console.tree_item(f"Amount:  {fmt_money(txn.amount)}")
    if retained_earnings > ZERO:
        console.tree_item(f"Entry:   DR Retained Earnings / CR Capital")
    else:
        console.tree_item(f"Entry:   DR Capital / CR Retained Earnings")
    console.tree_item(f"Desc:    {txn.description}")
    console.tree_end()

    if not args.yes:
        if not console.prompt_yes_no("  Create closing entry?", default=True):
            console.warning("Cancelled")
            return

    # Save the transaction
    transactions = load_manual_transactions()
    transactions.append(txn)
    save_manual_transactions(transactions)

    console.success(f"Year {target_year} closed successfully.")
    console.hint("Run 'pf journal' to regenerate journal entries with the closing entry.")


# %% 11. Main ------------------------------------------------------------------------------------------------
def parse_arguments() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Generate double-entry journal entries from transactions.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    subparsers = parser.add_subparsers(dest="command")

    # Default generate command
    gen_parser = subparsers.add_parser("generate", help="Generate journal entries (default)")
    gen_parser.add_argument("--bank-only", action="store_true", help="Process only bank transactions")
    gen_parser.add_argument("--validate", action="store_true", help="Validate journal entries")

    # Add subparser for adding transactions
    add_parser = subparsers.add_parser("add", help="Add a manual transaction")
    add_subparsers = add_parser.add_subparsers(dest="add_type", required=True)

    # Buy
    buy = add_subparsers.add_parser("buy", help="Buy investment units")
    buy.add_argument("--account", "-a", required=True, help="Investment account")
    buy.add_argument("--symbol", "-s", required=True, help="Ticker symbol")
    buy.add_argument("--units", "-u", required=True, help="Number of units")
    buy.add_argument("--price", "-p", required=True, help="Price per unit")
    buy.add_argument("--fee", "-f", default="0", help="Transaction fee")
    buy.add_argument("--from-account", default="anz_everyday", help="Source account")
    buy.add_argument("--date", "-d", help="Transaction date (YYYY-MM-DD)")
    buy.add_argument("--name", help="Investment name")
    buy.add_argument("--asset-class", choices=["etf", "stock", "crypto", "managed_fund"], default="etf")
    buy.add_argument("--market", default="ASX")
    buy.add_argument("--notes", help="Additional notes")
    buy.add_argument("--yes", "-y", action="store_true", help="Skip confirmation")

    # Sell
    sell = add_subparsers.add_parser("sell", help="Sell investment units")
    sell.add_argument("--account", "-a", required=True)
    sell.add_argument("--symbol", "-s", required=True)
    sell.add_argument("--units", "-u", required=True)
    sell.add_argument("--price", "-p", required=True)
    sell.add_argument("--fee", "-f", default="0")
    sell.add_argument("--to-account", default="anz_everyday")
    sell.add_argument("--date", "-d")
    sell.add_argument("--notes")
    sell.add_argument("--yes", "-y", action="store_true")

    # Units adjustment
    units = add_subparsers.add_parser("units", help="Adjust investment units (e.g., staking)")
    units.add_argument("--account", "-a", required=True, help="Investment account")
    units.add_argument("--symbol", "-s", required=True, help="Ticker symbol")
    units.add_argument("--units", "-u", required=True, help="New total units")
    units.add_argument("--date", "-d", help="Transaction date (YYYY-MM-DD)")
    units.add_argument("--notes", help="Additional notes")
    units.add_argument("--yes", "-y", action="store_true", help="Skip confirmation")

    # Dividend
    div = add_subparsers.add_parser("dividend", help="Record dividend")
    div.add_argument("--account", "-a", required=True)
    div.add_argument("--symbol", "-s", required=True)
    div.add_argument("--amount", required=True)
    div.add_argument("--to-account", default="anz_everyday")
    div.add_argument("--date", "-d")
    div.add_argument("--notes")
    div.add_argument("--yes", "-y", action="store_true")

    # Loan payment
    loan_pay = add_subparsers.add_parser("loan-payment", help="Record loan payment")
    loan_pay.add_argument("--account", "-a", required=True)
    loan_pay.add_argument("--amount", required=True)
    loan_pay.add_argument("--from-account", default="anz_everyday")
    loan_pay.add_argument("--date", "-d")
    loan_pay.add_argument("--notes")
    loan_pay.add_argument("--yes", "-y", action="store_true")

    # Loan adjustment
    loan_adj = add_subparsers.add_parser("loan-adjust", help="Adjust loan balance")
    loan_adj.add_argument("--account", "-a", required=True)
    loan_adj.add_argument("--new-balance", required=True)
    loan_adj.add_argument("--previous-balance")
    loan_adj.add_argument("--reason")
    loan_adj.add_argument("--date", "-d")
    loan_adj.add_argument("--notes")
    loan_adj.add_argument("--yes", "-y", action="store_true")

    # Balance adjustment
    adjust = add_subparsers.add_parser("adjust", help="Adjust account balance")
    adjust.add_argument("--account", "-a", required=True)
    adjust.add_argument("--balance", required=True)
    adjust.add_argument("--reason")
    adjust.add_argument("--date", "-d")
    adjust.add_argument("--notes")
    adjust.add_argument("--yes", "-y", action="store_true")

    # Opening balance
    opening = add_subparsers.add_parser("opening-balance", help="Set opening balance")
    opening.add_argument("--account", "-a", required=True)
    opening.add_argument("--balance", required=True)
    opening.add_argument("--date", "-d")
    opening.add_argument("--notes")
    opening.add_argument("--yes", "-y", action="store_true")

    # Capital contribution / investment add
    capital = add_subparsers.add_parser("capital", help="Add investment (DR asset, CR capital or bank)")
    capital.add_argument("--account", "-a", required=True, help="Asset account (e.g., crypto, equities)")
    capital.add_argument("--symbol", "-s", help="Ticker symbol (e.g., BTC, ETH, VGS)")
    capital.add_argument("--units", "-u", help="Number of units")
    capital.add_argument("--price", "-p", help="Price per unit (auto-fetched if omitted)")
    capital.add_argument("--amount", help="Total value (alternative to units * price)")
    capital.add_argument("--from", dest="from_account", help="Credit account: 'capital' (default) or bank account (e.g., anz_everyday)")
    capital.add_argument("--fee", "-f", default="0", help="Transaction fee (only when --from is a bank account)")
    capital.add_argument("--date", "-d", help="Transaction date (YYYY-MM-DD)")
    capital.add_argument("--description", help="Description")
    capital.add_argument("--name", help="Full name of the investment")
    capital.add_argument("--asset-class", choices=["etf", "stock", "crypto", "managed_fund"], default="crypto")
    capital.add_argument("--market", default="CRYPTO")
    capital.add_argument("--notes", help="Additional notes")
    capital.add_argument("--holdings-only", action="store_true",
        help="Only update holdings, skip journal entry (when bank transfer already enriched)")
    capital.add_argument("--yes", "-y", action="store_true", help="Skip confirmation")

    # Super contribution
    super_contrib = add_subparsers.add_parser("super", help="Add superannuation contribution (DR super, CR retained earnings)")
    super_contrib.add_argument("--account", "-a", default="superannuation", help="Super account (default: superannuation)")
    super_contrib.add_argument("--amount", help="Contribution/earnings amount")
    super_contrib.add_argument("--balance", help="Set total super balance (computes earnings from delta)")
    super_contrib.add_argument("--date", "-d", help="Transaction date (YYYY-MM-DD)")
    super_contrib.add_argument("--description", help="Description (e.g., 'Employer contribution Q1 2026')")
    super_contrib.add_argument("--notes", help="Additional notes")
    super_contrib.add_argument("--earnings", action="store_true", help="Record as super earnings instead of contribution")
    super_contrib.add_argument("--yes", "-y", action="store_true", help="Skip confirmation")

    # List
    list_parser = subparsers.add_parser("list", help="List manual transactions")
    list_parser.add_argument("--account", "-a", help="Filter by account")

    # Holdings
    holdings_parser = subparsers.add_parser("holdings", help="Show investment holdings")
    holdings_parser.add_argument("--account", "-a", help="Filter by account")

    # Delete
    delete_parser = subparsers.add_parser("delete", help="Delete a transaction")
    delete_parser.add_argument("--id", help="Transaction ID (or prefix)")
    delete_parser.add_argument("--index", type=int, help="Transaction index")
    delete_parser.add_argument("--yes", "-y", action="store_true")

    # Close year
    close_parser = subparsers.add_parser("close-year", help="Close year (transfer retained earnings to capital)")
    close_parser.add_argument("--year", type=int, help="Year to close (default: previous year)")
    close_parser.add_argument("--date", "-d", help="Closing date (default: Jan 1 of next year)")
    close_parser.add_argument("--notes", help="Additional notes")
    close_parser.add_argument("--force", action="store_true", help="Force close even if already closed")
    close_parser.add_argument("--yes", "-y", action="store_true", help="Skip confirmation")

    # Global options
    parser.add_argument("--quiet", "-q", action="store_true", help="Minimal output")
    parser.add_argument("--verbose", "-v", action="store_true", help="Verbose output")

    return parser.parse_args()


def main() -> None:
    """Main entry point."""
    args = parse_arguments()

    global console
    console = Console(quiet=getattr(args, 'quiet', False), verbose=getattr(args, 'verbose', False))

    # Default to generate if no command
    if not args.command:
        cmd_generate()
        return

    if args.command == "generate":
        cmd_generate(bank_only=args.bank_only, validate=args.validate)
    elif args.command == "add":
        handlers = {
            "buy": cmd_add_buy,
            "sell": cmd_add_sell,
            "units": cmd_add_units,
            "dividend": cmd_add_dividend,
            "loan-payment": cmd_add_loan_payment,
            "loan-adjust": cmd_add_loan_adjust,
            "adjust": cmd_add_adjust,
            "opening-balance": cmd_add_opening_balance,
            "capital": cmd_add_capital,
            "super": cmd_add_super,
        }
        handler = handlers.get(args.add_type)
        if handler:
            handler(args)
        else:
            console.error(f"Unknown add type: {args.add_type}")
    elif args.command == "list":
        cmd_list(args)
    elif args.command == "holdings":
        cmd_holdings(args)
    elif args.command == "delete":
        cmd_delete(args)
    elif args.command == "close-year":
        cmd_close_year(args)
    else:
        console.error(f"Unknown command: {args.command}")


if __name__ == "__main__":
    main()