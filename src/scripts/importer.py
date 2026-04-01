#!/usr/bin/env python3
# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                              Scripts - Import Statements                                             #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Import bank statements from PDF files into raw transactions.

This script is the first stage of the data pipeline, converting PDF bank statements
into normalised TransactionRaw objects ready for enrichment.

Usage
-----
    pf import                           # Import all new statements
    pf import --reprocess               # Re-import all statements (ignore history)
    pf import --summary                 # Show summary of imported transactions
    pf import --balances                # Show current account balances
    pf import --export csv              # Export transactions to CSV

Statement Naming
----------------
Place PDF statements in the 'statements/' directory with format: YYYY-MM_account-key.pdf

Examples:
    2024-01_everyday.pdf        → ANZ Plus - Everyday
    2024-01_growth_saver.pdf    → ANZ Plus - Growth Saver
    2024-01_flex_saver.pdf      → ANZ Plus - Flex Saver

Data Pipeline
-------------
    1. PDF Statement  →  TransactionRaw  (this script)
    2. TransactionRaw →  Transaction     (pf enrich)
    3. Transaction    →  Journal Entry   (pf journal)
    4. Journal Entry  →  Statements      (pf report)
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

# Path setup
SCRIPT_PATH = Path(__file__).resolve()
PROJECT_ROOT = SCRIPT_PATH.parents[2]
SRC_DIR = PROJECT_ROOT / "src"
sys.path.insert(0, str(SRC_DIR))

from config.loader import build_account_registry, load_config
from finance.importers.pdf import TransferMatcher, import_anz_pdf
from utils.export import export_raw_to_csv
from utils.ui import Console, fmt_count, fmt_money, fmt_label, truncate_path
from utils.serialisation import DecimalEncoder, dict_to_transaction_raw, transaction_to_dict


# %% 2. Configuration ----------------------------------------------------------------------------------------
STATEMENTS_DIR = PROJECT_ROOT / "statements"
DATA_DIR = PROJECT_ROOT / "data"
CONFIG_DIR = SRC_DIR / "config"

TRANSACTIONS_RAW_FILE = DATA_DIR / "raw" / "transactions_raw.json"
TRANSACTIONS_RAW_CSV = DATA_DIR / "raw" / "transactions_raw.csv"
IMPORTS_FILE = DATA_DIR / "raw" / "imports.json"
EXPORT_DIR = DATA_DIR / "exports"

# Account key aliases (filename → config key)
ACCOUNT_ALIASES = {
    "everyday": "anz_everyday",
    "growth_saver": "anz_growth_saver",
    "growth-saver": "anz_growth_saver",
    "growthsaver": "anz_growth_saver",
    "savings": "anz_growth_saver",
    "flex_saver": "anz_flex_saver",
    "flex-saver": "anz_flex_saver",
    "flexsaver": "anz_flex_saver",
    "flex": "anz_flex_saver",
}

# Console instance
console = Console()


# %% 3. File Parsing -----------------------------------------------------------------------------------------
def parse_filename(filename: str) -> tuple[str | None, str | None]:
    """
    Parse statement filename to extract period and account.

    Expected format: YYYY-MM_account-key.pdf

    Args:
        filename: The PDF filename to parse.

    Returns:
        Tuple of (period, account_key) or (None, None) if parse fails.

    Example:
        >>> parse_filename("2024-01_everyday.pdf")
        ('2024-01', 'anz_everyday')
    """
    name = Path(filename).stem
    match = re.match(r"(\d{4}-\d{2})_(.+)", name)
    if match:
        period = match.group(1)
        account_raw = match.group(2).lower().replace("-", "_")
        account_key = ACCOUNT_ALIASES.get(account_raw, f"anz_{account_raw}")
        return period, account_key
    return None, None


# %% 4. Data Loading/Saving ----------------------------------------------------------------------------------
def load_transactions_raw() -> list[dict]:
    """
    Load existing raw transactions from JSON file.

    Returns:
        List of transaction dictionaries, or empty list if file doesn't exist.
    """
    if TRANSACTIONS_RAW_FILE.exists():
        with open(TRANSACTIONS_RAW_FILE) as f:
            return json.load(f)
    return []


def save_transactions_raw(transactions: list[dict]) -> None:
    """
    Save raw transactions to JSON and CSV files.

    Args:
        transactions: List of transaction dictionaries to save.
    """
    TRANSACTIONS_RAW_FILE.parent.mkdir(parents=True, exist_ok=True)

    with open(TRANSACTIONS_RAW_FILE, "w") as f:
        json.dump(transactions, f, indent=2, cls=DecimalEncoder)

    export_raw_to_csv(transactions, TRANSACTIONS_RAW_CSV)


def load_import_history() -> dict:
    """
    Load import history (which files have been processed).

    Returns:
        Dictionary with 'files' mapping and 'last_import' timestamp.
    """
    if IMPORTS_FILE.exists():
        with open(IMPORTS_FILE) as f:
            return json.load(f)
    return {"files": {}, "last_import": None}


def save_import_history(history: dict) -> None:
    """
    Save import history to JSON file.

    Args:
        history: Dictionary with 'files' mapping to save.
    """
    IMPORTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    history["last_import"] = datetime.now().isoformat()
    with open(IMPORTS_FILE, "w") as f:
        json.dump(history, f, indent=2)


# %% 5. Helper Functions -------------------------------------------------------------------------------------
def get_account_name(config, account_id: str) -> str:
    """
    Get account name from account ID.

    Args:
        config: FinanceConfig containing accounts.
        account_id: UUID string of the account.

    Returns:
        Account name or truncated ID if not found.
    """
    for acc in config.accounts.values():
        if str(acc.id) == account_id:
            return acc.name
    return account_id[:8] + "..."


def transactions_to_dataframe(transactions: list[dict]):
    """
    Convert transactions to a pandas DataFrame.

    Args:
        transactions: List of transaction dictionaries.

    Returns:
        DataFrame with transaction data including signed_amount.

    Raises:
        ImportError: If pandas is not installed.
    """
    try:
        import pandas as pd
    except ImportError:
        raise ImportError("pandas is required for DataFrame export. Install with: pip install pandas")

    df = pd.DataFrame(transactions)

    df["date"] = pd.to_datetime(df["date"])
    df["amount"] = df["amount"].apply(Decimal)
    df["statement_balance"] = df["statement_balance"].apply(lambda x: Decimal(x) if x else None)

    df["signed_amount"] = df.apply(
        lambda row: -row["amount"] if row["direction"] == "outflow" else row["amount"],
        axis=1
    )

    return df


# %% 6. Export Functions -------------------------------------------------------------------------------------
def export_to_csv(transactions: list[dict]) -> Path:
    """
    Export transactions to timestamped CSV file.

    Args:
        transactions: List of transaction dictionaries.

    Returns:
        Path to the exported CSV file.
    """
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filepath = EXPORT_DIR / f"transactions_raw_{timestamp}.csv"

    export_raw_to_csv(transactions, filepath)

    return filepath


def export_to_parquet(transactions: list[dict]) -> Path:
    """
    Export transactions to timestamped Parquet file.

    Args:
        transactions: List of transaction dictionaries.

    Returns:
        Path to the exported Parquet file.

    Raises:
        ImportError: If pandas or pyarrow is not installed.
    """
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    df = transactions_to_dataframe(transactions)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filepath = EXPORT_DIR / f"transactions_raw_{timestamp}.parquet"

    df.to_parquet(filepath, index=False)

    return filepath


# %% 7. Commands ---------------------------------------------------------------------------------------------
def cmd_import(reprocess: bool = False) -> None:
    """
    Import PDF statements and link transfers.

    Args:
        reprocess: If True, re-import all statements ignoring history.
    """
    console.header("Personal Finance", "Import Bank Statements")

    # Load configuration
    console.tree_start("Loading Configuration")
    config = load_config(str(CONFIG_DIR))
    account_registry = build_account_registry(config)

    console.tree_item(f"Accounts configured: {len(config.accounts)}")
    for key, acc in config.accounts.items():
        if acc.bank_details:
            console.tree_item(f"  {acc.name}: {acc.bank_details.full_number}")
    console.tree_end()

    # Find statement files
    if not STATEMENTS_DIR.exists():
        STATEMENTS_DIR.mkdir(parents=True)
        console.warning(f"Created statements directory: {STATEMENTS_DIR}")
        console.text("Place PDF statements here with format: YYYY-MM_account.pdf")
        return

    pdf_files = sorted(STATEMENTS_DIR.glob("*.pdf"))
    if not pdf_files:
        console.warning(f"No PDF files found in {STATEMENTS_DIR}")
        console.text("Expected format: YYYY-MM_account.pdf")
        return

    console.tree_start(f"Found {len(pdf_files)} PDF files")

    # Load existing data
    history = load_import_history()
    existing_txns = load_transactions_raw()
    existing_fingerprints = {t["fingerprint"] for t in existing_txns}

    if reprocess:
        console.tree_item(f"{console.ICON_WARN if hasattr(console, 'ICON_WARN') else '⚠'} Reprocess mode: ignoring import history")
        existing_fingerprints = set()
        existing_txns = []
        history = {"files": {}, "last_import": None}
    console.tree_end()

    # Process each file
    console.tree_start("Processing Statements")
    console.blank()

    new_txns = []
    files_processed = []

    for pdf_path in pdf_files:
        filename = pdf_path.name

        # Skip if already processed
        if filename in history.get("files", {}) and not reprocess:
            console.tree_item(f"○ {filename}: skipped (already imported)")
            continue

        # Parse filename
        period, account_key = parse_filename(filename)
        if not period or not account_key:
            console.tree_item(f"✗ {filename}: skipped (invalid format)")
            continue

        # Get account
        account = config.get_account(account_key)
        if not account:
            console.tree_item(f"✗ {filename}: skipped (unknown account '{account_key}')")
            continue

        console.tree_branch(filename)
        console.tree_branch_item(f"Period:  {period}")
        console.tree_branch_item(f"Account: {account.name}")

        # Parse PDF
        year = int(period.split("-")[0])
        result = import_anz_pdf(
            pdf_path,
            account.id,
            account.name,
            year=year,
            existing_fingerprints=existing_fingerprints,
        )

        console.tree_branch_item(f"✓ Imported: {result.success_count} transactions")
        if result.duplicates_skipped:
            console.tree_branch_item(f"○ Duplicates: {result.duplicates_skipped} skipped")
        if result.errors:
            for error in result.errors[:3]:
                console.tree_branch_item(f"✗ Error: {error}")
        console.tree_branch_end()

        new_txns.extend(result.transactions)
        files_processed.append({
            "filename": filename,
            "period": period,
            "account": account_key,
            "imported": result.success_count,
            "duplicates": result.duplicates_skipped,
            "processed_at": datetime.now().isoformat(),
        })

    console.tree_end()

    if not new_txns and not files_processed:
        console.pending("No new transactions to import.")
        return

    # Link transfers
    console.tree_start("Linking Internal Transfers")

    all_txns = existing_txns + [transaction_to_dict(t) for t in new_txns]
    new_txn_dicts = [transaction_to_dict(t) for t in new_txns]

    # Re-parse into TransactionRaw for transfer matching
    all_txn_objects = [dict_to_transaction_raw(t) for t in all_txns]

    matcher = TransferMatcher(account_registry)
    pairs_linked = matcher.link_transfers(all_txn_objects)

    console.tree_item(f"✓ Transfer pairs linked: {pairs_linked}")
    console.tree_end()

    # Convert back to dicts
    all_txns = [transaction_to_dict(t) for t in all_txn_objects]

    # Save
    console.tree_start("Saving Raw Transactions")
    save_transactions_raw(all_txns)
    console.tree_item(f"JSON: {truncate_path(TRANSACTIONS_RAW_FILE, 55)}")
    console.tree_item(f"CSV:  {truncate_path(TRANSACTIONS_RAW_CSV, 55)}")
    console.tree_end()

    # Update history
    for file_info in files_processed:
        history.setdefault("files", {})[file_info["filename"]] = file_info
    save_import_history(history)

    # Summary
    console.summary_box("Import Summary", [
        ("Files processed:", fmt_count(len(files_processed))),
        ("New transactions:", fmt_count(len(new_txn_dicts))),
        ("Total transactions:", fmt_count(len(all_txns))),
        ("Transfer pairs linked:", fmt_count(pairs_linked)),
    ])

    console.hint("Transactions imported successfully!")
    console.next_step("pf enrich", "Categorize transactions")

    # Show balances
    cmd_balances(quiet=True)


def cmd_summary() -> None:
    """Show summary of imported raw transactions."""
    console.header("Personal Finance", "Raw Transaction Summary")

    txns = load_transactions_raw()
    if not txns:
        console.warning("No raw transactions imported yet.")
        console.text("Run: pf import")
        return

    config = load_config(str(CONFIG_DIR))

    console.text(f"Total raw transactions: {fmt_count(len(txns))}")

    # By account
    by_account = defaultdict(list)
    for t in txns:
        by_account[t["account_id"]].append(t)

    console.tree_start("By Account")
    console.blank()

    for account_id, account_txns in by_account.items():
        account_name = get_account_name(config, account_id)
        inflows = sum(Decimal(t["amount"]) for t in account_txns if t["direction"] == "inflow")
        outflows = sum(Decimal(t["amount"]) for t in account_txns if t["direction"] == "outflow")
        net = inflows - outflows

        console.tree_branch(account_name)
        console.tree_branch_item(f"Transactions: {fmt_count(len(account_txns))}")
        console.tree_branch_item(f"Inflows:      {fmt_money(inflows)}")
        console.tree_branch_item(f"Outflows:     {fmt_money(outflows)}")
        console.tree_branch_item(f"Net:          {fmt_money(net)}")
        console.tree_branch_end()

    console.tree_end()

    # Date range
    dates = sorted([t["date"] for t in txns])
    console.text(f"Date range: {dates[0]} to {dates[-1]}")

    # Transfers
    transfers = [t for t in txns if t.get("transfer_link_id")]
    console.text(f"Linked transfers: {fmt_count(len(transfers))} ({len(transfers) // 2} pairs)")

    console.hint("Next steps:")
    console.next_step("pf enrich", "Categorize transactions")
    console.next_step("pf import --export csv", "Export to CSV")


def cmd_balances(quiet: bool = False) -> None:
    """
    Show current account balances from raw transactions.

    Args:
        quiet: If True, only show the balance table without header.
    """
    if not quiet:
        console.header("Personal Finance", "Account Balances")

    txns = load_transactions_raw()
    if not txns:
        console.warning("No raw transactions imported yet.")
        return

    config = load_config(str(CONFIG_DIR))

    # Group by account
    by_account = defaultdict(list)
    for t in txns:
        by_account[t["account_id"]].append(t)

    console.tree_start("Current Balances")
    console.blank()

    total = Decimal("0")

    for account_key, account in config.accounts.items():
        account_txns = by_account.get(str(account.id), [])
        if not account_txns:
            continue

        balance = account.opening_balance if hasattr(account, 'opening_balance') else Decimal("0")
        for t in account_txns:
            amt = Decimal(t["amount"])
            if t["direction"] == "inflow":
                balance += amt
            else:
                balance -= amt

        console.tree_item(f"{fmt_label(account.name, 30)}{fmt_money(balance):>15}")
        total += balance

    console.tree_item("─" * 45)
    console.tree_item(f"{fmt_label('Total', 30)}{fmt_money(total):>15}")
    console.tree_end()


def cmd_export(format: str) -> None:
    """
    Export raw transactions to specified format.

    Args:
        format: Export format: csv, parquet, or dataframe.
    """
    console.header("Personal Finance", "Export Raw Transactions")

    txns = load_transactions_raw()
    if not txns:
        console.warning("No raw transactions to export.")
        return

    console.text(f"Transactions to export: {fmt_count(len(txns))}")
    console.text(f"Format: {format.upper()}")

    try:
        if format.lower() == "csv":
            filepath = export_to_csv(txns)
        elif format.lower() in ("parquet", "pq"):
            filepath = export_to_parquet(txns)
        elif format.lower() in ("dataframe", "df"):
            df = transactions_to_dataframe(txns)
            console.success(f"DataFrame created: {len(df)} rows × {len(df.columns)} columns")
            console.text(f"Columns: {', '.join(df.columns.tolist())}")
            console.blank()
            console.text("Preview:")
            print(df.head(10).to_string(index=False))
            return
        else:
            console.error(f"Unknown format: {format}")
            console.text("Supported formats: csv, parquet, dataframe")
            return

        console.success(f"Exported to: {filepath}")
        console.text(f"File size: {filepath.stat().st_size / 1024:.1f} KB")

        console.hint("Next steps:")
        console.next_step("pf enrich", "Categorize transactions")
        console.next_step("pf import --summary", "View transaction summary")

    except ImportError as e:
        console.error(str(e))


# %% 8. Main -------------------------------------------------------------------------------------------------
def parse_arguments() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Import bank statements from PDF files into raw transactions.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  pf import                     Import new statements
  pf import --reprocess         Re-import all statements
  pf import --summary           Show raw transaction summary
  pf import --balances          Show account balances
  pf import --export csv        Export to CSV
  pf import --export parquet    Export to Parquet

Statement Naming:
  Place PDFs in the 'statements/' directory.
  Format: YYYY-MM_account.pdf

  Examples:
    2024-01_everyday.pdf
    2024-01_growth_saver.pdf
    2024-01_flex_saver.pdf

Data Pipeline:
  1. PDF Statement  →  TransactionRaw   (this script)
  2. TransactionRaw →  Transaction      (pf enrich)
  3. Transaction    →  Journal Entry    (pf journal)
  4. Journal Entry  →  Statements       (pf report)
"""
    )

    parser.add_argument(
        "--reprocess",
        action="store_true",
        help="Re-import all statements (ignore existing history)"
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="Show summary of imported raw transactions"
    )
    parser.add_argument(
        "--balances",
        action="store_true",
        help="Show current account balances"
    )
    parser.add_argument(
        "--export",
        type=str,
        metavar="FORMAT",
        help="Export raw transactions (csv, parquet, dataframe)"
    )
    parser.add_argument(
        "--quiet", "-q",
        action="store_true",
        help="Minimal output"
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Verbose output"
    )

    return parser.parse_args()


def main() -> None:
    """Main entry point for the import script."""
    args = parse_arguments()

    # Configure console
    global console
    console = Console(quiet=args.quiet, verbose=args.verbose)

    if args.summary:
        cmd_summary()
    elif args.balances:
        cmd_balances()
    elif args.export:
        cmd_export(args.export)
    else:
        cmd_import(reprocess=args.reprocess)


if __name__ == "__main__":
    main()