# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                                   Utilities - Money                                                  #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Monetary utilities for financial calculations.

This module provides utility functions for working with Decimal amounts
in financial contexts, including rounding and formatting.
"""

from decimal import Decimal, ROUND_HALF_UP

from utils.constants import TOLERANCE


def quantize_currency(amount: Decimal) -> Decimal:
    """
    Round a Decimal amount to two decimal places using banker's rounding.

    Uses ROUND_HALF_UP to match standard financial rounding conventions.

    Parameters
    ----------
    amount : Decimal
        The amount to round.

    Returns
    -------
    Decimal
        The amount rounded to two decimal places.

    Examples
    --------
    >>> quantize_currency(Decimal("123.456"))
    Decimal('123.46')
    >>> quantize_currency(Decimal("123.454"))
    Decimal('123.45')
    >>> quantize_currency(Decimal("123.455"))
    Decimal('123.46')
    """
    return amount.quantize(TOLERANCE, rounding=ROUND_HALF_UP)
