# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                               Utilities - Serialisation                                              #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Serialisation utilities for finance objects.

This module provides JSON encoding and conversion functions for serialising
transaction and enrichment objects to JSON-compatible dictionaries.
"""

import json
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID


class FinanceEncoder(json.JSONEncoder):
    """
    JSON encoder that handles Decimal, date, datetime, UUID, Enum, and Pydantic model types.

    Use this encoder when serialising finance objects to JSON to ensure
    proper handling of financial amounts, identifiers, and models.

    Examples
    --------
    >>> import json
    >>> data = {"amount": Decimal("123.45"), "date": date(2025, 1, 1)}
    >>> json.dumps(data, cls=FinanceEncoder)
    '{"amount": "123.45", "date": "2025-01-01"}'
    """

    def default(self, obj):
        """
        Convert non-standard types to JSON-serialisable values.

        Parameters
        ----------
        obj
            The object to convert.

        Returns
        -------
        str | dict
            String representation or dict for complex objects.

        Raises
        ------
        TypeError
            If the object type is not supported.
        """
        if isinstance(obj, Decimal):
            return str(obj)
        if isinstance(obj, (date, datetime)):
            return obj.isoformat()
        if isinstance(obj, UUID):
            return str(obj)
        if hasattr(obj, "model_dump"):  # Pydantic model
            return obj.model_dump()
        if hasattr(obj, "value"):  # Enum
            return obj.value
        return super().default(obj)


# Backwards compatibility alias
DecimalEncoder = FinanceEncoder


def transaction_to_dict(txn) -> dict:
    """
    Convert a TransactionRaw object to a serialisable dictionary.

    Parameters
    ----------
    txn
        A TransactionRaw instance.

    Returns
    -------
    dict
        Dictionary suitable for JSON serialisation.

    Notes
    -----
    All UUIDs are converted to strings, dates to ISO format strings,
    and Decimals to string representations.
    """
    return {
        "id": str(txn.id),
        "date": txn.date.isoformat(),
        "amount": str(txn.amount),
        "direction": txn.direction.value,
        "description": txn.description,
        "account_id": str(txn.account_id),
        "account_name": txn.account_name,
        "fingerprint": txn.fingerprint,
        "statement_balance": str(txn.statement_balance) if txn.statement_balance else None,
        "effective_date": txn.effective_date.isoformat() if txn.effective_date else None,
        "source": txn.source.value if txn.source else None,
        "source_file": txn.source_file,
        "source_row": txn.source_row,
        "transfer_link_id": str(txn.transfer_link_id) if txn.transfer_link_id else None,
        "transfer_counterpart_account_id": (
            str(txn.transfer_counterpart_account_id)
            if txn.transfer_counterpart_account_id else None
        ),
        "transfer_counterpart_account_name": txn.transfer_counterpart_account_name,
    }


def dict_to_transaction_raw(d: dict):
    """
    Convert a dictionary back to a TransactionRaw object.

    Parameters
    ----------
    d
        Dictionary from JSON, typically from `transaction_to_dict`.

    Returns
    -------
    TransactionRaw
        Reconstructed TransactionRaw instance.

    Notes
    -----
    Imports TransactionRaw locally to avoid circular imports.
    """
    from finance.models.transaction import TransactionRaw, TransactionDirection, TransactionSource

    return TransactionRaw(
        id=UUID(d["id"]) if d.get("id") else None,
        date=date.fromisoformat(d["date"]),
        amount=Decimal(d["amount"]),
        direction=TransactionDirection(d["direction"]),
        description=d["description"],
        account_id=UUID(d["account_id"]),
        account_name=d.get("account_name"),
        fingerprint=d.get("fingerprint", ""),
        statement_balance=Decimal(d["statement_balance"]) if d.get("statement_balance") else None,
        effective_date=date.fromisoformat(d["effective_date"]) if d.get("effective_date") else None,
        source=TransactionSource(d["source"]) if d.get("source") else None,
        source_file=d.get("source_file"),
        source_row=d.get("source_row"),
        transfer_link_id=UUID(d["transfer_link_id"]) if d.get("transfer_link_id") else None,
        transfer_counterpart_account_id=(
            UUID(d["transfer_counterpart_account_id"])
            if d.get("transfer_counterpart_account_id") else None
        ),
        transfer_counterpart_account_name=d.get("transfer_counterpart_account_name"),
    )


def enrichment_to_dict(enrichment) -> dict:
    """
    Convert an Enrichment object to a serialisable dictionary.

    Parameters
    ----------
    enrichment
        An Enrichment instance.

    Returns
    -------
    dict
        Dictionary suitable for JSON serialisation.
    """
    return {
        "transaction_id": str(enrichment.transaction_id),
        "transaction_type": enrichment.transaction_type.value if enrichment.transaction_type else None,
        "category": enrichment.category.value if enrichment.category else None,
        "counterparty_id": str(enrichment.counterparty_id) if enrichment.counterparty_id else None,
        "from_account_id": str(enrichment.from_account_id) if enrichment.from_account_id else None,
        "to_account_id": str(enrichment.to_account_id) if enrichment.to_account_id else None,
        "tags": enrichment.tags,
        "notes": enrichment.notes,
        "source": enrichment.source.value if enrichment.source else None,
        "applied_rule": enrichment.applied_rule,
        "confidence": enrichment.confidence,
        "is_reviewed": enrichment.is_reviewed,
        "reviewed_at": enrichment.reviewed_at.isoformat() if enrichment.reviewed_at else None,
        "created_at": enrichment.created_at.isoformat() if enrichment.created_at else None,
        "updated_at": enrichment.updated_at.isoformat() if enrichment.updated_at else None,
    }


def full_transaction_to_dict(txn) -> dict:
    """
    Convert a full Transaction (TransactionRaw + Enrichment) to a serialisable dictionary.

    Parameters
    ----------
    txn
        A Transaction instance containing transaction_raw and optional enrichment.

    Returns
    -------
    dict
        Dictionary with raw transaction fields and nested enrichment dict.
    """
    result = transaction_to_dict(txn.transaction_raw)

    if txn.enrichment:
        result["enrichment"] = enrichment_to_dict(txn.enrichment)
    else:
        result["enrichment"] = None

    return result