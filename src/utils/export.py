# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                                  Utilities - Export                                                  #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Data export utilities for transactions.

This module provides functions to export transaction data to various formats
including CSV, with support for name resolution from configuration.
"""

import csv
from pathlib import Path
from typing import Any


def export_enriched_to_csv(
    data: list[dict],
    filepath: Path,
    config: Any = None,
) -> int:
    """
    Export enriched transactions to a CSV file.

    Flattens the nested enrichment structure into columns and resolves entity/account
    IDs to human-readable names when config is provided.

    Parameters
    ----------
    data
        List of transaction dictionaries with optional 'enrichment' nested dict.
    filepath
        Output path for the CSV file.
    config
        Optional FinanceConfig object for resolving IDs to names.

    Returns
    -------
    int
        Number of rows written to the CSV file.

    Notes
    -----
    The CSV columns include both raw transaction fields and enrichment fields.
    Tags are joined with pipe characters (|) for CSV compatibility.
    Rows are sorted by date and source_row.
    """
    # Build lookup dictionaries for names
    account_names: dict[str, str] = {}
    entity_names: dict[str, str] = {}

    if config:
        for acc in config.accounts.values():
            account_names[str(acc.id)] = acc.name
        for ent in config.entities.values():
            entity_names[str(ent.id)] = ent.name

    # Define column order - raw fields then enrichment fields
    columns = [
        # Raw transaction fields
        "date", "effective_date", "amount", "direction", "description",
        "account_id", "account_name", "statement_balance",
        # Enrichment fields
        "transaction_type", "category", "counterparty_id", "counterparty_name",
        "from_account_id", "from_account_name", "to_account_id", "to_account_name",
        "tags", "notes", "applied_rule", "confidence", "is_reviewed",
        # Metadata
        "transfer_link_id", "fingerprint", "source", "source_file", "source_row", "id"
    ]

    rows = []
    for txn in data:
        enr = txn.get("enrichment") or {}

        # Resolve IDs to names
        to_account_id = enr.get("to_account_id")
        from_account_id = enr.get("from_account_id")
        counterparty_id = enr.get("counterparty_id")
        account_id = txn.get("account_id")

        account_name = txn.get("account_name") or account_names.get(str(account_id))
        from_account_name = account_names.get(str(from_account_id)) if from_account_id else None
        to_account_name = account_names.get(str(to_account_id)) if to_account_id else None

        # Counterparty can be an entity or an account
        counterparty_name = None
        if counterparty_id:
            counterparty_name = (
                entity_names.get(str(counterparty_id)) or
                account_names.get(str(counterparty_id))
            )

        row = {
            # Raw fields
            "date": txn.get("date"),
            "effective_date": txn.get("effective_date"),
            "amount": txn.get("amount"),
            "direction": txn.get("direction"),
            "description": txn.get("description"),
            "account_id": account_id,
            "account_name": account_name,
            "statement_balance": txn.get("statement_balance"),
            "transfer_link_id": txn.get("transfer_link_id"),
            "fingerprint": txn.get("fingerprint"),
            "source": txn.get("source"),
            "source_file": txn.get("source_file"),
            "source_row": txn.get("source_row"),
            "id": txn.get("id"),
            # Enrichment fields
            "transaction_type": enr.get("transaction_type"),
            "category": enr.get("category"),
            "counterparty_id": counterparty_id,
            "counterparty_name": counterparty_name,
            "from_account_id": from_account_id,
            "from_account_name": from_account_name,
            "to_account_id": to_account_id,
            "to_account_name": to_account_name,
            "tags": "|".join(enr.get("tags", [])),
            "notes": enr.get("notes"),
            "applied_rule": enr.get("applied_rule"),
            "confidence": enr.get("confidence"),
            "is_reviewed": enr.get("is_reviewed"),
        }

        rows.append(row)

    # Sort by date, then by source row for stable ordering
    rows.sort(key=lambda r: (r["date"], r.get("source_row") or 0))

    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    return len(rows)


def export_raw_to_csv(transactions: list[dict], filepath: Path) -> int:
    """
    Export raw transactions to a CSV file.

    Parameters
    ----------
    transactions
        List of raw transaction dictionaries.
    filepath
        Output path for the CSV file.

    Returns
    -------
    int
        Number of rows written to the CSV file.

    Notes
    -----
    The transfer_counterpart fields are renamed to to_account for clarity.
    Rows are sorted by date and source_row.
    """
    columns = [
        "date", "effective_date", "amount", "direction", "description",
        "account_id", "account_name", "statement_balance",
        "transfer_link_id", "to_account_id", "to_account_name",
        "fingerprint", "source", "source_file", "source_row", "id"
    ]

    # Build rows, renaming transfer_counterpart fields for clarity
    rows = []
    for t in transactions:
        row = dict(t)
        row["to_account_id"] = row.pop("transfer_counterpart_account_id", None)
        row["to_account_name"] = row.pop("transfer_counterpart_account_name", None)
        rows.append(row)

    # Sort by date, then by source row
    rows.sort(key=lambda t: (t["date"], t.get("source_row", 0)))

    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    return len(rows)