# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                             Finance - Services - Ledger                                              #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Ledger services for balance calculation and transaction history.

This module provides functions for computing account balances from transaction history,
retrieving filtered transaction lists, and generating running balance series. All calculations
are statement-driven, meaning each transaction belongs to exactly one account.

Key Functions
-------------
calculate_balance
    Calculate an account balance from transaction history.
calculate_all_balances
    Calculate balances for multiple accounts.
get_account_transactions
    Retrieve transactions for a specific account with optional date filtering.
calculate_running_balance
    Compute the running balance after each transaction.

Balance Model
-------------
Balances are computed as:
    opening_balance + sum(inflows) - sum(outflows)

Internal transfers appear in two accounts (one inflow, one outflow) without double-counting
within a single account's balance.

Example
-------
    from finance.services.ledger import calculate_balance, get_account_transactions

    # Current balance
    balance = calculate_balance(checking_account, all_transactions)

    # Point-in-time balance
    month_end = calculate_balance(checking_account, all_transactions, as_of=date(2025, 1, 31))

    # Transaction history
    jan_txns = get_account_transactions(
        checking_account, all_transactions,
        start_date=date(2025, 1, 1),
        end_date=date(2025, 1, 31),
    )
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from finance.models.account import Account
from finance.models.transaction import Transaction, TransactionDirection


# %% 2. Balance Calculation ----------------------------------------------------------------------------------
def calculate_balance(
        account: Account,
        transactions: list[Transaction],
        as_of: date | None = None,
) -> Decimal:
    """
    Calculate an account balance from transaction history.

    The balance is computed as: opening_balance + sum(inflows) - sum(outflows).
    Only transactions whose account_id matches the provided account are included.

    Args:
        account: Account whose balance is being calculated.
        transactions: All transactions available in the system.
        as_of: Optional cut-off date for point-in-time balances (inclusive).

    Returns:
        The calculated balance for the account.

    Notes:
        Time complexity is O(n) in the number of transactions provided.
    """
    balance = account.opening_balance

    for txn in transactions:
        # Only process transactions that appeared on this account's statement
        if txn.account_id != account.id:
            continue

        # Skip transactions after our target date
        if as_of is not None and txn.date > as_of:
            continue

        # Use direction to determine balance impact
        if txn.direction == TransactionDirection.INFLOW:
            balance += txn.amount
        else:
            balance -= txn.amount

    return balance


def calculate_all_balances(
        accounts: list[Account],
        transactions: list[Transaction],
        as_of: date | None = None,
) -> dict[UUID, Decimal]:
    """
    Calculate balances for multiple accounts.

    Convenience wrapper around calculate_balance returning a mapping from
    account UUID to calculated balance.

    Args:
        accounts: Accounts to calculate balances for.
        transactions: All transactions available in the system.
        as_of: Optional cut-off date for point-in-time balances (inclusive).

    Returns:
        Dictionary mapping each account id (UUID) to its calculated balance.

    Notes:
        Complexity is O(a * n) where a is the number of accounts and n is the
        number of transactions. For large datasets, consider pre-grouping
        transactions by account_id.
    """
    return {
        account.id: calculate_balance(account, transactions, as_of)
        for account in accounts
    }


# %% 3. Transaction Retrieval --------------------------------------------------------------------------------
def get_account_transactions(
        account: Account,
        transactions: list[Transaction],
        start_date: date | None = None,
        end_date: date | None = None,
) -> list[Transaction]:
    """
    Return transactions that belong to a specific account, optionally filtered by date.

    A transaction belongs to an account when its account_id equals the account id.
    Date filters are inclusive.

    Args:
        account: Account to retrieve transactions for.
        transactions: All transactions available in the system.
        start_date: Optional start date (inclusive).
        end_date: Optional end date (inclusive).

    Returns:
        List of transactions for the account, sorted by date ascending.

    Notes:
        Sorting is by date only. For stable ordering within the same date,
        add a secondary key.
    """
    result = []

    for txn in transactions:
        # Check if the transaction appeared on this account's statement
        if txn.account_id != account.id:
            continue

        # Apply date filters
        if start_date is not None and txn.date < start_date:
            continue
        if end_date is not None and txn.date > end_date:
            continue

        result.append(txn)

    # Sort by date
    result.sort(key=lambda t: t.date)

    return result


# %% 4. Running Balance --------------------------------------------------------------------------------------
def calculate_running_balance(
        account: Account,
        transactions: list[Transaction],
        start_date: date | None = None,
        end_date: date | None = None,
) -> list[tuple[Transaction, Decimal]]:
    """
    Compute the running balance after each transaction for an account.

    The running balance starts from:
        - opening_balance if start_date is not provided, or
        - the calculated balance as of the day before start_date otherwise.

    Transactions are then applied in date order, producing a ledger-like sequence
    of balances after each transaction.

    Args:
        account: Account whose running balance is being computed.
        transactions: All transactions available in the system.
        start_date: Optional start date (inclusive) for the window.
        end_date: Optional end date (inclusive) for the window.

    Returns:
        List of (transaction, balance_after) tuples, ordered by transaction date.

    Notes:
        If there are multiple transactions on the same date, ordering depends on
        get_account_transactions sorting behavior.
    """
    # Get starting balance (as of day before start_date, or opening balance)
    if start_date is not None:
        balance = calculate_balance(account, transactions, start_date - timedelta(days=1))
    else:
        balance = account.opening_balance

    # Get relevant transactions
    account_txns = get_account_transactions(account, transactions, start_date, end_date)

    result = []
    for txn in account_txns:
        if txn.direction == TransactionDirection.INFLOW:
            balance += txn.amount
        else:
            balance -= txn.amount

        result.append((txn, balance))

    return result