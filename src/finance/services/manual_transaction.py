# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                        Finance - Services - Manual Transaction                                       #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Models for manual transaction entry.

Manual transactions allow direct entry of financial events that don't come from
bank statement imports, such as:
- Investment purchases and sales
- Loan payments and adjustments
- Account balance adjustments
- Dividend receipts
- Super contributions

These transactions are stored separately from bank-imported transactions and
are processed into journal entries for balance sheet and income statement generation.

Transaction Types
-----------------
Investment:
    INVESTMENT_BUY, INVESTMENT_SELL, INVESTMENT_DIVIDEND,
    INVESTMENT_TRANSFER_IN, INVESTMENT_TRANSFER_OUT

Loans:
    LOAN_PAYMENT, LOAN_DRAWDOWN, LOAN_INTEREST, LOAN_ADJUSTMENT

General:
    BALANCE_ADJUSTMENT, OPENING_BALANCE, SUPER_CONTRIBUTION, SUPER_EARNINGS
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, Field, computed_field

from utils.constants import NAMESPACE_MANUAL, ZERO


# %% 3. Enums ------------------------------------------------------------------------------------------------
class ManualTransactionType(str, Enum):
    """
    Types of manual transactions.

    Attributes
    ----------
    INVESTMENT_BUY : str
        Purchase investment units (stocks, ETFs, crypto).
    INVESTMENT_SELL : str
        Sell investment units.
    INVESTMENT_DIVIDEND : str
        Receive dividend/distribution.
    INVESTMENT_TRANSFER_IN : str
        Transfer holdings in from another account.
    INVESTMENT_TRANSFER_OUT : str
        Transfer holdings out to another account.
    LOAN_PAYMENT : str
        Make a payment against a loan.
    LOAN_DRAWDOWN : str
        Draw additional funds from a loan.
    LOAN_INTEREST : str
        Interest charge on a loan.
    LOAN_ADJUSTMENT : str
        Adjust loan balance (e.g., HECS indexation).
    BALANCE_ADJUSTMENT : str
        Adjust account balance to match statement.
    OPENING_BALANCE : str
        Set opening balance for an account.
    SUPER_CONTRIBUTION : str
        Superannuation contribution.
    SUPER_EARNINGS : str
        Superannuation investment earnings.
    """

    # Investment
    INVESTMENT_BUY = "investment_buy"
    INVESTMENT_SELL = "investment_sell"
    INVESTMENT_DIVIDEND = "investment_dividend"
    INVESTMENT_TRANSFER_IN = "investment_transfer_in"
    INVESTMENT_TRANSFER_OUT = "investment_transfer_out"

    # Loans
    LOAN_PAYMENT = "loan_payment"
    LOAN_DRAWDOWN = "loan_drawdown"
    LOAN_INTEREST = "loan_interest"
    LOAN_ADJUSTMENT = "loan_adjustment"

    # General
    BALANCE_ADJUSTMENT = "balance_adjustment"
    OPENING_BALANCE = "opening_balance"
    SUPER_CONTRIBUTION = "super_contribution"
    SUPER_EARNINGS = "super_earnings"


# %% 4. Investment Details -----------------------------------------------------------------------------------
class InvestmentDetails(BaseModel):
    """
    Details specific to investment transactions.

    Attributes
    ----------
    symbol : str
        Ticker symbol (e.g., VGS, BTC, AAPL).
    name : str
        Full name of the investment.
    asset_class : str
        Type of asset (etf, stock, crypto, managed_fund).
    market : str
        Market identifier (ASX, NYSE, CRYPTO).
    units : Decimal
        Number of units bought/sold.
    unit_price : Decimal
        Price per unit at transaction time.
    fees : Decimal
        Brokerage/transaction fees.
    """

    symbol: str
    name: str = ""
    asset_class: str = "etf"
    market: str = "ASX"
    units: Decimal = ZERO
    unit_price: Decimal = ZERO
    fees: Decimal = ZERO

    @computed_field
    @property
    def gross_amount(self) -> Decimal:
        """Total value before fees."""
        return self.units * self.unit_price

    @computed_field
    @property
    def net_amount(self) -> Decimal:
        """Total value including fees."""
        return self.gross_amount + self.fees


# %% 5. Loan Details -----------------------------------------------------------------------------------------
class LoanDetails(BaseModel):
    """
    Details specific to loan transactions.

    Attributes
    ----------
    previous_balance : Decimal | None
        Balance before this transaction.
    new_balance : Decimal | None
        Balance after this transaction.
    interest_rate : Decimal | None
        Interest rate at time of transaction (if applicable).
    reason : str
        Reason for adjustment (e.g., "Annual HECS indexation").
    """

    previous_balance: Decimal | None = None
    new_balance: Decimal | None = None
    interest_rate: Decimal | None = None
    reason: str = ""


# %% 6. Manual Transaction Model -----------------------------------------------------------------------------
class ManualTransaction(BaseModel):
    """
    A manually entered transaction.

    Represents financial events entered directly by the user, such as
    investment trades, loan payments, or balance adjustments.

    Attributes
    ----------
    id : UUID
        Unique identifier for this transaction.
    transaction_type : ManualTransactionType
        The type of manual transaction.
    date : date
        Date of the transaction.
    account_key : str
        Primary account affected (e.g., equities, student_loan).
    counterpart_account_key : str | None
        Other account affected (e.g., anz_everyday for payment source).
    amount : Decimal
        Transaction amount (always positive).
    description : str
        User-provided description.
    investment : InvestmentDetails | None
        Investment-specific details (if applicable).
    loan : LoanDetails | None
        Loan-specific details (if applicable).
    notes : str
        Additional notes.
    created_at : datetime
        When this transaction was created.
    """

    id: UUID = Field(default_factory=uuid4)
    transaction_type: ManualTransactionType
    date: date
    account_key: str
    counterpart_account_key: str | None = None
    amount: Decimal
    description: str = ""
    investment: InvestmentDetails | None = None
    loan: LoanDetails | None = None
    notes: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @computed_field
    @property
    def fingerprint(self) -> str:
        """Generate a unique fingerprint for deduplication."""
        components = [
            self.date.isoformat(),
            self.transaction_type.value,
            self.account_key,
            str(self.amount),
        ]
        if self.investment:
            components.append(self.investment.symbol)
        return str(uuid5(NAMESPACE_MANUAL, "|".join(components)))


# %% 7. Re-export Holding classes from holdings module for backwards compatibility --------------------------
# These classes are now defined in finance.services.holdings
from finance.services.holdings import Holding, AccountHoldings


# %% 8. Serialization Functions ------------------------------------------------------------------------------
def manual_transaction_to_dict(txn: ManualTransaction) -> dict:
    """
    Convert ManualTransaction to JSON-serializable dict.

    Parameters
    ----------
    txn : ManualTransaction
        The transaction to serialize.

    Returns
    -------
    dict
        JSON-serializable representation.
    """
    result = {
        "id": str(txn.id),
        "transaction_type": txn.transaction_type.value,
        "date": txn.date.isoformat(),
        "account_key": txn.account_key,
        "counterpart_account_key": txn.counterpart_account_key,
        "amount": str(txn.amount),
        "description": txn.description,
        "notes": txn.notes,
        "fingerprint": txn.fingerprint,
        "created_at": txn.created_at.isoformat(),
    }

    if txn.investment:
        result["investment"] = {
            "symbol": txn.investment.symbol,
            "name": txn.investment.name,
            "asset_class": txn.investment.asset_class,
            "market": txn.investment.market,
            "units": str(txn.investment.units),
            "unit_price": str(txn.investment.unit_price),
            "fees": str(txn.investment.fees),
            "gross_amount": str(txn.investment.gross_amount),
            "net_amount": str(txn.investment.net_amount),
        }

    if txn.loan:
        result["loan"] = {
            "previous_balance": str(txn.loan.previous_balance) if txn.loan.previous_balance else None,
            "new_balance": str(txn.loan.new_balance) if txn.loan.new_balance else None,
            "interest_rate": str(txn.loan.interest_rate) if txn.loan.interest_rate else None,
            "reason": txn.loan.reason,
        }

    return result


def dict_to_manual_transaction(data: dict) -> ManualTransaction:
    """
    Convert dict to ManualTransaction.

    Parameters
    ----------
    data : dict
        Dictionary representation of a manual transaction.

    Returns
    -------
    ManualTransaction
        The reconstructed transaction object.
    """
    investment = None
    if data.get("investment"):
        inv = data["investment"]
        investment = InvestmentDetails(
            symbol=inv["symbol"],
            name=inv.get("name", ""),
            asset_class=inv.get("asset_class", "etf"),
            market=inv.get("market", "ASX"),
            units=Decimal(str(inv.get("units", 0))),
            unit_price=Decimal(str(inv.get("unit_price", 0))),
            fees=Decimal(str(inv.get("fees", 0))),
        )

    loan = None
    if data.get("loan"):
        ln = data["loan"]
        loan = LoanDetails(
            previous_balance=Decimal(str(ln["previous_balance"])) if ln.get("previous_balance") else None,
            new_balance=Decimal(str(ln["new_balance"])) if ln.get("new_balance") else None,
            interest_rate=Decimal(str(ln["interest_rate"])) if ln.get("interest_rate") else None,
            reason=ln.get("reason", ""),
        )

    created_at = datetime.now(timezone.utc)
    if data.get("created_at"):
        try:
            created_at = datetime.fromisoformat(data["created_at"])
        except (ValueError, TypeError):
            pass

    return ManualTransaction(
        id=UUID(data["id"]),
        transaction_type=ManualTransactionType(data["transaction_type"]),
        date=date.fromisoformat(data["date"]),
        account_key=data["account_key"],
        counterpart_account_key=data.get("counterpart_account_key"),
        amount=Decimal(str(data["amount"])),
        description=data.get("description", ""),
        investment=investment,
        loan=loan,
        notes=data.get("notes", ""),
        created_at=created_at,
    )


def holding_to_dict(h: Holding) -> dict:
    """
    Convert Holding to JSON-serializable dict.

    Parameters
    ----------
    h : Holding
        The holding to serialize.

    Returns
    -------
    dict
        JSON-serializable representation.
    """
    return {
        "symbol": h.symbol,
        "name": h.name,
        "asset_class": h.asset_class,
        "market": h.market,
        "units": str(h.units),
        "cost_basis": str(h.cost_basis),
        "fees_paid": str(h.fees_paid),
        "average_price": str(h.average_price),
        "first_purchase": h.first_purchase.isoformat() if h.first_purchase else None,
        "last_updated": h.last_updated.isoformat(),
    }


def account_holdings_to_dict(ah: AccountHoldings) -> dict:
    """
    Convert AccountHoldings to JSON-serializable dict.

    Parameters
    ----------
    ah : AccountHoldings
        The account holdings to serialize.

    Returns
    -------
    dict
        JSON-serializable representation.
    """
    return {
        "account_key": ah.account_key,
        "holdings": [holding_to_dict(h) for h in ah.holdings],
        "cash_balance": str(ah.cash_balance),
        "last_updated": ah.last_updated.isoformat(),
    }