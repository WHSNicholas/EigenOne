#!/usr/bin/env python3
# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                                  Scripts - Enrich                                                    #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Enrich raw transactions with categories, types, and counterparties.

This script applies enrichment rules to raw transactions and provides an interactive
interface for manual categorization of unmatched transactions.

Usage
-----
    pf enrich                           # Run full enrichment (auto + offer manual)
    pf enrich --auto                    # Auto rules only, no manual prompts
    pf enrich --manual                  # Jump to manual review queue
    pf enrich --stats                   # Show enrichment statistics
    pf enrich --unmatched               # List unmatched transactions
    pf enrich --preview                 # Preview enrichment without saving

Workflow
--------
1. Load raw transactions from transactions_raw.json
2. Apply rules from rules.yaml (first match wins)
3. Preserve any existing manual enrichments
4. Optionally enter interactive manual review for unmatched transactions
5. Save enriched transactions to transactions_enriched.json

Rules
-----
Rules are defined in src/config/rules.yaml. Each rule specifies:
- match: conditions (description_contains, direction, amount_min/max)
- enrich: fields to set (type, category, counterparty)
- manual: true to require manual review

Data Pipeline
-------------
    1. PDF Statement  →  TransactionRaw   (pf import)
    2. TransactionRaw →  Transaction      (this script)
    3. Transaction    →  Journal Entry    (pf journal)
    4. Journal Entry  →  Statements       (pf report)
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid5

import yaml

# Path setup
SCRIPT_PATH = Path(__file__).resolve()
PROJECT_ROOT = SCRIPT_PATH.parents[2]
SRC_DIR = PROJECT_ROOT / "src"
sys.path.insert(0, str(SRC_DIR))

from config.loader import load_config
from finance.models.transaction import (
    Transaction,
    TransactionDirection,
    TransactionRaw,
    TransactionType,
)
from finance.services.enrichment import (
    EnrichmentRule,
    EnrichmentStats,
    calculate_enrichment_stats,
    enrich_transactions,
    load_rules,
    matches_rule,
)
from utils.constants import CATCHALL_RULES, EXPENSE_CATEGORIES, INCOME_CATEGORIES, TRANSFER_CATEGORIES
from utils.export import export_enriched_to_csv
from utils.ui import BACK, Console, fmt_count, fmt_label, fmt_money, fmt_pct, truncate, truncate_path
from utils.serialisation import DecimalEncoder, dict_to_transaction_raw, full_transaction_to_dict


# %% 2. Configuration ----------------------------------------------------------------------------------------
DATA_DIR = PROJECT_ROOT / "data"
CONFIG_DIR = SRC_DIR / "config"

TRANSACTIONS_RAW_FILE = DATA_DIR / "raw" / "transactions_raw.json"
TRANSACTIONS_ENRICHED_FILE = DATA_DIR / "enriched" / "transactions_enriched.json"
TRANSACTIONS_ENRICHED_CSV = DATA_DIR / "enriched" / "transactions_enriched.csv"
RULES_FILE = CONFIG_DIR / "rules.yaml"
ENTITIES_FILE = CONFIG_DIR / "entities.yaml"

NAMESPACE_ACCOUNTS = UUID("12345678-1234-5678-1234-567812345678")

# Console instance
console = Console()


# %% 3. Data Loading/Saving ----------------------------------------------------------------------------------
def load_raw_transactions() -> list[TransactionRaw]:
    """
    Load raw transactions from JSON file.

    Returns:
        List of raw transaction objects, or empty list if file doesn't exist.
    """
    if not TRANSACTIONS_RAW_FILE.exists():
        return []

    with open(TRANSACTIONS_RAW_FILE) as f:
        data = json.load(f)

    transactions = []
    for d in data:
        try:
            txn = dict_to_transaction_raw(d)
            transactions.append(txn)
        except Exception as e:
            console.warning(f"Failed to parse transaction: {e}")

    return transactions


def load_enriched_transactions() -> list[dict]:
    """
    Load enriched transactions from JSON file.

    Returns:
        List of transaction dictionaries, or empty list if file doesn't exist.
    """
    if not TRANSACTIONS_ENRICHED_FILE.exists():
        return []

    with open(TRANSACTIONS_ENRICHED_FILE) as f:
        return json.load(f)


def load_existing_manual_enrichments() -> dict[str, dict]:
    """
    Load manually reviewed enrichments from existing enriched transactions file.

    These are preserved when re-running enrichment so manual work is not lost.

    Returns:
        Mapping from fingerprint to enrichment dict for manually reviewed transactions.
    """
    if not TRANSACTIONS_ENRICHED_FILE.exists():
        return {}

    with open(TRANSACTIONS_ENRICHED_FILE) as f:
        data = json.load(f)

    manual = {}
    for txn in data:
        enr = txn.get("enrichment", {})
        if enr.get("is_reviewed") and enr.get("source") == "manual":
            fp = txn.get("fingerprint")
            if fp:
                manual[fp] = enr

    return manual


def save_enriched_transactions(transactions: list[Transaction], config=None) -> tuple[int, int]:
    """
    Save enriched transactions to JSON and CSV files.

    Args:
        transactions: List of enriched Transaction objects.
        config: Optional FinanceConfig for resolving names in CSV export.

    Returns:
        Tuple of (JSON record count, CSV row count).
    """
    TRANSACTIONS_ENRICHED_FILE.parent.mkdir(parents=True, exist_ok=True)

    data = [full_transaction_to_dict(txn) for txn in transactions]

    with open(TRANSACTIONS_ENRICHED_FILE, "w") as f:
        json.dump(data, f, indent=2, cls=DecimalEncoder)

    csv_row_count = export_enriched_to_csv(data, TRANSACTIONS_ENRICHED_CSV, config)

    return len(data), csv_row_count


def save_enriched_dicts(data: list[dict], config) -> None:
    """
    Save enriched transactions from dict format to both JSON and CSV files.

    Args:
        data: List of transaction dictionaries.
        config: FinanceConfig for name resolution in CSV.
    """
    TRANSACTIONS_ENRICHED_FILE.parent.mkdir(parents=True, exist_ok=True)

    with open(TRANSACTIONS_ENRICHED_FILE, "w") as f:
        json.dump(data, f, indent=2, cls=DecimalEncoder)

    export_enriched_to_csv(data, TRANSACTIONS_ENRICHED_CSV, config)


# %% 4. Entity Lookup ----------------------------------------------------------------------------------------
def build_entity_lookup(config) -> dict[str, UUID]:
    """
    Build a lookup dict from entity/account keys to UUIDs.

    Args:
        config: FinanceConfig containing entities and accounts.

    Returns:
        Mapping from keys to UUIDs for counterparty resolution.
    """
    lookup = {}

    for key, entity in config.entities.items():
        lookup[key] = entity.id

    for key, account in config.accounts.items():
        lookup[key] = account.id

    return lookup


# %% 5. Category Helpers -------------------------------------------------------------------------------------
def get_categories_for_type(txn_type: TransactionType) -> list[str]:
    """
    Get valid categories for a transaction type.

    Args:
        txn_type: The transaction type (EXPENSE, INCOME, or TRANSFER).

    Returns:
        List of valid category strings for the type.
    """
    if txn_type == TransactionType.EXPENSE:
        return EXPENSE_CATEGORIES
    elif txn_type == TransactionType.INCOME:
        return INCOME_CATEGORIES
    elif txn_type == TransactionType.TRANSFER:
        return TRANSFER_CATEGORIES
    return ["other"]


# %% 6. Manual Rules -----------------------------------------------------------------------------------------
def find_manual_rules(rules: list[EnrichmentRule]) -> list[EnrichmentRule]:
    """
    Find rules that require manual enrichment.

    Args:
        rules: List of all enrichment rules.

    Returns:
        List of rules with manual=True in their enrich section.
    """
    return [r for r in rules if r.enrich.manual]


def find_pending_transactions(
    enriched_data: list[dict],
    raw_transactions: list[TransactionRaw],
    manual_rules: list[EnrichmentRule],
    include_unmatched: bool = True,
) -> list[tuple[dict, EnrichmentRule | None]]:
    """
    Find transactions that need manual enrichment.

    Args:
        enriched_data: Existing enriched transaction dicts.
        raw_transactions: Raw transaction objects.
        manual_rules: Rules requiring manual review.
        include_unmatched: Whether to include unmatched transactions.

    Returns:
        List of (txn_dict, matched_rule) tuples needing review.
    """
    # Build lookup by fingerprint
    enriched_by_fp = {d.get("fingerprint"): d for d in enriched_data}
    raw_by_fp = {t.fingerprint: t for t in raw_transactions}

    pending = []

    for txn_dict in enriched_data:
        fp = txn_dict.get("fingerprint")
        enr = txn_dict.get("enrichment", {})

        # Skip already reviewed
        if enr.get("is_reviewed") and enr.get("source") == "manual":
            continue

        # Check if matches a manual rule
        raw_txn = raw_by_fp.get(fp)
        if raw_txn:
            for rule in manual_rules:
                if matches_rule(raw_txn, rule):
                    pending.append((txn_dict, rule))
                    break
            else:
                # Check if unmatched (caught by catch-all rules)
                if include_unmatched and enr.get("applied_rule") in CATCHALL_RULES:
                    pending.append((txn_dict, None))

    return pending


# %% 7. YAML Rule/Entity Management --------------------------------------------------------------------------
def load_yaml_file(path: Path) -> dict | list:
    """
    Load a YAML file safely.

    Args:
        path: Path to the YAML file.

    Returns:
        Parsed YAML content (dict or list).
    """
    if not path.exists():
        return [] if "rules" in path.name else {}

    with open(path, "r", encoding="utf-8") as f:
        content = yaml.safe_load(f)
        return content if content is not None else ([] if "rules" in path.name else {})


def get_existing_rule_names(path: Path) -> set[str]:
    """
    Get all existing rule names from rules.yaml.

    Args:
        path: Path to rules.yaml.

    Returns:
        Set of existing rule names.
    """
    rules = load_yaml_file(path)
    if not isinstance(rules, list):
        return set()
    return {r.get("name", "") for r in rules if isinstance(r, dict)}


def generate_rule_name(description: str, direction: str, txn_type: str) -> str:
    """
    Generate a descriptive rule name from transaction details.

    Args:
        description: Transaction description.
        direction: Transaction direction (inflow/outflow).
        txn_type: Transaction type.

    Returns:
        Generated rule name.
    """
    clean_desc = description[:40].strip()
    clean_desc = re.sub(r"[^\w\s-]", "", clean_desc)
    clean_desc = re.sub(r"\s+", " ", clean_desc).strip()
    return f"{txn_type.title()}: {clean_desc}"


def save_rule_to_yaml(
    description: str,
    direction: str,
    txn_type: str,
    category: str,
    counterparty_key: str | None = None,
    rule_name: str | None = None,
) -> str:
    """
    Append a new enrichment rule to rules.yaml.

    Args:
        description: Exact description to match.
        direction: Transaction direction (inflow/outflow).
        txn_type: Transaction type (income/expense/transfer).
        category: Category to assign.
        counterparty_key: Optional counterparty entity key.
        rule_name: Optional custom rule name.

    Returns:
        Name of the saved rule.
    """
    if not rule_name:
        rule_name = generate_rule_name(description, direction, txn_type)

    existing_names = get_existing_rule_names(RULES_FILE)
    if rule_name in existing_names:
        base_name = rule_name
        counter = 2
        while rule_name in existing_names:
            rule_name = f"{base_name} ({counter})"
            counter += 1

    timestamp = datetime.now(timezone.utc).isoformat()

    yaml_lines = [
        "",
        f"  # Added by pf enrich on {timestamp[:10]}",
        f"  - name: \"{rule_name}\"",
        "    match:",
        f"      description_exact: \"{description.lower()}\"",
        f"      direction: {direction}",
        "    enrich:",
        f"      type: {txn_type}",
        f"      category: {category}",
    ]

    if counterparty_key:
        yaml_lines.append(f"      counterparty: {counterparty_key}")

    yaml_text = "\n".join(yaml_lines) + "\n"

    RULES_FILE.parent.mkdir(parents=True, exist_ok=True)

    with open(RULES_FILE, "a", encoding="utf-8") as f:
        f.write(yaml_text)

    return rule_name


def entity_exists(entity_key: str) -> bool:
    """
    Check if an entity exists in entities.yaml.

    Args:
        entity_key: Key to look for.

    Returns:
        True if entity exists.
    """
    entities = load_yaml_file(ENTITIES_FILE)

    if not isinstance(entities, dict):
        return False

    for section_data in entities.values():
        if isinstance(section_data, dict) and entity_key in section_data:
            return True

    return False


def save_entity_to_yaml(
    entity_key: str,
    entity_name: str,
    entity_type: str = "merchant",
    aliases: list[str] | None = None,
) -> None:
    """
    Append a new entity to entities.yaml.

    Args:
        entity_key: Unique key for the entity.
        entity_name: Display name.
        entity_type: Entity type (merchant/employer/person/institution/other).
        aliases: Optional list of aliases for matching.
    """
    section_map = {
        "merchant": "merchants",
        "employer": "employers",
        "person": "people",
        "institution": "institutions",
        "other": "other",
    }
    section = section_map.get(entity_type, "merchants")

    yaml_lines = [
        f"  {entity_key}:",
        f"    name: {entity_name}",
        f"    type: {entity_type}",
    ]

    if aliases:
        yaml_lines.append("    aliases:")
        for alias in aliases:
            yaml_lines.append(f"      - {alias}")

    entity_yaml = "\n".join(yaml_lines) + "\n"

    ENTITIES_FILE.parent.mkdir(parents=True, exist_ok=True)

    if not ENTITIES_FILE.exists():
        with open(ENTITIES_FILE, "w", encoding="utf-8") as f:
            f.write(f"# Entities configuration\n\n{section}:\n{entity_yaml}")
        return

    with open(ENTITIES_FILE, "a", encoding="utf-8") as f:
        f.write(f"\n{entity_yaml}")


# %% 8. Display Functions ------------------------------------------------------------------------------------
def display_stats(stats: EnrichmentStats) -> None:
    """
    Display enrichment statistics to console.

    Args:
        stats: Calculated enrichment statistics.
    """
    console.header("Personal Finance", "Enrichment Statistics")

    # Overall stats
    console.text(f"Total transactions:  {fmt_count(stats.total)}")
    console.text(f"Matched by rules:    {fmt_count(stats.matched)} ({fmt_pct(stats.match_rate)})")
    console.text(f"Unmatched (default): {fmt_count(stats.unmatched)} ({fmt_pct(100 - stats.match_rate)})")

    # By transaction type
    if stats.by_type:
        console.tree_start("By Transaction Type")
        console.blank()
        for type_name, count in sorted(stats.by_type.items()):
            pct = (count / stats.total) * 100 if stats.total > 0 else 0
            bar = "█" * int(pct / 5) + "░" * (20 - int(pct / 5))
            console.tree_item(f"{fmt_label(type_name.capitalize(), 12)} {bar} {fmt_count(count):>6} ({fmt_pct(pct)})")
        console.tree_end()

    # By category (top 15)
    if stats.by_category:
        console.tree_start("By Category (Top 15)")
        console.blank()
        sorted_cats = sorted(stats.by_category.items(), key=lambda x: -x[1])
        for cat_name, count in sorted_cats[:15]:
            pct = (count / stats.total) * 100 if stats.total > 0 else 0
            console.tree_item(f"{fmt_label(cat_name, 20)} {fmt_count(count):>6} ({fmt_pct(pct)})")
        if len(sorted_cats) > 15:
            console.tree_item(f"... and {len(sorted_cats) - 15} more categories")
        console.tree_end()

    # By rule (top matches)
    if stats.by_rule:
        console.tree_start("Top Rules by Match Count")
        console.blank()
        sorted_rules = sorted(stats.by_rule.items(), key=lambda x: -x[1])
        for rule_name, count in sorted_rules[:10]:
            display_name = truncate(rule_name, 38)
            console.tree_item(f"{fmt_label(display_name, 38)} {fmt_count(count):>6}")
        if len(sorted_rules) > 10:
            console.tree_item(f"... and {len(sorted_rules) - 10} more rules")
        console.tree_end()


def display_unmatched(transactions: list[Transaction], limit: int = 50) -> None:
    """
    Display transactions that didn't match any specific rule.

    Args:
        transactions: List of enriched transactions to analyse.
        limit: Maximum number of patterns to display.
    """
    console.header("Personal Finance", "Unmatched Transactions")

    unmatched = [
        txn for txn in transactions
        if txn.enrichment and txn.enrichment.applied_rule in CATCHALL_RULES
    ]

    if not unmatched:
        console.success("All transactions matched a specific rule!")
        return

    console.text(f"{len(unmatched)} transactions matched only catch-all rules")

    # Group by description pattern
    by_desc: dict[str, list[Transaction]] = defaultdict(list)
    for txn in unmatched:
        pattern = txn.transaction_raw.description[:30]
        by_desc[pattern].append(txn)

    sorted_patterns = sorted(by_desc.items(), key=lambda x: -len(x[1]))

    console.tree_start(f"Grouped by Description Pattern (top {min(limit, len(sorted_patterns))})")
    console.blank()

    for pattern, txns in sorted_patterns[:limit]:
        total_amount = sum(t.transaction_raw.amount for t in txns)
        direction = txns[0].transaction_raw.direction.value

        console.tree_item(f"[{len(txns):>3}×] {pattern}...")
        console.tree_item(f"      Direction: {direction}, Total: {fmt_money(total_amount)}")

    if len(sorted_patterns) > limit:
        remaining = len(sorted_patterns) - limit
        console.tree_item(f"... and {remaining} more patterns")
    console.tree_end()

    # Suggest rules
    console.tree_start("Suggested Rules for rules.yaml")
    console.blank()

    for pattern, txns in sorted_patterns[:5]:
        direction = txns[0].transaction_raw.direction.value
        words = pattern.split()
        keyword = words[0] if words else pattern[:10]

        console.tree_item(f'- name: "{keyword} transactions"')
        console.tree_item(f"  match:")
        console.tree_item(f'    description_contains: "{keyword}"')
        console.tree_item(f"    direction: {direction}")
        console.tree_item(f"  enrich:")
        console.tree_item(f"    type: {'expense' if direction == 'outflow' else 'income'}")
        console.tree_item(f"    category: other")
        console.blank()

    console.tree_end()


def display_preview(transactions: list[Transaction], limit: int = 20) -> None:
    """
    Display a preview of enriched transactions.

    Args:
        transactions: List of enriched transactions.
        limit: Maximum number of transactions to display.
    """
    console.header("Personal Finance", "Enrichment Preview")

    console.text(f"Showing first {min(limit, len(transactions))} transactions:")
    console.blank()

    # Table header
    print("  ┌" + "─" * 88 + "┐")
    print(f"  │ {'Date':<12} {'Amount':>12} {'Type':<10} {'Category':<15} {'Rule':<25}     │")
    print("  ├" + "─" * 88 + "┤")

    for txn in transactions[:limit]:
        raw = txn.transaction_raw
        enr = txn.enrichment

        if raw.direction == TransactionDirection.OUTFLOW:
            amount_str = f"-${raw.amount:,.2f}"
        else:
            amount_str = f"+${raw.amount:,.2f}"

        type_str = enr.transaction_type.value if enr else "?"
        cat_str = enr.category.value if enr and enr.category else "—"
        rule_str = enr.applied_rule[:24] if enr and enr.applied_rule else "(no match)"

        print(f"  │ {raw.date}  {amount_str:>12}  {type_str:<10} {cat_str:<15} {rule_str:<25} │")

    print("  └" + "─" * 88 + "┘")

    if len(transactions) > limit:
        console.text(f"... and {len(transactions) - limit} more transactions")


def display_transaction(txn_dict: dict, rule: EnrichmentRule | None) -> None:
    """
    Display transaction details for manual review.

    Args:
        txn_dict: Transaction dictionary.
        rule: Matched rule, or None for unmatched transactions.
    """
    console.header("Personal Finance", "Manual Enrichment Required")

    enr = txn_dict.get("enrichment", {})

    if rule:
        console.text(f"Rule Matched:   {rule.name}")
        console.text(f"Default Type:   {rule.enrich.type.value}")
    else:
        console.text(f"Rule Matched:   (unmatched - no rule)")
        direction = txn_dict.get("direction", "outflow")
        default_type = "income" if direction == "inflow" else "expense"
        console.text(f"Default Type:   {default_type}")

    console.blank()
    console.tree_start("Transaction Details")
    console.tree_item(f"Date:        {txn_dict.get('date')}")
    console.tree_item(f"Amount:      ${Decimal(str(txn_dict.get('amount', 0))):,.2f} ({txn_dict.get('direction')})")
    console.tree_item(f"Description: {txn_dict.get('description')}")
    console.tree_item(f"Account:     {txn_dict.get('account_name') or txn_dict.get('account_id')}")

    if enr.get("category"):
        console.blank()
        console.tree_item(f"Current Type:     {enr.get('transaction_type')}")
        console.tree_item(f"Current Category: {enr.get('category')}")

    console.tree_end()


# %% 9. Manual Enrichment Logic ------------------------------------------------------------------------------
def enrich_transaction_manually(
    txn_dict: dict,
    rule: EnrichmentRule | None,
    config,
    entity_lookup: dict[str, UUID],
) -> str:
    """
    Interactively enrich a single transaction.

    Uses a step loop so the user can type 'back' at any step to return to the
    previous step and re-enter their choice.

    Args:
        txn_dict: Transaction dictionary (modified in place).
        rule: Matched rule, or None for unmatched transactions.
        config: FinanceConfig for entity resolution.
        entity_lookup: Entity key to UUID mapping.

    Returns:
        "enriched" if transaction was enriched, "skipped" if skipped, "deleted" if deleted.
    """
    display_transaction(txn_dict, rule)

    step = 0
    selected_type_str = None
    txn_type = None
    transfer_account_key = None
    category = None
    counterparty_key = None
    counterparty_id = None

    while step <= 4:
        if step == 0:  # Transaction type
            type_choices = ["expense", "income", "transfer", "skip", "delete"]
            console.blank()
            result = console.prompt_choice(
                "Transaction type:",
                type_choices,
                allow_empty=False,
                allow_back=False,  # can't go back from first step
            )

            if result == "skip":
                return "skipped"
            if result == "delete":
                return "deleted"

            selected_type_str = result
            txn_type = TransactionType(result)
            step += 1

        elif step == 1:  # Transfer account (only for transfers)
            if txn_type != TransactionType.TRANSFER:
                transfer_account_key = None
                step += 1
                continue

            accounts_config = load_yaml_file(Path(CONFIG_DIR) / "accounts.yaml")
            account_keys = []
            for section_data in accounts_config.values():
                if isinstance(section_data, dict):
                    account_keys.extend(section_data.keys())

            if account_keys:
                result = console.prompt_choice(
                    "Transfer to/from account:",
                    account_keys,
                    allow_empty=False,
                    allow_back=True,
                )
                if result == BACK:
                    step -= 1
                    continue
                transfer_account_key = result
            step += 1

        elif step == 2:  # Category
            categories = get_categories_for_type(txn_type)
            result = console.prompt_choice(
                "Category:",
                categories,
                allow_empty=False,
                allow_back=True,
            )
            if result == BACK:
                # Skip back over transfer step if not a transfer
                if txn_type != TransactionType.TRANSFER:
                    step = 0
                else:
                    step -= 1
                continue

            if not result:
                return "skipped"

            category = result
            step += 1

        elif step == 3:  # Counterparty
            result = console.prompt_text("Counterparty key (optional)", allow_back=True)
            if result == BACK:
                step -= 1
                continue

            counterparty_key = result if result else None
            counterparty_id = None

            if counterparty_key:
                if counterparty_key in entity_lookup:
                    counterparty_id = str(entity_lookup[counterparty_key])
                elif not entity_exists(counterparty_key):
                    if console.prompt_yes_no(f"  Create entity '{counterparty_key}'?", default=True):
                        entity_name = console.prompt_text(
                            "Entity name",
                            default=counterparty_key.replace("_", " ").title(),
                        )
                        entity_type = console.prompt_choice(
                            "Entity type:",
                            ["merchant", "employer", "person", "institution", "other"],
                            allow_empty=False,
                        ) or "merchant"
                        save_entity_to_yaml(counterparty_key, entity_name, entity_type)
                        console.success(f"Created entity: {counterparty_key}")

            step += 1

        elif step == 4:  # Rule save
            if console.prompt_yes_no("  Save as rule for future matches?", default=False):
                description = txn_dict.get("description", "")
                direction = txn_dict.get("direction", "outflow")
                rule_name = save_rule_to_yaml(
                    description=description,
                    direction=direction,
                    txn_type=selected_type_str,
                    category=category,
                    counterparty_key=counterparty_key if counterparty_key else None,
                )
                console.success(f"Saved rule: {rule_name}")
            step += 1

    # Update enrichment
    enr = txn_dict.setdefault("enrichment", {})
    enr["transaction_type"] = selected_type_str
    enr["category"] = category
    enr["source"] = "manual"
    enr["is_reviewed"] = True
    enr["reviewed_at"] = datetime.now(timezone.utc).isoformat()
    if counterparty_id:
        enr["counterparty_id"] = counterparty_id

    if txn_type == TransactionType.TRANSFER and transfer_account_key:
        direction = txn_dict.get("direction", "outflow")
        source_account_id = txn_dict.get("account_id")
        transfer_account_id = str(uuid5(NAMESPACE_ACCOUNTS, transfer_account_key))
        if direction == "outflow":
            enr["from_account_id"] = source_account_id
            enr["to_account_id"] = transfer_account_id
        else:
            enr["from_account_id"] = transfer_account_id
            enr["to_account_id"] = source_account_id

    return "enriched"


# %% 10. Commands --------------------------------------------------------------------------------------------
def cmd_enrich(preview: bool = False, auto_only: bool = False) -> int:
    """
    Enrich raw transactions using rules.

    Args:
        preview: If True, display preview without saving.
        auto_only: If True, skip manual enrichment prompts.

    Returns:
        Number of transactions pending manual review.
    """
    console.header("Personal Finance", "Enrich Transactions")

    # Load raw transactions
    console.tree_start("Loading Raw Transactions")
    raw_transactions = load_raw_transactions()

    if not raw_transactions:
        console.tree_item(f"⚠ No raw transactions found in {TRANSACTIONS_RAW_FILE}")
        console.tree_item("  Run 'pf import' first.")
        console.tree_end()
        return 0

    console.tree_item(f"✓ Loaded: {fmt_count(len(raw_transactions))} transactions")
    console.tree_end()

    # Load config
    console.tree_start("Loading Configuration")
    config = load_config(str(CONFIG_DIR))
    entity_lookup = build_entity_lookup(config)
    console.tree_item(f"✓ Entities available: {fmt_count(len(entity_lookup))}")
    console.tree_end()

    # Load rules
    console.tree_start("Loading Enrichment Rules")
    rules = load_rules(RULES_FILE)

    if not rules:
        console.tree_item(f"⚠ No rules found in {RULES_FILE}")
        console.tree_item("  Transactions will be enriched with default types only.")
    else:
        console.tree_item(f"✓ Rules loaded: {fmt_count(len(rules))}")

    # Load existing manual enrichments to preserve them
    manual_enrichments = load_existing_manual_enrichments()
    if manual_enrichments:
        console.tree_item(f"✓ Manual enrichments preserved: {fmt_count(len(manual_enrichments))}")
    console.tree_end()

    # Enrich transactions
    console.tree_start("Enriching Transactions (TransactionRaw → Transaction)")
    console.blank()
    console.tree_item("Applying rules...")

    enriched = enrich_transactions(raw_transactions, rules, entity_lookup, manual_enrichments)

    # Calculate stats
    stats = calculate_enrichment_stats(enriched)

    console.tree_item(f"✓ Enriched:  {fmt_count(stats.total)} transactions")
    console.tree_item(f"✓ Matched:   {fmt_count(stats.matched)} ({fmt_pct(stats.match_rate)})")
    console.tree_item(f"○ Unmatched: {fmt_count(stats.unmatched)}")
    console.tree_end()

    if preview:
        display_preview(enriched)
        console.warning("Preview mode - not saving.")
        return stats.unmatched

    # Save enriched transactions
    console.tree_start("Saving Enriched Transactions")
    json_count, csv_count = save_enriched_transactions(enriched, config)
    console.tree_item(f"JSON: {truncate_path(TRANSACTIONS_ENRICHED_FILE, 55)}")
    console.tree_item(f"      {json_count} transactions")
    console.tree_item(f"CSV:  {truncate_path(TRANSACTIONS_ENRICHED_CSV, 55)}")
    console.tree_item(f"      {csv_count} rows")
    console.tree_end()

    # Summary
    display_stats(stats)

    # Calculate actual pending count (unmatched AND not yet manually reviewed)
    pending_count = 0
    for txn in enriched:
        enr = txn.enrichment
        if enr and enr.applied_rule in CATCHALL_RULES:
            # This is unmatched - check if already manually reviewed
            if not (enr.is_reviewed and enr.source == "manual"):
                pending_count += 1

    # Offer manual review only if there are actually pending transactions
    if pending_count > 0 and not auto_only:
        if pending_count == stats.unmatched:
            console.hint(f"{pending_count} transactions need manual review.")
        else:
            console.hint(f"{stats.unmatched} unmatched, {pending_count} still need review.")
        if console.prompt_yes_no("  Review now?", default=False):
            cmd_manual()

    # Show appropriate next steps
    if pending_count > 0:
        console.hint("Suggestions for unmatched transactions:")
        console.next_step("pf enrich --unmatched", "View unmatched patterns")
        console.next_step("pf enrich --manual", "Manually review transactions")
    elif stats.unmatched > 0:
        # All unmatched were already reviewed
        console.success(f"All {stats.unmatched} unmatched transactions have been manually reviewed.")
        console.hint("Next step:")
        console.next_step("pf journal", "Generate journal entries")
    else:
        console.hint("All transactions matched! Next step:")
        console.next_step("pf journal", "Generate journal entries")

    return stats.unmatched


def cmd_manual(rule_filter: str | None = None, unmatched_only: bool = False) -> None:
    """
    Interactively enrich pending transactions.

    Args:
        rule_filter: If set, only process transactions matching this rule name.
        unmatched_only: If True, only process unmatched transactions.
    """
    console.header("Personal Finance", "Manual Enrichment")

    raw_transactions = load_raw_transactions()
    enriched_data = load_enriched_transactions()
    rules = load_rules(RULES_FILE)
    manual_rules = find_manual_rules(rules)
    config = load_config(str(CONFIG_DIR))

    if not enriched_data:
        console.warning("No enriched transactions found.")
        console.text("Run 'pf enrich' first.")
        return

    entity_lookup = build_entity_lookup(config)

    # Filter by rule name if specified
    if rule_filter:
        manual_rules = [r for r in manual_rules if r.name == rule_filter]
        if not manual_rules:
            console.warning(f"Rule '{rule_filter}' not found or not marked as manual.")
            return

    # Determine what to include
    include_unmatched = not rule_filter

    # Find pending
    pending = find_pending_transactions(
        enriched_data, raw_transactions, manual_rules, include_unmatched=include_unmatched
    )

    # Filter based on --unmatched flag
    if unmatched_only:
        pending = [(t, r) for t, r in pending if r is None]

    if not pending:
        console.success("No transactions pending manual enrichment.")
        return

    # Show breakdown
    manual_rule_count = sum(1 for _, r in pending if r is not None)
    unmatched_count = sum(1 for _, r in pending if r is None)

    console.tree_start(f"Found {len(pending)} transactions to review")
    if manual_rule_count > 0:
        console.tree_item(f"From manual rules: {manual_rule_count}")
    if unmatched_count > 0:
        console.tree_item(f"Unmatched (no rule): {unmatched_count}")
    console.blank()
    console.tree_item("Press Ctrl+C at any time to save and exit.")
    console.tree_end()

    enriched_count = 0
    deleted_count = 0
    skipped_count = 0

    # History tracks (txn_dict, action, original_index_in_enriched_data) for back navigation
    history: list[tuple[dict, str, int | None]] = []

    try:
        idx = 0
        while idx < len(pending):
            txn_dict, rule = pending[idx]
            rule_label = rule.name if rule else "(unmatched)"
            console.text(f"\n  ── Transaction {idx + 1}/{len(pending)} ── {rule_label}")

            result = enrich_transaction_manually(txn_dict, rule, config, entity_lookup)
            if result == "enriched":
                enriched_count += 1
                save_enriched_dicts(enriched_data, config)
                console.success("Saved")
                history.append((txn_dict, "enriched", None))
            elif result == "deleted":
                original_pos = enriched_data.index(txn_dict)
                enriched_data.remove(txn_dict)
                deleted_count += 1
                save_enriched_dicts(enriched_data, config)
                console.success("Deleted")
                history.append((txn_dict, "deleted", original_pos))
            else:
                skipped_count += 1
                console.pending("Skipped")
                history.append((txn_dict, "skipped", None))

            if idx < len(pending) - 1:
                action = console.prompt_action("Next?", allow_back=(idx > 0))
                if action == "back":
                    # Undo counts from this transaction
                    _, current_action, _ = history.pop()
                    if current_action == "enriched":
                        enriched_count -= 1
                    elif current_action == "deleted":
                        deleted_count -= 1
                    elif current_action == "skipped":
                        skipped_count -= 1

                    # Undo counts from the previous transaction and restore if deleted
                    prev_txn, prev_action, prev_pos = history.pop()
                    if prev_action == "enriched":
                        enriched_count -= 1
                    elif prev_action == "deleted":
                        deleted_count -= 1
                        # Re-insert the deleted transaction at its original position
                        if prev_pos is not None:
                            enriched_data.insert(prev_pos, prev_txn)
                            save_enriched_dicts(enriched_data, config)
                    elif prev_action == "skipped":
                        skipped_count -= 1

                    idx -= 1
                    continue
                elif action == "stop":
                    break

            idx += 1

    except KeyboardInterrupt:
        console.warning("\nInterrupted - saving progress...")
        save_enriched_dicts(enriched_data, config)

    console.summary_box("Manual Enrichment Summary", [
        ("Enriched:", str(enriched_count)),
        ("Deleted:", str(deleted_count)),
        ("Skipped:", str(skipped_count)),
        ("Output:", str(TRANSACTIONS_ENRICHED_FILE)),
    ])


def cmd_stats() -> None:
    """Show statistics for already-enriched transactions."""
    enriched_data = load_enriched_transactions()

    if not enriched_data:
        console.header("Personal Finance", "Enrichment Statistics")
        console.warning(f"No enriched transactions found in {TRANSACTIONS_ENRICHED_FILE}")
        console.text("Run 'pf enrich' first.")
        return

    # Calculate stats from saved data
    stats = EnrichmentStats(total=len(enriched_data))

    for txn_dict in enriched_data:
        enr = txn_dict.get("enrichment")
        if not enr:
            stats.unmatched += 1
            continue

        if enr.get("applied_rule") and enr.get("applied_rule") not in CATCHALL_RULES:
            stats.matched += 1
            rule_name = enr["applied_rule"]
            stats.by_rule[rule_name] = stats.by_rule.get(rule_name, 0) + 1
        else:
            stats.unmatched += 1
            if enr.get("applied_rule"):
                stats.by_rule[enr["applied_rule"]] = stats.by_rule.get(enr["applied_rule"], 0) + 1

        if enr.get("transaction_type"):
            type_name = enr["transaction_type"]
            stats.by_type[type_name] = stats.by_type.get(type_name, 0) + 1

        if enr.get("category"):
            cat_name = enr["category"]
            stats.by_category[cat_name] = stats.by_category.get(cat_name, 0) + 1

    display_stats(stats)


def cmd_unmatched() -> None:
    """Show unmatched transactions with suggestions."""
    raw_transactions = load_raw_transactions()

    if not raw_transactions:
        console.header("Personal Finance", "Unmatched Transactions")
        console.warning("No raw transactions found.")
        return

    config = load_config(str(CONFIG_DIR))
    entity_lookup = build_entity_lookup(config)
    rules = load_rules(RULES_FILE)

    enriched = enrich_transactions(raw_transactions, rules, entity_lookup)

    display_unmatched(enriched)


def cmd_list() -> None:
    """List transactions pending manual enrichment."""
    console.header("Personal Finance", "Pending Manual Enrichments")

    raw_transactions = load_raw_transactions()
    enriched_data = load_enriched_transactions()
    rules = load_rules(RULES_FILE)
    manual_rules = find_manual_rules(rules)

    if not enriched_data:
        console.warning("No enriched transactions found.")
        console.text("Run 'pf enrich' first.")
        return

    # Find pending
    pending = find_pending_transactions(enriched_data, raw_transactions, manual_rules)

    # Separate by type
    manual_rule_pending = [(t, r) for t, r in pending if r is not None]
    unmatched_pending = [(t, r) for t, r in pending if r is None]

    # Count already reviewed
    reviewed_count = sum(
        1 for d in enriched_data
        if d.get("enrichment", {}).get("is_reviewed") and d.get("enrichment", {}).get("source") == "manual"
    )

    # Display manual rules
    if manual_rules:
        console.tree_start(f"Manual Rules Found: {len(manual_rules)}")
        for r in manual_rules:
            console.tree_item(f"• {r.name}")
        console.tree_end()
    else:
        console.pending("No manual rules defined in rules.yaml")

    # Display counts
    console.tree_start("Summary")
    console.tree_item(f"Pending from manual rules: {len(manual_rule_pending):>6}")
    console.tree_item(f"Pending from unmatched:    {len(unmatched_pending):>6}")
    console.tree_item(f"Total pending:             {len(pending):>6}")
    console.tree_item(f"Already reviewed:          {reviewed_count:>6}")
    console.tree_end()

    # Display pending transactions
    if pending:
        if manual_rule_pending:
            console.tree_start("Transactions from Manual Rules")
            console.blank()
            for txn_dict, rule in manual_rule_pending[:10]:
                amount = Decimal(str(txn_dict.get("amount", 0)))
                rule_name = truncate(rule.name, 20) if rule else "—"
                desc = truncate(txn_dict.get('description', ''), 30)
                console.tree_item(f"{txn_dict.get('date')}  ${amount:>10,.2f}  [{rule_name}]  {desc}")
            if len(manual_rule_pending) > 10:
                console.tree_item(f"... and {len(manual_rule_pending) - 10} more")
            console.tree_end()

        if unmatched_pending:
            console.tree_start("Unmatched Transactions (no rule)")
            console.blank()
            for txn_dict, _ in unmatched_pending[:10]:
                amount = Decimal(str(txn_dict.get("amount", 0)))
                direction = txn_dict.get("direction", "")
                desc = truncate(txn_dict.get('description', ''), 35)
                console.tree_item(f"{txn_dict.get('date')}  ${amount:>10,.2f}  [{direction}]  {desc}")
            if len(unmatched_pending) > 10:
                console.tree_item(f"... and {len(unmatched_pending) - 10} more")
            console.tree_end()


# %% 11. Main ------------------------------------------------------------------------------------------------
def parse_arguments() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Enrich raw transactions with categories using rules.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  pf enrich                     Run full enrichment (auto + offer manual)
  pf enrich --auto              Auto rules only, no manual prompts
  pf enrich --manual            Jump to manual review queue
  pf enrich --preview           Preview enrichment without saving
  pf enrich --stats             Show enrichment statistics
  pf enrich --unmatched         List unmatched transactions
  pf enrich --list              Show pending manual enrichments

Data Pipeline:
  1. PDF Statement  →  TransactionRaw   (pf import)
  2. TransactionRaw →  Transaction      (this script)
  3. Transaction    →  Journal Entry    (pf journal)
  4. Journal Entry  →  Statements       (pf report)

Rules:
  Edit src/config/rules.yaml to add/modify enrichment rules.
  First matching rule wins.
"""
    )

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--auto",
        action="store_true",
        help="Run automatic enrichment only (no manual prompts)"
    )
    mode_group.add_argument(
        "--manual",
        action="store_true",
        help="Jump directly to manual enrichment queue"
    )
    mode_group.add_argument(
        "--preview",
        action="store_true",
        help="Preview enrichment without saving"
    )
    mode_group.add_argument(
        "--stats",
        action="store_true",
        help="Show enrichment statistics"
    )
    mode_group.add_argument(
        "--unmatched",
        action="store_true",
        help="List unmatched transactions with suggestions"
    )
    mode_group.add_argument(
        "--list",
        action="store_true",
        help="List transactions pending manual review"
    )

    parser.add_argument(
        "--rule",
        type=str,
        help="Process only transactions matching specific rule name (with --manual)"
    )
    parser.add_argument(
        "--unmatched-only",
        action="store_true",
        help="Process only unmatched transactions (with --manual)"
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
    """Main entry point for the enrichment script."""
    args = parse_arguments()

    # Configure console
    global console
    console = Console(quiet=args.quiet, verbose=args.verbose)

    if args.stats:
        cmd_stats()
    elif args.unmatched:
        cmd_unmatched()
    elif args.list:
        cmd_list()
    elif args.manual:
        cmd_manual(rule_filter=args.rule, unmatched_only=args.unmatched_only)
    else:
        cmd_enrich(preview=args.preview, auto_only=args.auto)


if __name__ == "__main__":
    main()