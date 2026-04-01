# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                                 Utilities - Constants                                                #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Shared constants used across the personal finance system.

This module contains:
- UUID namespace for deterministic ID generation
- Category lists for transaction enrichment
- Catch-all rule names for unmatched detection
"""

from uuid import UUID

from finance.models.transaction import ExpenseCategory, IncomeCategory, TransferCategory


# UUID namespace for deterministic ID generation via uuid5.
# This ensures the same input string always produces the same UUID.
NAMESPACE = UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


# Category lists derived from enums (single source of truth).
EXPENSE_CATEGORIES = [e.value for e in ExpenseCategory]
INCOME_CATEGORIES = [e.value for e in IncomeCategory]
TRANSFER_CATEGORIES = [e.value for e in TransferCategory]

# Budget category lists - same as above (derived from enums).
BUDGET_INCOME_CATEGORIES = INCOME_CATEGORIES
BUDGET_EXPENSE_CATEGORIES = EXPENSE_CATEGORIES

# Budget savings categories - intentional subset of TransferCategory for zero-based budgeting.
BUDGET_SAVINGS_CATEGORIES = ["savings_emergency", "savings_home", "investment"]


# Rule names that indicate an unmatched transaction.
# Used by statistics and manual enrichment to identify transactions needing review.
CATCHALL_RULES = frozenset({"Unknown Expense", "Unknown Income", None})


# Tolerance for financial comparisons (e.g., balance sheet balancing)
from decimal import Decimal
TOLERANCE = Decimal("0.01")

# Zero constant for financial calculations - avoids creating Decimal("0") repeatedly
ZERO = Decimal("0")

# UUID namespace for manual transaction fingerprinting
NAMESPACE_MANUAL = UUID("11111111-2222-3333-4444-555555555555")


# Asset group mappings for balance sheet display
ASSET_GROUP_MAP = {
    "bank_transaction": "Liquid Cash Assets",
    "bank_savings": "Liquid Cash Assets",
    "investment": "Investments",
    "investment_brokerage": "Investments",
    "crypto_wallet": "Investments",
    "superannuation": "Superannuation",
    "real_estate": "Real Estate",
}

ASSET_GROUP_ORDER = [
    "Liquid Cash Assets",
    "Investments",
    "Superannuation",
    "Real Estate",
    "Other Assets",
]


# Category aliases for normalizing rule categories to canonical enum values.
# Maps common aliases and variations to standard category names.
CATEGORY_ALIASES = {
    # Income aliases
    "salary": "salary",
    "wages": "salary",
    "interest": "investment_return",
    "dividends": "investment_return",
    "dividend": "investment_return",
    "tax_refund": "tax_refund",
    "cashback": "cashback",
    "gift": "gift_received",
    "other_income": "other",

    # Expense aliases
    "groceries": "groceries",
    "food": "groceries",
    "supermarket": "groceries",
    "dining": "dining",
    "restaurant": "dining",
    "restaurants": "dining",
    "cafe": "dining",
    "takeaway": "dining",
    "transport": "transport",
    "fuel": "transport",
    "uber": "transport",
    "utilities": "utilities",
    "bills": "utilities",
    "health": "health",
    "medical": "health",
    "pharmacy": "health",
    "fitness": "health",
    "pet": "pet",
    "pets": "pet",
    "leisure": "leisure",
    "entertainment": "leisure",
    "subscriptions": "leisure",
    "holidays": "holidays",
    "travel": "holidays",
    "shopping": "shopping",
    "retail": "shopping",
    "clothing": "shopping",
    "bless": "bless",
    "charity": "bless",
    "tithe": "bless",
    "personal_care": "shopping",
    "grooming": "shopping",
    "other_expense": "other",

    # Transfer aliases
    "internal_transfer": "internal_transfer",
    "external_transfer": "other",
    "savings": "savings_emergency",
    "savings_emergency": "savings_emergency",
    "savings_home": "savings_home",
    "investment": "investment",
    "extravagance": "extravagance",
    "everyday": "everyday",
}