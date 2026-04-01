# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                           Finance - Services - Double Entry                                          #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Double-entry accounting conversion service.

This module converts single-entry transactions (bank statement imports) into double-entry
journal entries suitable for constructing balance sheets and income statements. The fundamental
accounting equation is: Assets = Liabilities + Equity.

Equity Structure
----------------
Equity is divided into two components:
- **Capital**: Funds received as gifts or contributions (e.g., from parents)
- **Retained Earnings**: Accumulated net income (income minus expenses)

Key Concepts
------------
JournalEntry
    A single leg of a double-entry transaction, representing either a debit or credit to one account.
JournalTransaction
    A complete double-entry transaction containing balanced debit and credit legs.
DoubleEntryConverter
    Service that processes enriched transactions and generates journal entries.

Double-Entry Rules
------------------
1. Transfers between asset accounts are already balanced (debit one, credit another).
2. Expenses decrease assets and decrease equity (specifically, reduce retained earnings).
3. Regular income increases assets and increases retained earnings.
4. Gift income increases assets and increases capital (not retained earnings).
5. Credit card purchases increase liabilities (and may later decrease assets when paid).
6. Loan repayments (like HECS) decrease assets and decrease liabilities.

Example
-------
    from finance.services.double_entry import DoubleEntryConverter
    from finance.models.transaction import Transaction

    converter = DoubleEntryConverter(
        accounts=account_registry,
        equity_account_key="equity_retained_earnings",
        capital_account_key="equity_capital",
    )
    journal_entries = converter.convert_transactions(enriched_transactions)
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from dataclasses import field
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, Field, computed_field, model_validator

from finance.models.account import AccountType

# Type hints for avoiding circular imports
if TYPE_CHECKING:
    from finance.models.account import Account
    from finance.models.transaction import Transaction, Enrichment


# %% 2. Constants --------------------------------------------------------------------------------------------
NAMESPACE_JOURNAL = UUID("a1b2c3d4-e5f6-7890-abcd-ef1234567890")


# %% 3. Enums ------------------------------------------------------------------------------------------------
class EntryType(str, Enum):
    """
    Indicates whether a journal entry is a debit or credit.

    In double-entry accounting:
    - DEBIT increases asset and expense accounts, decreases liability and equity accounts.
    - CREDIT decreases asset and expense accounts, increases liability and equity accounts.

    Attributes
    ----------
    DEBIT : str
        A debit entry (left side of the ledger).
    CREDIT : str
        A credit entry (right side of the ledger).
    """
    DEBIT = "debit"
    CREDIT = "credit"


class JournalSource(str, Enum):
    """
    Source of a journal entry for audit and traceability.

    Attributes
    ----------
    TRANSACTION : str
        Derived automatically from an enriched transaction.
    MANUAL : str
        Manually entered adjustment or correction.
    OPENING_BALANCE : str
        Opening balance entry for account initialization.
    INTEREST_ACCRUAL : str
        Interest accrual on liabilities (e.g., credit card, HECS indexation).
    YEAR_END_CLOSING : str
        Year-end closing entry to transfer retained earnings to capital.
    """
    TRANSACTION = "transaction"
    MANUAL = "manual"
    OPENING_BALANCE = "opening_balance"
    INTEREST_ACCRUAL = "interest_accrual"
    YEAR_END_CLOSING = "year_end_closing"



# %% 4. Journal Entry Models ---------------------------------------------------------------------------------
class JournalEntry(BaseModel):
    """
    A single leg of a double-entry transaction.

    Each journal entry affects one account with either a debit or credit amount.
    Journal entries always come in balanced pairs (or sets) where total debits equal total credits.

    Attributes
    ----------
    id : UUID
        Unique identifier for this journal entry.
    journal_transaction_id : UUID
        Reference to the parent JournalTransaction.
    account_id : UUID
        The account affected by this entry.
    account_key : str
        Human-readable account key (e.g., "anz_everyday", "equity_retained_earnings").
    account_classification : AccountType
        Whether this account is an asset, liability, or equity.
    entry_type : EntryType
        Whether this is a debit or credit entry.
    amount : Decimal
        The monetary amount (always positive).
    entry_date : date
        The date this entry is recorded.
    description : str
        Description of what this entry represents.
    """
    id: UUID = Field(default_factory=uuid4)
    journal_transaction_id: UUID
    account_id: UUID
    account_key: str
    account_classification: AccountType
    entry_type: EntryType
    amount: Decimal = Field(ge=Decimal("0"))
    entry_date: date
    description: str = ""
    category: str | None = None

    @computed_field
    @property
    def signed_amount(self) -> Decimal:
        """
        Return the amount with sign based on entry type.

        For assets: debits are positive (increase), credits are negative (decrease).
        For liabilities/equity: credits are positive (increase), debits are negative (decrease).
        """
        if self.account_classification == AccountType.ASSET:
            return self.amount if self.entry_type == EntryType.DEBIT else -self.amount
        else:
            return self.amount if self.entry_type == EntryType.CREDIT else -self.amount




class JournalTransaction(BaseModel):
    """
    A complete double-entry transaction with balanced debit and credit entries.

    A journal transaction represents one logical financial event, decomposed into
    multiple journal entries that must balance (total debits = total credits).

    Attributes
    ----------
    id : UUID
        Unique identifier for this journal transaction.
    source_transaction_id : UUID | None
        Reference to the originating Transaction, if applicable.
    source : JournalSource
        How this journal transaction was created.
    transaction_date : date
        The date of the original transaction.
    posted_date : date
        The date entries are posted to the ledger (may differ from transaction_date).
    description : str
        Human-readable description of the transaction.
    entries : list[JournalEntry]
        The individual debit and credit entries comprising this transaction.
    created_at : datetime
        Timestamp when this journal transaction was created.

    Notes
    -----
    The model validator ensures that the transaction balances (total debits = total credits).
    """
    id: UUID = Field(default_factory=uuid4)
    source_transaction_id: UUID | None = None
    source: JournalSource = JournalSource.TRANSACTION
    transaction_date: date
    posted_date: date = Field(default_factory=lambda: date.today())
    description: str = ""
    entries: list[JournalEntry] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @computed_field
    @property
    def total_debits(self) -> Decimal:
        """Sum of all debit entry amounts."""
        return sum(
            (e.amount for e in self.entries if e.entry_type == EntryType.DEBIT),
            start=Decimal("0"),
        )

    @computed_field
    @property
    def total_credits(self) -> Decimal:
        """Sum of all credit entry amounts."""
        return sum(
            (e.amount for e in self.entries if e.entry_type == EntryType.CREDIT),
            start=Decimal("0"),
        )

    @computed_field
    @property
    def is_balanced(self) -> bool:
        """Check if debits equal credits."""
        return self.total_debits == self.total_credits

    @model_validator(mode="after")
    def validate_balance(self):
        """Ensure the transaction balances."""
        if self.entries and not self.is_balanced:
            raise ValueError(
                f"Journal transaction is not balanced: "
                f"debits={self.total_debits}, credits={self.total_credits}"
            )
        return self


# %% 5. Liability Account Configuration ----------------------------------------------------------------------
class LiabilityAccountConfig(BaseModel):
    """
    Configuration for a liability account requiring special handling.

    Liability accounts like credit cards and student loans have specific behaviors:
    - Credit cards: purchases create liability, payments reduce it
    - HECS: existing balance that gets repaid through PAYG or voluntary payments

    Attributes
    ----------
    account_key : str
        The account key matching accounts.yaml.
    account_id : UUID
        The account UUID.
    account_type : str
        The type of liability (credit_card, student_loan).
    opening_balance : Decimal
        Initial balance when tracking began (for existing debts like HECS).
    interest_rate : Decimal | None
        Annual interest rate (for credit cards) or indexation rate (for HECS).
    """
    account_key: str
    account_id: UUID
    account_type: str
    opening_balance: Decimal = Decimal("0")
    interest_rate: Decimal | None = None


# %% 6. Double Entry Converter -------------------------------------------------------------------------------
class DoubleEntryConverter:
    """
    Converts enriched transactions into double-entry journal entries.

    The converter examines each enriched transaction and determines:
    1. Whether it's already balanced (transfers between tracked asset accounts)
    2. What offsetting entry is needed (expense → retained earnings, income → retained earnings, gift → capital)
    3. How to handle special cases like credit cards and loan repayments

    Equity Handling
    ---------------
    The converter distinguishes between two types of equity:
    - **Retained Earnings**: For regular income (salary, investment returns, etc.) and expenses
    - **Capital**: For gift contributions (money received from parents/family)

    This separation allows accurate tracking of:
    - How much equity came from your own earnings
    - How much came from external contributions

    Parameters
    ----------
    accounts : dict[str, Any]
        Account registry mapping account keys to Account objects.
    equity_account_key : str
        Key for the retained earnings equity account (default: "equity_retained_earnings").
    capital_account_key : str
        Key for the capital equity account (default: "equity_capital").
    liability_configs : list[LiabilityAccountConfig]
        Configuration for liability accounts requiring special handling.

    Example
    -------
        converter = DoubleEntryConverter(
            accounts=account_registry,
            equity_account_key="equity_retained_earnings",
            capital_account_key="equity_capital",
            liability_configs=[
                LiabilityAccountConfig(
                    account_key="hecs_debt",
                    account_id=hecs_uuid,
                    account_type="student_loan",
                    opening_balance=Decimal("45000.00"),
                )
            ],
        )
        journal_transactions = converter.convert_all(enriched_transactions)
    """

    def __init__(
        self,
        accounts: dict,
        equity_account_key: str = "equity_retained_earnings",
        capital_account_key: str = "equity_capital",
        liability_configs: list[LiabilityAccountConfig] | None = None,
    ):
        self.accounts = accounts
        self.equity_account_key = equity_account_key
        self.capital_account_key = capital_account_key
        self.liability_configs = liability_configs or []

        # Build lookup for liability accounts
        self._liability_lookup: dict[UUID, LiabilityAccountConfig] = {
            cfg.account_id: cfg for cfg in self.liability_configs
        }

        # Track which account IDs are internal (for transfer detection)
        self._internal_account_ids: set[UUID] = set()
        for acc in accounts.values():
            if hasattr(acc, "id"):
                self._internal_account_ids.add(acc.id)
            elif hasattr(acc, "account_id"):
                self._internal_account_ids.add(acc.account_id)

        # Pre-computed UUID -> (key, AccountType) for O(1) lookups
        self._account_by_id: dict[UUID, tuple[str, AccountType]] = {}
        for key, acc in accounts.items():
            acc_id = getattr(acc, "id", None) or getattr(acc, "account_id", None)
            if acc_id:
                acc_type = getattr(acc, "account_type", None)
                if acc_type is not None:
                    type_val = AccountType(acc_type.value if hasattr(acc_type, "value") else acc_type)
                else:
                    type_val = AccountType.ASSET
                self._account_by_id[acc_id] = (key, type_val)

    def _get_account_classification(self, account_id: UUID) -> AccountType:
        """
        Determine the classification (asset/liability/equity) for an account.

        Parameters
        ----------
        account_id : UUID
            The account to classify.

        Returns
        -------
        AccountType
            The high-level classification of the account.
        """
        entry = self._account_by_id.get(account_id)
        if entry:
            return entry[1]
        return AccountType.ASSET

    def _get_account_key(self, account_id: UUID) -> str:
        """Get the human-readable key for an account."""
        entry = self._account_by_id.get(account_id)
        if entry:
            return entry[0]
        return f"unknown_{str(account_id)[:8]}"

    def _get_equity_account(self) -> tuple[UUID, str]:
        """
        Get the equity account for retained earnings.

        Returns
        -------
        tuple[UUID, str]
            The (account_id, account_key) for the retained earnings equity account.
        """
        if self.equity_account_key in self.accounts:
            acc = self.accounts[self.equity_account_key]
            acc_id = getattr(acc, "id", None) or getattr(acc, "account_id", None)
            return acc_id, self.equity_account_key

        # Generate a deterministic UUID for the equity account
        equity_id = uuid5(NAMESPACE_JOURNAL, self.equity_account_key)
        return equity_id, self.equity_account_key

    def _get_capital_account(self) -> tuple[UUID, str]:
        """
        Get the capital equity account for gifts and contributions.

        Capital represents funds received as gifts or contributions (e.g., from parents).
        This is distinct from retained earnings which represents accumulated net income.

        Returns
        -------
        tuple[UUID, str]
            The (account_id, account_key) for the capital equity account.
        """
        if self.capital_account_key in self.accounts:
            acc = self.accounts[self.capital_account_key]
            acc_id = getattr(acc, "id", None) or getattr(acc, "account_id", None)
            return acc_id, self.capital_account_key

        # Generate a deterministic UUID for the capital account
        capital_id = uuid5(NAMESPACE_JOURNAL, self.capital_account_key)
        return capital_id, self.capital_account_key

    def _is_gift_transaction(self, category: str | None) -> bool:
        """
        Check if a transaction category indicates a gift.

        Parameters
        ----------
        category : str | None
            The transaction category.

        Returns
        -------
        bool
            True if this is a gift transaction.
        """
        if category is None:
            return False
        return category.lower() in ("gift_received", "gift")

    def _is_internal_transfer(self, raw, enrichment) -> bool:
        """
        Check if a transaction is a transfer between internal asset accounts.

        Internal transfers are already double-entry compliant: one account is debited,
        another is credited. We detect internal transfers using:
        1. The transfer_link_id on the raw transaction (canonical indicator)
        2. Both from_account_id and to_account_id being set in enrichment

        Parameters
        ----------
        raw : TransactionRaw
            The raw transaction data containing transfer_link_id.
        enrichment : Enrichment
            The enrichment data containing from/to account IDs.

        Returns
        -------
        bool
            True if this is an internal transfer between tracked accounts.
        """
        # Check for transfer_link_id on raw transaction (most reliable indicator)
        transfer_link_id = getattr(raw, "transfer_link_id", None)
        if transfer_link_id is not None:
            return True

        # Fallback: check enrichment for transfer type with both accounts
        if enrichment is None:
            return False

        transaction_type = getattr(enrichment, "transaction_type", None)
        if transaction_type is None:
            return False

        type_value = transaction_type.value if hasattr(transaction_type, "value") else str(transaction_type)
        if type_value != "transfer":
            return False

        from_id = getattr(enrichment, "from_account_id", None)
        to_id = getattr(enrichment, "to_account_id", None)

        # Both accounts must be set for it to be a complete internal transfer
        return from_id is not None and to_id is not None

    def _is_liability_source(self, account_id: UUID) -> bool:
        """Check if the source account is a liability (e.g., credit card purchase)."""
        return account_id in self._liability_lookup

    def _generate_journal_id(self, source_transaction_id: UUID, suffix: str = "") -> UUID:
        """Generate a deterministic UUID for a journal transaction."""
        seed = f"{source_transaction_id}{suffix}"
        return uuid5(NAMESPACE_JOURNAL, seed)

    def _generate_entry_id(self, journal_id: UUID, account_key: str, entry_type: str) -> UUID:
        """Generate a deterministic UUID for a journal entry."""
        seed = f"{journal_id}{account_key}{entry_type}"
        return uuid5(NAMESPACE_JOURNAL, seed)

    def convert_transaction(self, txn) -> JournalTransaction | None:
        """
        Convert a single enriched transaction to a journal transaction.

        Parameters
        ----------
        txn : Transaction
            The enriched transaction to convert.

        Returns
        -------
        JournalTransaction | None
            The journal transaction with balanced entries, or None if the transaction
            cannot be converted (e.g., incomplete enrichment).

        Notes
        -----
        The conversion logic:
        1. Internal transfers (both sides tracked): No conversion needed, already balanced.
           We return a journal entry with both legs for completeness.
        2. Income: Asset increases (debit), Equity increases (credit).
        3. Expense: Asset decreases (credit), Equity decreases (debit).
        4. Credit card purchase: Liability increases (credit), Equity decreases (debit).
        5. Loan repayment: Asset decreases (credit), Liability decreases (debit).
        """
        # Extract components
        raw = getattr(txn, "transaction_raw", None)
        enrichment = getattr(txn, "enrichment", None)

        if raw is None:
            return None

        # Get transaction details
        txn_date = getattr(raw, "date", None) or date.today()
        amount = getattr(raw, "amount", Decimal("0"))
        direction = getattr(raw, "direction", None)
        account_id = getattr(raw, "account_id", None)
        description = getattr(enrichment, "description", "") if enrichment else ""

        if account_id is None:
            return None

        # Determine transaction type
        txn_type = None
        if enrichment is not None:
            txn_type_raw = getattr(enrichment, "transaction_type", None)
            if txn_type_raw is not None:
                txn_type = txn_type_raw.value if hasattr(txn_type_raw, "value") else str(txn_type_raw)

        # Generate IDs
        source_id = getattr(raw, "id", None) or uuid4()
        journal_id = self._generate_journal_id(source_id)

        # Get account details
        account_key = self._get_account_key(account_id)
        account_classification = self._get_account_classification(account_id)

        # Get account name from transaction data for better descriptions
        account_name = getattr(raw, "account_name", None) or account_key

        entries = []

        # Case 1: Internal transfer (between tracked asset accounts)
        if self._is_internal_transfer(raw, enrichment):
            from_id = enrichment.from_account_id
            to_id = enrichment.to_account_id
            from_key = self._get_account_key(from_id)
            to_key = self._get_account_key(to_id)

            # Get account names from enrichment or raw data
            from_name = from_key
            to_name = to_key
            if hasattr(raw, "transfer_counterpart_account_name"):
                counterpart_name = raw.transfer_counterpart_account_name
                if counterpart_name:
                    # Determine which account is the counterpart based on direction
                    direction_value = direction.value if hasattr(direction, "value") else str(direction)
                    if direction_value == "outflow":
                        to_name = counterpart_name
                        from_name = account_name
                    else:
                        from_name = counterpart_name
                        to_name = account_name

            # Debit the receiving account (assets increase with debits)
            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, to_key, "debit"),
                    journal_transaction_id=journal_id,
                    account_id=to_id,
                    account_key=to_key,
                    account_classification=AccountType.ASSET,
                    entry_type=EntryType.DEBIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=f"Transfer in from {from_name}",
                )
            )

            # Credit the sending account (assets decrease with credits)
            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, from_key, "credit"),
                    journal_transaction_id=journal_id,
                    account_id=from_id,
                    account_key=from_key,
                    account_classification=AccountType.ASSET,
                    entry_type=EntryType.CREDIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=f"Transfer out to {to_name}",
                )
            )

            return JournalTransaction(
                id=journal_id,
                source_transaction_id=source_id,
                source=JournalSource.TRANSACTION,
                transaction_date=txn_date,
                posted_date=txn_date,
                description=description or f"Transfer: {from_name} → {to_name}",
                entries=entries,
            )

        # Case 2: Income transaction
        if txn_type == "income":
            # Get category from enrichment
            category = None
            if enrichment is not None:
                category_obj = getattr(enrichment, "category", None)
                if category_obj is not None:
                    if hasattr(category_obj, "value"):
                        category = category_obj.value
                    else:
                        category = str(category_obj)

            # Determine which equity account to use:
            # - Gifts go to Capital (contributions from parents/family)
            # - Regular income goes to Retained Earnings
            if self._is_gift_transaction(category):
                target_equity_id, target_equity_key = self._get_capital_account()
                equity_description = "Gift contribution to capital"
            else:
                target_equity_id, target_equity_key = self._get_equity_account()
                equity_description = "Income to retained earnings"

            # Debit asset account (increase)
            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, account_key, "debit"),
                    journal_transaction_id=journal_id,
                    account_id=account_id,
                    account_key=account_key,
                    account_classification=AccountType.ASSET,
                    entry_type=EntryType.DEBIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=f"Income received: {description}",
                    category=category,
                )
            )

            # Credit equity account (increase) - Capital for gifts, Retained Earnings for income
            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, target_equity_key, "credit"),
                    journal_transaction_id=journal_id,
                    account_id=target_equity_id,
                    account_key=target_equity_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.CREDIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=equity_description,
                    category=category,
                )
            )

            return JournalTransaction(
                id=journal_id,
                source_transaction_id=source_id,
                source=JournalSource.TRANSACTION,
                transaction_date=txn_date,
                posted_date=txn_date,
                description=description or f"Income: {category}" if category else "Income",
                entries=entries,
            )

        # Case 3: Expense transaction
        if txn_type == "expense":
            equity_id, equity_key = self._get_equity_account()

            # Get category from enrichment
            category = None
            if enrichment is not None:
                category_obj = getattr(enrichment, "category", None)
                if category_obj is not None:
                    # Convert enum to string if needed
                    if hasattr(category_obj, "value"):
                        category = category_obj.value
                    else:
                        category = str(category_obj)

            # Debit equity account (decrease - expenses reduce equity)
            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, equity_key, "debit"),
                    journal_transaction_id=journal_id,
                    account_id=equity_id,
                    account_key=equity_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.DEBIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=f"Expense from equity",
                    category=category,  # Store category here
                )
            )

            # Credit asset account (decrease)
            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, account_key, "credit"),
                    journal_transaction_id=journal_id,
                    account_id=account_id,
                    account_key=account_key,
                    account_classification=AccountType.ASSET,
                    entry_type=EntryType.CREDIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=f"Expense paid: {description}",
                    category=category,  # Store category here too
                )
            )

            return JournalTransaction(
                id=journal_id,
                source_transaction_id=source_id,
                source=JournalSource.TRANSACTION,
                transaction_date=txn_date,
                posted_date=txn_date,
                description=description or f"Expense: {category}" if category else "Expense",
                entries=entries,
            )

        # Case 4: Unclassified transaction - treat based on direction
        # This handles transactions that haven't been fully enriched
        direction_value = direction.value if hasattr(direction, "value") else str(direction)

        if direction_value == "inflow":
            # Treat as income
            equity_id, equity_key = self._get_equity_account()

            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, account_key, "debit"),
                    journal_transaction_id=journal_id,
                    account_id=account_id,
                    account_key=account_key,
                    account_classification=AccountType.ASSET,
                    entry_type=EntryType.DEBIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=f"Inflow: {description}",
                )
            )

            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, equity_key, "credit"),
                    journal_transaction_id=journal_id,
                    account_id=equity_id,
                    account_key=equity_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.CREDIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=f"Inflow to equity: {description}",
                )
            )
        else:
            # Treat as expense (outflow)
            equity_id, equity_key = self._get_equity_account()

            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, equity_key, "debit"),
                    journal_transaction_id=journal_id,
                    account_id=equity_id,
                    account_key=equity_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.DEBIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=f"Outflow from equity: {description}",
                )
            )

            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, account_key, "credit"),
                    journal_transaction_id=journal_id,
                    account_id=account_id,
                    account_key=account_key,
                    account_classification=AccountType.ASSET,
                    entry_type=EntryType.CREDIT,
                    amount=amount,
                    entry_date=txn_date,
                    description=f"Outflow: {description}",
                )
            )

        return JournalTransaction(
            id=journal_id,
            source_transaction_id=source_id,
            source=JournalSource.TRANSACTION,
            transaction_date=txn_date,
            posted_date=txn_date,
            description=description or "Unclassified transaction",
            entries=entries,
        )

    def convert_all(self, transactions: list) -> list[JournalTransaction]:
        """
        Convert a list of enriched transactions to journal transactions.

        Internal transfers are deduplicated: both sides of a transfer share the same
        transfer_link_id, but only one journal transaction is created.

        Parameters
        ----------
        transactions : list[Transaction]
            The enriched transactions to convert.

        Returns
        -------
        list[JournalTransaction]
            The converted journal transactions, excluding any that could not be converted.
        """
        journal_transactions = []
        processed_transfer_links: set[UUID] = set()

        for txn in transactions:
            # Check for duplicate internal transfers
            raw = getattr(txn, "transaction_raw", None)
            if raw is not None:
                transfer_link_id = getattr(raw, "transfer_link_id", None)
                if transfer_link_id is not None:
                    if transfer_link_id in processed_transfer_links:
                        # Skip - we've already processed the other side of this transfer
                        continue
                    # Mark this transfer as processed
                    processed_transfer_links.add(transfer_link_id)

            result = self.convert_transaction(txn)
            if result is not None:
                journal_transactions.append(result)

        return journal_transactions

    def create_opening_balance_entry(
        self,
        account_id: UUID,
        account_key: str,
        account_classification: AccountType,
        balance: Decimal,
        as_of_date: date,
    ) -> JournalTransaction:
        """
        Create an opening balance journal entry for an account.

        Used to initialize account balances when starting to track accounts,
        particularly for liabilities like HECS where a balance already exists.

        Parameters
        ----------
        account_id : UUID
            The account to initialize.
        account_key : str
            Human-readable account key.
        account_classification : AccountType
            Whether asset, liability, or equity.
        balance : Decimal
            The opening balance amount.
        as_of_date : date
            The date as of which this balance applies.

        Returns
        -------
        JournalTransaction
            A balanced journal entry establishing the opening balance.
        """
        journal_id = self._generate_journal_id(account_id, f"_opening_{as_of_date}")
        equity_id, equity_key = self._get_equity_account()

        entries = []

        if account_classification == AccountType.ASSET:
            # Asset with positive balance: Debit asset, Credit equity
            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, account_key, "debit"),
                    journal_transaction_id=journal_id,
                    account_id=account_id,
                    account_key=account_key,
                    account_classification=account_classification,
                    entry_type=EntryType.DEBIT,
                    amount=balance,
                    entry_date=as_of_date,
                    description=f"Opening balance: {account_key}",
                )
            )
            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, equity_key, "credit"),
                    journal_transaction_id=journal_id,
                    account_id=equity_id,
                    account_key=equity_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.CREDIT,
                    amount=balance,
                    entry_date=as_of_date,
                    description=f"Opening equity for: {account_key}",
                )
            )

        elif account_classification == AccountType.LIABILITY:
            # Liability with positive balance: Debit equity, Credit liability
            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, equity_key, "debit"),
                    journal_transaction_id=journal_id,
                    account_id=equity_id,
                    account_key=equity_key,
                    account_classification=AccountType.EQUITY,
                    entry_type=EntryType.DEBIT,
                    amount=balance,
                    entry_date=as_of_date,
                    description=f"Opening equity for liability: {account_key}",
                )
            )
            entries.append(
                JournalEntry(
                    id=self._generate_entry_id(journal_id, account_key, "credit"),
                    journal_transaction_id=journal_id,
                    account_id=account_id,
                    account_key=account_key,
                    account_classification=account_classification,
                    entry_type=EntryType.CREDIT,
                    amount=balance,
                    entry_date=as_of_date,
                    description=f"Opening balance: {account_key}",
                )
            )

        return JournalTransaction(
            id=journal_id,
            source_transaction_id=None,
            source=JournalSource.OPENING_BALANCE,
            transaction_date=as_of_date,
            posted_date=as_of_date,
            description=f"Opening balance for {account_key}",
            entries=entries,
        )

    def create_credit_card_purchase(
        self,
        credit_card_account_id: UUID,
        credit_card_key: str,
        amount: Decimal,
        purchase_date: date,
        description: str = "",
    ) -> JournalTransaction:
        """
        Create a journal entry for a credit card purchase.

        Credit card purchases increase liability (what you owe) and decrease equity
        (you've consumed value but haven't paid yet). The asset accounts are unaffected
        until payment is made.

        This is the entry for the PURCHASE. When the credit card is PAID OFF, use
        create_liability_repayment() which decreases both liability and assets.

        Parameters
        ----------
        credit_card_account_id : UUID
            The credit card liability account.
        credit_card_key : str
            Human-readable credit card account key.
        amount : Decimal
            The purchase amount.
        purchase_date : date
            The date of the purchase.
        description : str
            Description of the purchase.

        Returns
        -------
        JournalTransaction
            A balanced journal entry for the credit card purchase.
        """
        journal_id = self._generate_journal_id(credit_card_account_id, f"_purchase_{purchase_date}_{amount}")
        equity_id, equity_key = self._get_equity_account()

        entries = [
            # Debit equity (decrease - expense reduces equity)
            JournalEntry(
                id=self._generate_entry_id(journal_id, equity_key, "debit"),
                journal_transaction_id=journal_id,
                account_id=equity_id,
                account_key=equity_key,
                account_classification=AccountType.EQUITY,
                entry_type=EntryType.DEBIT,
                amount=amount,
                entry_date=purchase_date,
                description=f"Credit card expense: {description}",
            ),
            # Credit liability (increase - credit card balance increases)
            JournalEntry(
                id=self._generate_entry_id(journal_id, credit_card_key, "credit"),
                journal_transaction_id=journal_id,
                account_id=credit_card_account_id,
                account_key=credit_card_key,
                account_classification=AccountType.LIABILITY,
                entry_type=EntryType.CREDIT,
                amount=amount,
                entry_date=purchase_date,
                description=f"Credit card purchase: {description}",
            ),
        ]

        return JournalTransaction(
            id=journal_id,
            source_transaction_id=None,
            source=JournalSource.TRANSACTION,
            transaction_date=purchase_date,
            posted_date=purchase_date,
            description=description or f"Credit card purchase: {credit_card_key}",
            entries=entries,
        )

    def create_credit_card_payment(
        self,
        credit_card_account_id: UUID,
        credit_card_key: str,
        asset_account_id: UUID,
        asset_key: str,
        amount: Decimal,
        payment_date: date,
        description: str = "",
    ) -> JournalTransaction:
        """
        Create a journal entry for a credit card payment.

        When you pay your credit card bill, you decrease your liability (what you owe)
        and decrease your assets (cash leaving bank account).

        Parameters
        ----------
        credit_card_account_id : UUID
            The credit card liability account being paid.
        credit_card_key : str
            Human-readable credit card account key.
        asset_account_id : UUID
            The bank account paying the bill.
        asset_key : str
            Human-readable asset account key.
        amount : Decimal
            The payment amount.
        payment_date : date
            The date of payment.
        description : str
            Optional description.

        Returns
        -------
        JournalTransaction
            A balanced journal entry for the payment.
        """
        journal_id = self._generate_journal_id(credit_card_account_id, f"_payment_{payment_date}_{amount}")

        entries = [
            # Debit liability (decrease - reducing what you owe)
            JournalEntry(
                id=self._generate_entry_id(journal_id, credit_card_key, "debit"),
                journal_transaction_id=journal_id,
                account_id=credit_card_account_id,
                account_key=credit_card_key,
                account_classification=AccountType.LIABILITY,
                entry_type=EntryType.DEBIT,
                amount=amount,
                entry_date=payment_date,
                description=f"Credit card payment: {description}",
            ),
            # Credit asset (decrease - cash leaving account)
            JournalEntry(
                id=self._generate_entry_id(journal_id, asset_key, "credit"),
                journal_transaction_id=journal_id,
                account_id=asset_account_id,
                account_key=asset_key,
                account_classification=AccountType.ASSET,
                entry_type=EntryType.CREDIT,
                amount=amount,
                entry_date=payment_date,
                description=f"Payment to credit card: {description}",
            ),
        ]

        return JournalTransaction(
            id=journal_id,
            source_transaction_id=None,
            source=JournalSource.TRANSACTION,
            transaction_date=payment_date,
            posted_date=payment_date,
            description=description or f"Credit card payment: {credit_card_key}",
            entries=entries,
        )

    def create_interest_accrual(
        self,
        liability_account_id: UUID,
        liability_key: str,
        amount: Decimal,
        accrual_date: date,
        description: str = "",
    ) -> JournalTransaction:
        """
        Create a journal entry for interest accrual on a liability.

        Interest accrual increases both the liability (you owe more) and decreases
        equity (it's an expense, even though no cash moved yet).

        This applies to credit card interest, loan interest, and HECS indexation.

        Parameters
        ----------
        liability_account_id : UUID
            The liability account accruing interest.
        liability_key : str
            Human-readable liability account key.
        amount : Decimal
            The interest/indexation amount.
        accrual_date : date
            The date of accrual.
        description : str
            Description (e.g., "HECS indexation 2024", "Credit card interest March 2024").

        Returns
        -------
        JournalTransaction
            A balanced journal entry for the interest accrual.
        """
        journal_id = self._generate_journal_id(liability_account_id, f"_interest_{accrual_date}_{amount}")
        equity_id, equity_key = self._get_equity_account()

        entries = [
            # Debit equity (decrease - interest expense)
            JournalEntry(
                id=self._generate_entry_id(journal_id, equity_key, "debit"),
                journal_transaction_id=journal_id,
                account_id=equity_id,
                account_key=equity_key,
                account_classification=AccountType.EQUITY,
                entry_type=EntryType.DEBIT,
                amount=amount,
                entry_date=accrual_date,
                description=f"Interest expense: {description}",
            ),
            # Credit liability (increase - balance grows due to interest)
            JournalEntry(
                id=self._generate_entry_id(journal_id, liability_key, "credit"),
                journal_transaction_id=journal_id,
                account_id=liability_account_id,
                account_key=liability_key,
                account_classification=AccountType.LIABILITY,
                entry_type=EntryType.CREDIT,
                amount=amount,
                entry_date=accrual_date,
                description=f"Interest accrued: {description}",
            ),
        ]

        return JournalTransaction(
            id=journal_id,
            source_transaction_id=None,
            source=JournalSource.INTEREST_ACCRUAL,
            transaction_date=accrual_date,
            posted_date=accrual_date,
            description=description or f"Interest accrual: {liability_key}",
            entries=entries,
        )

    def create_liability_repayment(
        self,
        liability_account_id: UUID,
        liability_key: str,
        asset_account_id: UUID,
        asset_key: str,
        amount: Decimal,
        payment_date: date,
        description: str = "",
    ) -> JournalTransaction:
        """
        Create a journal entry for a liability repayment (e.g., HECS, credit card).

        Liability repayments decrease both the asset (cash paid) and the liability (debt reduced).

        Parameters
        ----------
        liability_account_id : UUID
            The liability account being paid down.
        liability_key : str
            Human-readable liability account key.
        asset_account_id : UUID
            The asset account funds are drawn from.
        asset_key : str
            Human-readable asset account key.
        amount : Decimal
            The payment amount.
        payment_date : date
            The date of payment.
        description : str
            Optional description of the payment.

        Returns
        -------
        JournalTransaction
            A balanced journal entry for the repayment.
        """
        journal_id = self._generate_journal_id(liability_account_id, f"_repayment_{payment_date}_{amount}")

        entries = [
            # Debit liability (decrease - liabilities decrease with debits)
            JournalEntry(
                id=self._generate_entry_id(journal_id, liability_key, "debit"),
                journal_transaction_id=journal_id,
                account_id=liability_account_id,
                account_key=liability_key,
                account_classification=AccountType.LIABILITY,
                entry_type=EntryType.DEBIT,
                amount=amount,
                entry_date=payment_date,
                description=f"Debt repayment: {description}",
            ),
            # Credit asset (decrease - assets decrease with credits)
            JournalEntry(
                id=self._generate_entry_id(journal_id, asset_key, "credit"),
                journal_transaction_id=journal_id,
                account_id=asset_account_id,
                account_key=asset_key,
                account_classification=AccountType.ASSET,
                entry_type=EntryType.CREDIT,
                amount=amount,
                entry_date=payment_date,
                description=f"Payment for: {description}",
            ),
        ]

        return JournalTransaction(
            id=journal_id,
            source_transaction_id=None,
            source=JournalSource.MANUAL,
            transaction_date=payment_date,
            posted_date=payment_date,
            description=description or f"Liability repayment: {liability_key}",
            entries=entries,
        )


# %% 7. Utility Functions ------------------------------------------------------------------------------------
def is_double_entry_required(txn) -> bool:
    """
    Determine if a transaction requires double-entry conversion.

    Internal transfers between tracked asset accounts are already balanced and don't need conversion.
    All other transactions require a corresponding equity or liability entry.

    Parameters
    ----------
    txn : Transaction
        The enriched transaction to check.

    Returns
    -------
    bool
        True if the transaction needs double-entry conversion, False if already balanced.
    """
    enrichment = getattr(txn, "enrichment", None)
    if enrichment is None:
        return True

    txn_type = getattr(enrichment, "transaction_type", None)
    if txn_type is None:
        return True

    type_value = txn_type.value if hasattr(txn_type, "value") else str(txn_type)

    # Transfers between internal accounts are already balanced
    if type_value == "transfer":
        from_id = getattr(enrichment, "from_account_id", None)
        to_id = getattr(enrichment, "to_account_id", None)
        # If both sides are tracked, it's already balanced
        return from_id is None or to_id is None

    # All other types need conversion
    return True