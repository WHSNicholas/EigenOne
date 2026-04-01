# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                                  Utilities Package                                                   #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Shared utilities for the personal finance system.

Modules
-------
constants
    Shared constants including UUID namespace and category lists.
export
    CSV export functions for transactions.
formatting
    Console output formatting utilities (legacy - see ui module).
serialisation
    JSON encoding and object serialization.
ui
    Terminal UI utilities for consistent CLI experience.
"""

from utils.constants import (
    NAMESPACE,
    EXPENSE_CATEGORIES,
    INCOME_CATEGORIES,
    TRANSFER_CATEGORIES,
    CATCHALL_RULES,
)
from utils.serialisation import (
    DecimalEncoder,
    transaction_to_dict,
    dict_to_transaction_raw,
    enrichment_to_dict,
    full_transaction_to_dict,
)
from utils.ui import (
    Console,
    fmt_money,
    fmt_count,
    fmt_label,
    fmt_pct,
    fmt_date,
    truncate,
    progress_bar,
)

__all__ = [
    # Constants
    "NAMESPACE",
    "EXPENSE_CATEGORIES",
    "INCOME_CATEGORIES",
    "TRANSFER_CATEGORIES",
    "CATCHALL_RULES",
    # Serialisation
    "DecimalEncoder",
    "transaction_to_dict",
    "dict_to_transaction_raw",
    "enrichment_to_dict",
    "full_transaction_to_dict",
    # UI
    "Console",
    "fmt_money",
    "fmt_count",
    "fmt_label",
    "fmt_pct",
    "fmt_date",
    "truncate",
    "progress_bar",
]