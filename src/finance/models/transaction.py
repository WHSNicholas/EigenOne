# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                            Finance - Models - Transaction                                            #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Transaction models for the personal finance system.

This module defines the core transaction data structures including raw statement imports,
enrichment annotations, and the unified Transaction model that combines both.

Data Flow
---------
1. TransactionRaw: Imported from bank statements (PDF/CSV), contains unmodified source data
2. Enrichment: Applied during categorisation, contains semantic interpretation
3. Transaction: Combines raw + enrichment for analysis and reporting

Key Components
--------------
TransactionRaw
    Raw transaction line imported from a statement source with minimal metadata.
Enrichment
    Annotation and categorisation applied to a raw transaction.
Transaction
    Unified record combining raw data and optional enrichment.
TransactionDirection
    Direction of cash flow (inflow/outflow).
TransactionType
    Semantic type after enrichment (income/expense/transfer).
IncomeCategory, ExpenseCategory, TransferCategory
    Category labels for each transaction type.

Example
-------
    from finance.models.transaction import TransactionRaw, TransactionDirection, Enrichment

    # Import a raw transaction
    raw = TransactionRaw(
        date=date(2025, 1, 15),
        amount=Decimal("50.00"),
        direction=TransactionDirection.OUTFLOW,
        description="woolworths sydney",
        account_id=everyday_id,
    )

    # Apply enrichment
    enrichment = Enrichment(
        transaction_id=raw.id,
        transaction_type=TransactionType.EXPENSE,
        category=ExpenseCategory.GROCERIES,
        from_account_id=everyday_id,
    )
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
import hashlib
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, computed_field, model_validator


# %% 2. Enums ------------------------------------------------------------------------------------------------
class TransactionDirection(str, Enum):
    """
    Direction of cash flow for a raw statement line.

    Used on TransactionRaw to indicate whether the statement line is an inflow (money coming
    into the account) or an outflow (money leaving the account). Amounts are stored as positive
    numbers and the direction determines the signed amount.

    Attributes:
        INFLOW: Money enters the account (credit). Example: salary payment.
        OUTFLOW: Money leaves the account (debit). Example: card purchase.
    """

    INFLOW = "inflow"
    OUTFLOW = "outflow"


class TransactionSource(str, Enum):
    """
    Origin of the transaction record.

    Tracks how the raw transaction data entered the system. Used for provenance, debugging,
    and prioritising which source to trust if conflicts occur.

    Attributes:
        BANK_STATEMENT: Imported from a bank statement export (CSV/PDF/API).
        MANUAL_ENTRY: Entered manually by the user.
        LEGACY_IMPORT: Imported from a legacy dataset or older spreadsheet system.
    """

    BANK_STATEMENT = "bank_statement"
    MANUAL_ENTRY = "manual_entry"
    LEGACY_IMPORT = "legacy_import"


class TransactionType(str, Enum):
    """
    High-level semantic type for an enriched transaction.

    Assigned during enrichment and determines how a transaction is treated in analysis
    and reporting.

    Attributes:
        INCOME: Inflows that increase income (salary, dividends).
        EXPENSE: Outflows that represent consumption (groceries, rent).
        TRANSFER: Movement between accounts, not counted as income or expense.
    """

    INCOME = "income"
    EXPENSE = "expense"
    TRANSFER = "transfer"


class IncomeCategory(str, Enum):
    """
    Category labels for income transactions.

    Classifies INCOME transactions for reporting, budgeting, and analytics.

    Attributes:
        SALARY: Employment income paid by an employer.
        INVESTMENT_RETURN: Investment returns including dividends.
        TAX_REFUND: Tax refund payments.
        CASHBACK: Cashback, rewards, or rebates credited back.
        GIFT_RECEIVED: Gifts received as money.
        OTHER: Fallback income category.
    """

    SALARY = "salary"
    INVESTMENT_RETURN = "investment_return"
    TAX_REFUND = "tax_refund"
    CASHBACK = "cashback"
    GIFT_RECEIVED = "gift_received"
    OTHER = "other"


class ExpenseCategory(str, Enum):
    """
    Category labels for expense transactions.

    Classifies EXPENSE transactions for reporting, budgeting, and spend analytics.

    Attributes:
        HOUSING: Rent, mortgage payments, strata, and housing-related costs.
        UTILITIES: Electricity, gas, water, internet, and similar services.
        GROCERIES: Supermarkets and household food supplies.
        TRANSPORT: Public transport, fuel, rideshare, tolls, parking.
        HEALTH: Medical, dental, pharmacy, health insurance.
        PET: Pet food, vet, grooming, pet supplies.
        DINING: Restaurants, cafes, takeaway, delivery.
        LEISURE: Entertainment, hobbies, subscriptions, activities.
        HOLIDAYS: Travel, accommodation, flights, holiday spending.
        SHOPPING: Retail purchases, clothing, general shopping.
        BLESS: Charitable giving, tithes, and similar giving.
        OTHER: Fallback expense category.
    """

    HOUSING = "housing"
    UTILITIES = "utilities"
    GROCERIES = "groceries"
    TRANSPORT = "transport"
    HEALTH = "health"
    PET = "pet"
    DINING = "dining"
    LEISURE = "leisure"
    HOLIDAYS = "holidays"
    SHOPPING = "shopping"
    BLESS = "bless"
    OTHER = "other"


class TransferCategory(str, Enum):
    """
    Category labels for transfer transactions.

    Classifies TRANSFER transactions. Transfers move funds between accounts or internal
    buckets and are typically excluded from income/expense totals in spend analytics.

    Attributes:
        SAVINGS_EMERGENCY: Transfers for an emergency buffer.
        SAVINGS_HOME: Transfers for a home deposit or housing goal.
        INTERNAL_TRANSFER: General internal transfer between accounts.
        INVESTMENT: Transfers as investment contributions.
        EXTRAVAGANCE: Transfers for discretionary or luxury spending buckets.
        EVERYDAY: Transfers to top up everyday spending funds.
        OTHER: Fallback transfer category.
    """

    SAVINGS_EMERGENCY = "savings_emergency"
    SAVINGS_HOME = "savings_home"
    INTERNAL_TRANSFER = "internal_transfer"
    INVESTMENT = "investment"
    EXTRAVAGANCE = "extravagance"
    EVERYDAY = "everyday"
    OTHER = "other"


class AnnotationSource(str, Enum):
    """
    Provenance of enrichment data.

    Records how an enrichment decision was produced. Used for auditability and for
    deciding when annotations should be reviewed.

    Attributes:
        MANUAL: Set directly by a user.
        RULE: Set by a deterministic rule (description matching).
        LEGACY_IMPORT: Imported from a previous system.
    """

    MANUAL = "manual"
    RULE = "rule"
    LEGACY_IMPORT = "legacy"


# %% 3. Raw Transaction --------------------------------------------------------------------------------------
class TransactionRaw(BaseModel):
    """
    A raw transaction line imported from a statement source.

    Stores the unmodified information as it appears in a bank statement (or other source),
    plus minimal metadata required for deduplication and linking. Categorisation and semantic
    meaning are added later during enrichment.

    Attributes:
        id: Internal unique identifier (UUID). Generated automatically.
        fingerprint: Deterministic hash for deduplication. Generated automatically.
        date: Transaction date from the statement.
        amount: Absolute transaction amount (always positive).
        direction: Inflow or outflow indicator.
        description: Transaction description from the statement.
        account_id: UUID of the account this statement line belongs to.
        account_name: Human-readable account name (optional).
        transfer_link_id: Shared UUID linking both sides of an internal transfer.
        transfer_counterpart_account_id: UUID of the other account in a transfer.
        transfer_counterpart_account_name: Name of the other account in a transfer.
        statement_balance: Running balance shown on the statement.
        effective_date: Processing/effective date if different from transaction date.
        source: Origin of the transaction record.
        source_file: Path to the source file.
        source_row: Row number in the source file.
        imported_at: Timestamp when the transaction was imported.

    Notes:
        Amounts are stored as positive values. Use signed_amount for direction-aware math.
    """

    # Identity
    id: UUID = Field(default_factory=uuid4)
    fingerprint: str = Field(default="")

    # Core fields
    date: date
    amount: Decimal = Field(gt=Decimal("0"))
    direction: TransactionDirection
    description: str = Field(min_length=1)

    # Account links
    account_id: UUID
    account_name: str | None = None
    transfer_link_id: UUID | None = None
    transfer_counterpart_account_id: UUID | None = None
    transfer_counterpart_account_name: str | None = None

    # Statement metadata
    statement_balance: Decimal | None = None
    effective_date: date | None = None

    # Import metadata
    source: TransactionSource = TransactionSource.BANK_STATEMENT
    source_file: str | None = None
    source_row: int | None = None
    imported_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def generate_fingerprint(self) -> str:
        """
        Generate a deterministic fingerprint for deduplication.

        The fingerprint is derived from stable fields so that importing the same statement
        line twice produces the same fingerprint.

        Returns:
            A short hexadecimal fingerprint string (32 characters).

        Notes:
            Changing which fields participate in the fingerprint will affect deduplication.
        """
        components = [
            self.date.isoformat(),
            str(self.amount),
            self.direction.value,
            self.description,
            str(self.account_id),
            str(self.statement_balance) if self.statement_balance is not None else "",
            str(self.source_row) if self.source_row is not None else "",
        ]
        raw = "|".join(components)
        return hashlib.sha256(raw.encode()).hexdigest()[:32]

    @computed_field
    @property
    def signed_amount(self) -> Decimal:
        """
        Return the amount with sign applied based on direction.

        Returns:
            Positive for inflow, negative for outflow.
        """
        if self.direction == TransactionDirection.INFLOW:
            return self.amount
        return -self.amount

    @computed_field
    @property
    def is_internal_transfer(self) -> bool:
        """
        Indicate whether this raw line is part of a linked internal transfer.

        Returns:
            True when transfer_link_id is set.
        """
        return self.transfer_link_id is not None

    def model_post_init(self, __context) -> None:
        """
        Populate missing derived fields after model creation.

        Ensures fingerprint is set when not provided explicitly.
        """
        if not self.fingerprint:
            object.__setattr__(self, 'fingerprint', self.generate_fingerprint())


# %% 4. Enrichment -------------------------------------------------------------------------------------------
class Enrichment(BaseModel):
    """
    Annotation and categorisation applied to a raw transaction.

    Stores the human or system interpretation of a raw statement line, including
    transaction type, category, counterparties, account links, and provenance.

    Attributes:
        transaction_id: UUID of the associated TransactionRaw.
        category: Category label appropriate for the transaction type.
        transaction_type: Semantic type (income, expense, transfer).
        counterparty_id: UUID of the counterparty entity.
        from_account_id: Source account for expenses and transfers.
        to_account_id: Destination account for income and transfers.
        description: Enriched/cleaned description for display.
        tags: Flexible tag list for grouping beyond categories.
        notes: Optional free-text notes.
        source: How the enrichment was produced (manual, rule, ML).
        applied_rule: Name of the rule that produced this enrichment.
        confidence: Confidence score between 0.0 and 1.0.
        is_reviewed: Whether the enrichment has been manually reviewed.
        reviewed_at: Timestamp of the review.
        created_at: Timestamp when the enrichment was created.
        updated_at: Timestamp when the enrichment was last updated.

    Raises:
        ValueError: If category is incompatible with transaction_type, account links
            are invalid, confidence is out of range, or timestamps are inconsistent.
    """

    # Identity
    transaction_id: UUID

    # Categorization
    category: IncomeCategory | ExpenseCategory | TransferCategory | None = None
    transaction_type: TransactionType
    counterparty_id: UUID | None = None

    # Account flow
    from_account_id: UUID | None = None
    to_account_id: UUID | None = None

    # Description
    description: str | None = None

    # Tags
    tags: list[str] = Field(default_factory=list)
    notes: str | None = None

    # Provenance
    source: AnnotationSource = AnnotationSource.MANUAL
    applied_rule: str | None = None
    confidence: float = 1.0
    is_reviewed: bool = False
    reviewed_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def validate_enrichment(self):
        """
        Validate internal consistency of enrichment fields.

        Enforces:
            - Category is compatible with transaction_type
            - Required account links exist for each transaction_type
            - Transfer account IDs are both present and differ (for internal transfers)
            - Confidence is within 0.0 to 1.0
            - Review fields are consistent
            - updated_at is not earlier than created_at

        Raises:
            ValueError: If any consistency rule is violated.
        """
        # 1. Category validation
        if self.category is not None:
            expected = {
                TransactionType.INCOME: IncomeCategory,
                TransactionType.EXPENSE: ExpenseCategory,
                TransactionType.TRANSFER: TransferCategory,
            }[self.transaction_type]

            if not isinstance(self.category, expected):
                raise ValueError(
                    f"{self.transaction_type.value} transactions must use {expected.__name__}, "
                    f"got {type(self.category).__name__}"
                )

        # 2. Account links
        if self.transaction_type == TransactionType.INCOME:
            if self.from_account_id is not None:
                raise ValueError("Income should not have from_account_id")
            if self.to_account_id is None:
                raise ValueError("Income must have to_account_id")

        elif self.transaction_type == TransactionType.EXPENSE:
            if self.from_account_id is None:
                raise ValueError("Expense must have from_account_id")
            if self.to_account_id is not None:
                raise ValueError("Expense should not have to_account_id")

        elif self.transaction_type == TransactionType.TRANSFER:
            # At least one account must be set (internal transfers have both, external have one)
            if self.from_account_id is None and self.to_account_id is None:
                raise ValueError("Transfer must have at least one of from_account_id or to_account_id")
            # If both are set, they must differ
            if self.from_account_id is not None and self.to_account_id is not None:
                if self.from_account_id == self.to_account_id:
                    raise ValueError("Transfer from_account_id and to_account_id must differ")

        # 3. Confidence bounds
        if not (0.0 <= self.confidence <= 1.0):
            raise ValueError("confidence must be between 0.0 and 1.0")

        # 4. Review consistency
        if self.reviewed_at is not None and not self.is_reviewed:
            raise ValueError("reviewed_at is set but is_reviewed is False")

        # 5. Timestamps monotonicity
        if self.updated_at < self.created_at:
            raise ValueError("updated_at cannot be earlier than created_at")

        return self


# %% 5. Transaction ------------------------------------------------------------------------------------------
class Transaction(BaseModel):
    """
    A unified transaction record combining raw statement data and optional enrichment.

    Provides a stable interface for analysis by exposing common fields (date, amount,
    description, category, accounts) regardless of whether the record has been enriched.

    Attributes:
        transaction_raw: The source-of-truth statement line.
        enrichment: Optional categorisation and semantic interpretation.

    Computed Properties:
        id, date, amount, signed_amount, direction: From transaction_raw.
        description_raw, account_id, transfer_link_id, is_internal_transfer: From transaction_raw.
        description, transaction_type, category, from_account_id, to_account_id: From enrichment.
        counterparty_id, tags, notes: From enrichment.
        is_enriched, is_categorized, is_reviewed: Status flags.

    Raises:
        ValueError: If enrichment is inconsistent with transaction_raw.
    """

    transaction_raw: TransactionRaw
    enrichment: Enrichment | None = None

    @computed_field
    @property
    def id(self) -> UUID:
        """Return the raw transaction identifier."""
        return self.transaction_raw.id

    @computed_field
    @property
    def date(self) -> date:
        """Return the transaction date used for analysis."""
        return self.transaction_raw.date

    @computed_field
    @property
    def amount(self) -> Decimal:
        """Return the absolute (positive) transaction amount."""
        return self.transaction_raw.amount

    @computed_field
    @property
    def signed_amount(self) -> Decimal:
        """Return the amount with sign applied from the raw direction."""
        return self.transaction_raw.signed_amount

    @computed_field
    @property
    def direction(self) -> TransactionDirection:
        """Return the raw inflow or outflow direction."""
        return self.transaction_raw.direction

    @computed_field
    @property
    def description_raw(self) -> str:
        """Return the original statement description text."""
        return self.transaction_raw.description

    @computed_field
    @property
    def account_id(self) -> UUID:
        """Return the account that the raw statement line belongs to."""
        return self.transaction_raw.account_id

    @computed_field
    @property
    def transfer_link_id(self) -> UUID | None:
        """Return the transfer link identifier if part of an internal transfer."""
        return self.transaction_raw.transfer_link_id

    @computed_field
    @property
    def is_internal_transfer(self) -> bool:
        """Indicate whether this record is part of a linked internal transfer."""
        return self.transaction_raw.is_internal_transfer

    @computed_field
    @property
    def description(self) -> str:
        """
        Return the best available description for reporting.

        Returns enriched description if available, otherwise the raw description.
        """
        if self.enrichment and self.enrichment.description:
            return self.enrichment.description
        return self.transaction_raw.description

    @computed_field
    @property
    def transaction_type(self) -> TransactionType | None:
        """Return the enriched transaction type if available."""
        return self.enrichment.transaction_type if self.enrichment else None

    @computed_field
    @property
    def category(self) -> IncomeCategory | ExpenseCategory | TransferCategory | None:
        """Return the enriched category if available."""
        return self.enrichment.category if self.enrichment else None

    @computed_field
    @property
    def from_account_id(self) -> UUID | None:
        """Return the source account for an enriched transaction."""
        return self.enrichment.from_account_id if self.enrichment else None

    @computed_field
    @property
    def to_account_id(self) -> UUID | None:
        """Return the destination account for an enriched transaction."""
        return self.enrichment.to_account_id if self.enrichment else None

    @computed_field
    @property
    def counterparty_id(self) -> UUID | None:
        """Return the enriched counterparty entity identifier if available."""
        return self.enrichment.counterparty_id if self.enrichment else None

    @computed_field
    @property
    def tags(self) -> list[str]:
        """Return enrichment tags associated with this transaction."""
        return self.enrichment.tags if self.enrichment else []

    @computed_field
    @property
    def notes(self) -> str | None:
        """Return optional enrichment notes."""
        return self.enrichment.notes if self.enrichment else None

    @computed_field
    @property
    def is_enriched(self) -> bool:
        """Indicate whether this transaction has an enrichment record."""
        return self.enrichment is not None

    @computed_field
    @property
    def is_categorized(self) -> bool:
        """Indicate whether this transaction has a category assigned."""
        return self.enrichment is not None and self.enrichment.category is not None

    @computed_field
    @property
    def is_reviewed(self) -> bool:
        """Indicate whether enrichment has been reviewed."""
        return self.enrichment is not None and self.enrichment.is_reviewed

    @model_validator(mode="after")
    def validate_transaction(self):
        """
        Validate consistency between raw and enriched transaction records.

        Enforces:
            - enrichment.transaction_id matches transaction_raw.id
            - INCOME requires raw direction INFLOW and to_account_id equals raw account_id
            - EXPENSE requires raw direction OUTFLOW and from_account_id equals raw account_id
            - TRANSFER aligns raw direction with the correct from/to side

        Raises:
            ValueError: If enrichment doesn't match raw transaction identity or direction.
        """
        if self.enrichment is None:
            return self

        if self.enrichment.transaction_id != self.transaction_raw.id:
            raise ValueError(
                f"Enrichment.transaction_id ({self.enrichment.transaction_id}) "
                f"does not match TransactionRaw.id ({self.transaction_raw.id})"
            )

        raw_account = self.transaction_raw.account_id
        raw_dir = self.transaction_raw.direction
        ttype = self.enrichment.transaction_type

        if ttype == TransactionType.INCOME:
            if raw_dir != TransactionDirection.INFLOW:
                raise ValueError("Raw direction must be INFLOW for INCOME enrichment")
            if self.enrichment.to_account_id != raw_account:
                raise ValueError("INCOME to_account_id must equal TransactionRaw.account_id")

        elif ttype == TransactionType.EXPENSE:
            if raw_dir != TransactionDirection.OUTFLOW:
                raise ValueError("Raw direction must be OUTFLOW for EXPENSE enrichment")
            if self.enrichment.from_account_id != raw_account:
                raise ValueError("EXPENSE from_account_id must equal TransactionRaw.account_id")

        elif ttype == TransactionType.TRANSFER:
            if raw_dir == TransactionDirection.OUTFLOW:
                if self.enrichment.from_account_id != raw_account:
                    raise ValueError(
                        "TRANSFER from_account_id must equal TransactionRaw.account_id for OUTFLOW"
                    )
            else:
                if self.enrichment.to_account_id != raw_account:
                    raise ValueError(
                        "TRANSFER to_account_id must equal TransactionRaw.account_id for INFLOW"
                    )

        return self