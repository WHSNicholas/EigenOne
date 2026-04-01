# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                              Finance - Models - Account                                              #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Account models for the personal finance system.

This module defines the data structures for financial accounts including bank accounts, savings accounts, credit cards,
loans, and equity accounts. Accounts are containers that hold balances over time and are classified by type and subtype
for financial statement construction and validation.

Key Components
--------------
Account
    Primary model representing a financial account with type, subtype, bank details, and ownership.
AccountType
    High-level classification (asset, liability, equity).
AccountSubType
    Specific classification within an account type (bank_transaction, credit_card, etc.).
BankDetails
    Bank routing details (BSB and account number) for linking to statements.
SubAccount
    Internal sub-buckets within an account for goal tracking.
AccountRegistry
    Lookup structure mapping bank account numbers to internal Account UUIDs.
AccountInfo
    Lightweight view of account details for registry lookups.

Example
-------
    from finance.models.account import Account, AccountType, AccountSubType, BankDetails

    everyday = Account(
        key="anz_everyday",
        name="ANZ Plus - Everyday",
        account_type=AccountType.ASSET,
        sub_type=AccountSubType.BANK_TRANSACTION,
        bank_details=BankDetails(bsb="062000", account_number="123456789"),
        owner_ids=[owner_uuid],
    )
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, computed_field, model_validator


# %% 2. Enums ------------------------------------------------------------------------------------------------
class AccountType(str, Enum):
    """
    High-level accounting classification for an account.

    AccountType is the primary bucket used to build financial statements and to validate
    that an account's subtype is appropriate.

    Attributes:
        ASSET: Resources you control with future economic benefit (bank accounts, investments).
        LIABILITY: Obligations you owe to others (credit cards, loans).
        EQUITY: Net worth components representing ownership interest (retained earnings).
    """

    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"


class AccountSubType(str, Enum):
    """
    Specific classification within an AccountType.

    AccountSubType provides additional semantic meaning for reporting, validation, and automation.
    Subtypes are constrained by the account's AccountType (validated in the Account model).

    Asset Subtypes:
        CASH: Physical cash holdings.
        BANK_TRANSACTION: Day-to-day transaction/chequing account (primary spending account).
        BANK_SAVINGS: Savings account (often used for goals or buckets).
        INVESTMENT: Investment bucket (brokerage portfolio, crypto wallet).
        RECEIVABLE: Money owed to you (reimbursements due).
        OTHER_ASSET: Fallback asset subtype.

    Liability Subtypes:
        CREDIT_CARD: Credit card balance (typically revolving credit).
        STUDENT_LOAN: Student debt (HECS/HELP).
        PERSONAL_LOAN: Personal loan or similar term debt.
        OTHER_LIABILITY: Fallback liability subtype.

    Equity Subtypes:
        CAPITAL: Owner contributions / initial capital.
        RETAINED_EARNINGS: Cumulative net earnings retained over time.
    """

    # Assets
    CASH = "cash"
    BANK_TRANSACTION = "bank_transaction"
    BANK_SAVINGS = "bank_savings"
    INVESTMENT = "investment"
    REAL_ESTATE = "real_estate"
    RECEIVABLE = "receivable"
    OTHER_ASSET = "other_asset"

    # Liabilities
    CREDIT_CARD = "credit_card"
    STUDENT_LOAN = "student_loan"
    PERSONAL_LOAN = "personal_loan"
    OTHER_LIABILITY = "other_liability"

    # Equity
    CAPITAL = "capital"
    RETAINED_EARNINGS = "retained_earnings"


# %% 3. Bank Details -----------------------------------------------------------------------------------------
class BankDetails(BaseModel):
    """
    Bank routing details for an account.

    Stores the BSB and account number as strings and provides a derived identifier
    used for lookups and statement matching.

    Attributes:
        bsb: Bank State Branch code (6 characters).
        account_number: Bank account number as shown on statements.
        full_number: Combined identifier in BSB-account_number format (computed).

    Example:
        >>> details = BankDetails(bsb="062000", account_number="12345678")
        >>> details.full_number
        '062000-12345678'
    """

    bsb: str = Field(min_length=6, max_length=6)
    account_number: str = Field(min_length=1)

    @computed_field
    @property
    def full_number(self) -> str:
        """Return combined identifier in BSB-account_number format."""
        return f"{self.bsb}-{self.account_number}"


# %% 4. SubAccount -------------------------------------------------------------------------------------------
class SubAccount(BaseModel):
    """
    A sub-bucket within a parent account.

    Sub-accounts segment balances within a single underlying account for tracking purposes
    (e.g., emergency fund, holidays, extravagance). They are not separate bank accounts;
    they are an internal structure used by the system.

    Attributes:
        id: Internal unique identifier (UUID). Generated automatically unless supplied.
        name: Display name for the subaccount.
        opening_balance: Starting balance for ledger initialisation.
        target: Optional goal amount for planning and reporting.
        is_active: Whether the subaccount is currently active.

    Example:
        >>> emergency = SubAccount(name="Emergency Fund", target=Decimal("10000"))
    """

    id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=100)
    opening_balance: Decimal = Decimal("0")
    target: Decimal | None = None
    is_active: bool = True


# %% 5. Account ----------------------------------------------------------------------------------------------
class Account(BaseModel):
    """
    A financial account tracked by the system.

    Accounts represent containers that hold balances over time, such as bank accounts,
    savings accounts, investment buckets, credit cards, loans, and equity accounts.

    Attributes:
        id: Internal unique identifier (UUID). Generated automatically unless supplied.
        key: Stable, human-readable identifier for configuration linking.
        name: Display name for the account.
        bank_details: Bank routing details (BSB and account number).
        account_type: High-level classification (asset, liability, equity).
        sub_type: Specific classification within the account type.
        opening_balance: Starting balance at the opening date.
        opening_date: Date from which the opening balance applies.
        subaccounts: Internal sub-buckets for balance segmentation.
        owner_ids: Entity IDs that own this account (at least one required).
        institution_id: Entity ID for the associated institution (bank, government).
        is_active: Whether the account is currently active.
        notes: Optional free-text notes.

    Raises:
        ValueError: If owner_ids is empty or sub_type is incompatible with account_type.

    Example:
        >>> everyday = Account(
        ...     key="anz_everyday",
        ...     name="ANZ Plus - Everyday",
        ...     account_type=AccountType.ASSET,
        ...     sub_type=AccountSubType.BANK_TRANSACTION,
        ...     owner_ids=[owner_uuid],
        ... )
    """

    # Identity
    id: UUID = Field(default_factory=uuid4)
    key: str = Field(min_length=1, max_length=100)

    # Core fields
    name: str = Field(min_length=1, max_length=100)
    bank_details: BankDetails | None = None
    account_type: AccountType
    sub_type: AccountSubType
    opening_balance: Decimal = Field(default=Decimal("0"))
    opening_date: date = Field(default_factory=date.today)
    subaccounts: list[SubAccount] = Field(default_factory=list)

    # Entities
    owner_ids: list[UUID] = Field(default_factory=list)
    institution_id: UUID | None = None

    # Miscellaneous
    is_active: bool = True
    notes: str | None = None

    @model_validator(mode="after")
    def validate_account_type_and_subtype(self):
        """
        Validate ownership and subtype compatibility.

        Enforces:
            1. The account must have at least one owner entity ID.
            2. The sub_type must be valid for the selected account_type.

        Raises:
            ValueError: If owner_ids is empty or sub_type is incompatible.
        """
        allowed_subtypes = {
            AccountType.ASSET: {
                AccountSubType.CASH,
                AccountSubType.BANK_TRANSACTION,
                AccountSubType.BANK_SAVINGS,
                AccountSubType.INVESTMENT,
                AccountSubType.REAL_ESTATE,
                AccountSubType.RECEIVABLE,
                AccountSubType.OTHER_ASSET,
            },
            AccountType.LIABILITY: {
                AccountSubType.CREDIT_CARD,
                AccountSubType.STUDENT_LOAN,
                AccountSubType.PERSONAL_LOAN,
                AccountSubType.OTHER_LIABILITY,
            },
            AccountType.EQUITY: {
                AccountSubType.CAPITAL,
                AccountSubType.RETAINED_EARNINGS,
            },
        }

        if len(self.owner_ids) == 0:
            raise ValueError("Account must have at least one owner entity id in `owner_ids`")

        if self.sub_type not in allowed_subtypes[self.account_type]:
            raise ValueError(
                f"sub_type {self.sub_type.value!r} is not valid for account_type {self.account_type.value!r}"
            )

        return self


# %% 6. Account Registry -------------------------------------------------------------------------------------
@dataclass
class AccountInfo:
    """
    Mapping between bank account numbers and internal Account UUIDs.

    A lightweight data structure used by AccountRegistry for lookups.

    Attributes:
        bsb: Bank-State-Branch number (6 digits).
        account_number: Account number (typically 9 digits).
        account_id: Internal UUID for the account.
        name: Human-readable account name.
        full_number: Combined BSB-AccountNumber format (property).
    """

    bsb: str
    account_number: str
    account_id: UUID
    name: str

    @property
    def full_number(self) -> str:
        """Return the full account number in BSB-AccountNumber format."""
        return f"{self.bsb}-{self.account_number}"


class AccountRegistry:
    """
    Registry mapping bank account numbers to internal Account UUIDs.

    Used by importers to identify which internal account a statement belongs to,
    and by TransferMatcher to identify internal transfer counterparties.

    Example:
        >>> registry = AccountRegistry()
        >>> registry.register('062000', '123456789', everyday_id, 'ANZ Everyday')
        >>> info = registry.lookup('062000-123456789')
        >>> info.name
        'ANZ Everyday'
    """

    def __init__(self):
        """Initialise an empty account registry."""
        self._by_full_number: dict[str, AccountInfo] = {}
        self._by_uuid: dict[UUID, AccountInfo] = {}

    def register(self, bsb: str, account_number: str, account_id: UUID, name: str) -> None:
        """
        Register an account in the registry.

        Args:
            bsb: Bank-State-Branch number (spaces/dashes are stripped).
            account_number: Account number (spaces/dashes are stripped).
            account_id: Internal UUID for the account.
            name: Human-readable account name.
        """
        account_number = account_number.replace(" ", "").replace("-", "")
        bsb = bsb.replace(" ", "").replace("-", "")

        info = AccountInfo(bsb=bsb, account_number=account_number, account_id=account_id, name=name)
        self._by_full_number[info.full_number] = info
        self._by_uuid[account_id] = info

    def lookup(self, full_number: str) -> AccountInfo | None:
        """
        Look up an account by its full number (BSB-AccountNumber).

        Args:
            full_number: Account number in format "062000-123456789" (spaces are stripped).

        Returns:
            AccountInfo if found, None otherwise.
        """
        full_number = full_number.replace(" ", "")
        return self._by_full_number.get(full_number)

    def lookup_by_uuid(self, account_id: UUID) -> AccountInfo | None:
        """
        Look up an account by its internal UUID.

        Args:
            account_id: Internal UUID for the account.

        Returns:
            AccountInfo if found, None otherwise.
        """
        return self._by_uuid.get(account_id)

    def is_internal_account(self, full_number: str) -> bool:
        """
        Check if an account number belongs to a registered internal account.

        Args:
            full_number: Account number in format "062000-123456789".

        Returns:
            True if the account is registered, False otherwise.
        """
        return self.lookup(full_number) is not None

    def get_account_id(self, full_number: str) -> UUID | None:
        """
        Get the internal UUID for an account number.

        Args:
            full_number: Account number in format "062000-123456789".

        Returns:
            UUID if found, None otherwise.
        """
        info = self.lookup(full_number)
        return info.account_id if info else None