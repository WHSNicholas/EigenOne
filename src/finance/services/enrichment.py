# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                             Finance - Services - Enrichment                                          #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Rules-based transaction enrichment engine.

This module provides the enrichment pipeline that transforms raw bank statement transactions into categorised,
semantically-rich Transaction objects. It supports rule-based matching from YAML configuration, manual enrichment
overrides, and automatic transfer pair propagation.

Pipeline
--------
1. Load rules from YAML configuration (load_rules)
2. Match each TransactionRaw against rules in priority order (find_matching_rule)
3. Create Enrichment objects with category, counterparty, and account links (create_enrichment)
4. Combine into Transaction objects (enrich_transaction)
5. Propagate categories across linked transfer pairs (propagate_transfer_categories)

Key Components
--------------
EnrichmentRule
    A complete rule with match conditions and enrichment fields.
RuleMatch
    Conditions that must all be true for a rule to match (description, amount, direction).
RuleEnrich
    Fields to set when a rule matches (type, category, counterparty, tags).
EnrichmentStats
    Statistics about the enrichment process (match rates, category breakdowns).

Functions
---------
load_rules
    Load and parse enrichment rules from YAML.
enrich_transactions
    Enrich multiple raw transactions using rules.
enrich_transaction
    Enrich a single raw transaction.
calculate_enrichment_stats
    Calculate statistics about enriched transactions.

Example
-------
    from finance.services.enrichment import load_rules, enrich_transactions

    rules = load_rules("config/rules.yaml")
    transactions = enrich_transactions(raw_transactions, rules, entity_lookup)

    for txn in transactions:
        print(f"{txn.description}: {txn.category}")
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
import logging
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import yaml

logger = logging.getLogger(__name__)

from finance.models.transaction import (
    AnnotationSource,
    Enrichment,
    ExpenseCategory,
    IncomeCategory,
    Transaction,
    TransactionDirection,
    TransactionRaw,
    TransactionType,
    TransferCategory,
)
from utils.constants import CATCHALL_RULES, CATEGORY_ALIASES


# %% 2. Rule Dataclasses -------------------------------------------------------------------------------------
@dataclass
class RuleMatch:
    """
    Conditions that must all be true for a rule to match.

    All specified conditions use AND logic - every non-None condition must match
    for the rule to apply.

    Attributes:
        description_contains: Substring that must appear in description (case-insensitive).
        description_exact: Exact description match (case-insensitive).
        description_regex: Regex pattern to match against description.
        amount_min: Minimum transaction amount (inclusive).
        amount_max: Maximum transaction amount (inclusive).
        direction: Required transaction direction (inflow/outflow).
        account: Account key for matching (reserved for future use).
        account_name: Account name that must match exactly.
        _regex_pattern: Compiled regex pattern (set during parsing).
    """

    description_contains: str | None = None
    description_exact: str | None = None
    description_regex: str | None = None
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    direction: TransactionDirection | None = None
    account: str | None = None
    account_name: str | None = None
    _regex_pattern: re.Pattern | None = field(default=None, repr=False)


@dataclass
class RuleEnrich:
    """
    Fields to set when a rule matches.

    Attributes:
        type: Transaction type to assign (income, expense, transfer).
        category: Category string (converted to appropriate enum during enrichment).
        counterparty: Entity key for counterparty lookup.
        tags: List of tags to attach to the transaction.
        notes: Optional notes to attach.
        manual: If True, requires manual selection of enrichment fields.
    """

    type: TransactionType
    category: str | None = None
    counterparty: str | None = None
    tags: list[str] = field(default_factory=list)
    notes: str | None = None
    manual: bool = False


@dataclass
class EnrichmentRule:
    """
    A complete enrichment rule with match conditions and enrichment fields.

    Attributes:
        name: Human-readable rule name (used in applied_rule field).
        match: RuleMatch conditions that must all be true.
        enrich: RuleEnrich fields to set when matched.
        priority: Rule priority (lower = higher priority, processed first).
        enabled: Whether the rule is active.
    """

    name: str
    match: RuleMatch
    enrich: RuleEnrich
    priority: int = 0
    enabled: bool = True


# %% 3. Parsing Helpers --------------------------------------------------------------------------------------
def parse_direction(value: str | None) -> TransactionDirection | None:
    """
    Parse direction string to enum.

    Args:
        value: Direction string ("inflow" or "outflow"), or None.

    Returns:
        TransactionDirection enum value, or None if input is None.
    """
    if value is None:
        return None
    return TransactionDirection(value.lower())


def parse_transaction_type(value: str) -> TransactionType:
    """
    Parse transaction type string to enum.

    Args:
        value: Transaction type string ("income", "expense", or "transfer").

    Returns:
        TransactionType enum value.
    """
    return TransactionType(value.lower())


def parse_category(
        category_str: str | None,
        transaction_type: TransactionType,
) -> IncomeCategory | ExpenseCategory | TransferCategory | None:
    """
    Parse category string to the appropriate enum based on transaction type.

    Supports common aliases (e.g., "food" -> "groceries", "restaurant" -> "dining")
    and falls back to OTHER if the category is not recognised.

    Args:
        category_str: Category string from rules (e.g., "groceries", "salary").
        transaction_type: The transaction type to determine which enum to use.

    Returns:
        The appropriate category enum value, or None if not specified.
    """
    if category_str is None:
        return None

    category_lower = category_str.lower()

    # Normalize category through aliases (defined in utils.constants)
    normalized = CATEGORY_ALIASES.get(category_lower, category_lower)

    try:
        if transaction_type == TransactionType.INCOME:
            return IncomeCategory(normalized)
        elif transaction_type == TransactionType.EXPENSE:
            return ExpenseCategory(normalized)
        elif transaction_type == TransactionType.TRANSFER:
            return TransferCategory(normalized)
    except ValueError:
        # If exact match fails, return OTHER for the appropriate type
        if transaction_type == TransactionType.INCOME:
            return IncomeCategory.OTHER
        elif transaction_type == TransactionType.EXPENSE:
            return ExpenseCategory.OTHER
        elif transaction_type == TransactionType.TRANSFER:
            return TransferCategory.OTHER

    return None


def parse_rule(rule_dict: dict[str, Any], index: int) -> EnrichmentRule:
    """
    Parse a rule dictionary from YAML into an EnrichmentRule object.

    Args:
        rule_dict: Dictionary from YAML rules list.
        index: Rule index (used for priority if not specified).

    Returns:
        Parsed EnrichmentRule object.

    Raises:
        KeyError: If required fields are missing.
        ValueError: If field values are invalid.
    """
    name = rule_dict.get("name", f"Rule {index}")
    match_dict = rule_dict.get("match", {})
    enrich_dict = rule_dict.get("enrich", {})

    # Parse match conditions
    match = RuleMatch(
        description_contains=match_dict.get("description_contains"),
        description_exact=match_dict.get("description_exact"),
        description_regex=match_dict.get("description_regex"),
        amount_min=Decimal(str(match_dict["amount_min"])) if match_dict.get("amount_min") is not None else None,
        amount_max=Decimal(str(match_dict["amount_max"])) if match_dict.get("amount_max") is not None else None,
        direction=parse_direction(match_dict.get("direction")),
        account=match_dict.get("account"),
        account_name=match_dict.get("account_name"),
    )

    # Compile regex if present
    if match.description_regex:
        try:
            match._regex_pattern = re.compile(match.description_regex, re.IGNORECASE)
        except re.error as e:
            logger.warning(f"Invalid regex in rule '{name}': {e}")
            match._regex_pattern = None

    # Parse enrichment fields
    transaction_type = parse_transaction_type(enrich_dict.get("type", "expense"))

    enrich = RuleEnrich(
        type=transaction_type,
        category=enrich_dict.get("category"),
        counterparty=enrich_dict.get("counterparty"),
        tags=enrich_dict.get("tags", []),
        notes=enrich_dict.get("notes"),
        manual=enrich_dict.get("manual", False),
    )

    return EnrichmentRule(
        name=name,
        match=match,
        enrich=enrich,
        priority=rule_dict.get("priority", index),
        enabled=rule_dict.get("enabled", True),
    )


# %% 4. Rule Loading -----------------------------------------------------------------------------------------
def load_rules(rules_path: Path | str) -> list[EnrichmentRule]:
    """
    Load enrichment rules from a YAML file.

    Args:
        rules_path: Path to rules.yaml file.

    Returns:
        List of parsed EnrichmentRule objects, sorted by priority (lower first).
    """
    rules_path = Path(rules_path)

    if not rules_path.exists():
        logger.warning(f"Rules file not found: {rules_path}")
        return []

    with open(rules_path) as f:
        data = yaml.safe_load(f)

    if not data or "rules" not in data:
        return []

    rules = []
    for i, rule_dict in enumerate(data["rules"]):
        try:
            rule = parse_rule(rule_dict, i)
            if rule.enabled:
                rules.append(rule)
        except Exception as e:
            logger.warning(f"Failed to parse rule {i}: {e}")

    # Sort by priority (lower = higher priority)
    rules.sort(key=lambda r: r.priority)

    return rules


# %% 5. Rule Matching ----------------------------------------------------------------------------------------
def matches_rule(txn: TransactionRaw, rule: EnrichmentRule) -> bool:
    """
    Check if a transaction matches a rule's conditions.

    All conditions in the rule must match (AND logic). Transaction descriptions
    are expected to be pre-normalised to lowercase.

    Args:
        txn: Raw transaction to check (description should be lowercase).
        rule: Rule to match against (patterns should be lowercase).

    Returns:
        True if all conditions match, False otherwise.
    """
    match = rule.match
    desc_lower = txn.description.lower()

    # Check description_exact (case-insensitive exact match)
    if match.description_exact is not None:
        if match.description_exact.lower() != desc_lower:
            return False

    # Check description_contains (case-insensitive via lowercase comparison)
    if match.description_contains is not None:
        if match.description_contains.lower() not in desc_lower:
            return False

    # Check description_regex (already compiled with re.IGNORECASE)
    if match.description_regex is not None and match._regex_pattern is not None:
        if not match._regex_pattern.search(txn.description):
            return False

    # Check amount_min
    if match.amount_min is not None:
        if txn.amount < match.amount_min:
            return False

    # Check amount_max
    if match.amount_max is not None:
        if txn.amount > match.amount_max:
            return False

    # Check direction
    if match.direction is not None:
        if txn.direction != match.direction:
            return False

    # Check account_name
    if match.account_name is not None:
        if txn.account_name != match.account_name:
            return False

    return True


def find_matching_rule(txn: TransactionRaw, rules: list[EnrichmentRule]) -> EnrichmentRule | None:
    """
    Find the first rule that matches a transaction.

    Rules are checked in priority order (first match wins).

    Args:
        txn: Raw transaction to match.
        rules: List of rules to check (should be sorted by priority).

    Returns:
        The first matching rule, or None if no rules match.
    """
    for rule in rules:
        if matches_rule(txn, rule):
            return rule
    return None


# %% 6. Enrichment Creation ----------------------------------------------------------------------------------
def create_enrichment(
        txn: TransactionRaw,
        rule: EnrichmentRule | None,
        entity_lookup: dict[str, UUID] | None = None,
) -> Enrichment:
    """
    Create an Enrichment object for a transaction.

    Handles rule-based enrichment, default inference from direction, and special
    handling for internal transfers.

    Args:
        txn: Raw transaction to enrich.
        rule: Matched rule (or None for unmatched transactions).
        entity_lookup: Optional dict mapping entity keys to UUIDs.

    Returns:
        Enrichment object with proper account links and category.
    """
    entity_lookup = entity_lookup or {}

    if rule is not None:
        # Rule-based enrichment
        transaction_type = rule.enrich.type
        category = parse_category(rule.enrich.category, transaction_type)
        counterparty_id = entity_lookup.get(rule.enrich.counterparty) if rule.enrich.counterparty else None
        tags = rule.enrich.tags.copy()
        notes = rule.enrich.notes
        source = AnnotationSource.RULE
        applied_rule = rule.name

        # Set confidence based on whether it's a catch-all
        confidence = 0.0 if rule.name in CATCHALL_RULES else 1.0
    else:
        # No rule matched - infer type from direction
        if txn.direction == TransactionDirection.INFLOW:
            transaction_type = TransactionType.INCOME
            category = IncomeCategory.OTHER
        else:
            transaction_type = TransactionType.EXPENSE
            category = ExpenseCategory.OTHER

        counterparty_id = None
        tags = []
        notes = None
        source = AnnotationSource.RULE
        applied_rule = None
        confidence = 0.0

    # Handle internal transfers specially
    if txn.is_internal_transfer:
        transaction_type = TransactionType.TRANSFER
        # Only set category to OTHER if it wasn't set by a specific rule
        if category in (IncomeCategory.OTHER, ExpenseCategory.OTHER) or category is None:
            category = TransferCategory.OTHER

    # Track if type was explicitly set by a rule (vs inferred)
    type_from_rule = rule is not None and rule.enrich.type == transaction_type

    # Set account links based on transaction type and direction
    from_account_id: UUID | None = None
    to_account_id: UUID | None = None

    if transaction_type == TransactionType.INCOME:
        to_account_id = txn.account_id
    elif transaction_type == TransactionType.EXPENSE:
        from_account_id = txn.account_id
    elif transaction_type == TransactionType.TRANSFER:
        # For transfers, use the linked accounts
        if txn.direction == TransactionDirection.OUTFLOW:
            from_account_id = txn.account_id
            to_account_id = txn.transfer_counterpart_account_id
        else:
            from_account_id = txn.transfer_counterpart_account_id
            to_account_id = txn.account_id

        # Only downgrade if NOT explicitly set by a rule
        if not type_from_rule and from_account_id == to_account_id:
            # Can't create valid transfer, downgrade to expense/income
            if txn.direction == TransactionDirection.OUTFLOW:
                transaction_type = TransactionType.EXPENSE
                category = ExpenseCategory.OTHER
                to_account_id = None
            else:
                transaction_type = TransactionType.INCOME
                category = IncomeCategory.OTHER
                from_account_id = None

    return Enrichment(
        transaction_id=txn.id,
        transaction_type=transaction_type,
        category=category,
        counterparty_id=counterparty_id,
        from_account_id=from_account_id,
        to_account_id=to_account_id,
        tags=tags,
        notes=notes,
        source=source,
        applied_rule=applied_rule,
        confidence=confidence,
        is_reviewed=False,
    )


def create_enrichment_from_manual(txn: TransactionRaw, manual: dict) -> Enrichment:
    """
    Create an Enrichment object from manual enrichment data.

    Args:
        txn: Raw transaction being enriched.
        manual: Manual enrichment dict with fields like transaction_type, category, etc.

    Returns:
        Enrichment object with is_reviewed=True.
    """
    transaction_type = TransactionType(manual["transaction_type"])
    category = parse_category(manual.get("category"), transaction_type)

    counterparty_id = None
    if manual.get("counterparty_id"):
        try:
            counterparty_id = UUID(manual["counterparty_id"])
        except (ValueError, TypeError):
            counterparty_id = None

    # Use stored from/to account IDs if available, otherwise derive from type/direction
    from_account_id = manual.get("from_account_id")
    to_account_id = manual.get("to_account_id")

    # Convert string UUIDs to UUID objects
    if from_account_id and isinstance(from_account_id, str):
        try:
            from_account_id = UUID(from_account_id)
        except ValueError:
            from_account_id = None
    if to_account_id and isinstance(to_account_id, str):
        try:
            to_account_id = UUID(to_account_id)
        except ValueError:
            to_account_id = None

    # Fall back to deriving from type/direction if not stored
    if from_account_id is None and to_account_id is None:
        if transaction_type == TransactionType.INCOME:
            to_account_id = txn.account_id
        elif transaction_type == TransactionType.EXPENSE:
            from_account_id = txn.account_id
        elif transaction_type == TransactionType.TRANSFER:
            if txn.direction == TransactionDirection.OUTFLOW:
                from_account_id = txn.account_id
                to_account_id = txn.transfer_counterpart_account_id
            else:
                from_account_id = txn.transfer_counterpart_account_id
                to_account_id = txn.account_id

    return Enrichment(
        transaction_id=txn.id,
        transaction_type=transaction_type,
        category=category,
        counterparty_id=counterparty_id,
        from_account_id=from_account_id,
        to_account_id=to_account_id,
        tags=manual.get("tags", []),
        notes=manual.get("notes"),
        source=AnnotationSource.MANUAL,
        applied_rule=manual.get("applied_rule"),
        confidence=manual.get("confidence", 1.0),
        is_reviewed=True,
    )


# %% 7. Transaction Enrichment -------------------------------------------------------------------------------
def enrich_transaction(
        txn: TransactionRaw,
        rules: list[EnrichmentRule],
        entity_lookup: dict[str, UUID] | None = None,
        manual_enrichment: dict | None = None,
) -> Transaction:
    """
    Enrich a single raw transaction using rules or manual enrichment.

    Args:
        txn: Raw transaction to enrich.
        rules: List of enrichment rules.
        entity_lookup: Optional dict mapping entity keys to UUIDs.
        manual_enrichment: Optional manual enrichment data for this transaction.

    Returns:
        Transaction object with enrichment attached.
    """
    if manual_enrichment:
        enrichment = create_enrichment_from_manual(txn, manual_enrichment)
    else:
        rule = find_matching_rule(txn, rules)
        enrichment = create_enrichment(txn, rule, entity_lookup)

    return Transaction(
        transaction_raw=txn,
        enrichment=enrichment,
    )


def enrich_transactions(
        transactions: list[TransactionRaw],
        rules: list[EnrichmentRule],
        entity_lookup: dict[str, UUID] | None = None,
        manual_enrichments: dict[str, dict] | None = None,
) -> list[Transaction]:
    """
    Enrich multiple raw transactions using rules.

    Applies rules to each transaction, then propagates categories across linked
    transfer pairs for consistency.

    Args:
        transactions: List of raw transactions to enrich.
        rules: List of enrichment rules.
        entity_lookup: Optional dict mapping entity keys to UUIDs.
        manual_enrichments: Optional dict of manual enrichments keyed by fingerprint.

    Returns:
        List of Transaction objects with enrichment attached.
    """
    manual_enrichments = manual_enrichments or {}

    enriched = [
        enrich_transaction(txn, rules, entity_lookup, manual_enrichments.get(txn.fingerprint))
        for txn in transactions
    ]

    # Propagate transfer categorisation across linked pairs
    propagate_transfer_categories(enriched)

    return enriched


# %% 8. Transfer Propagation ---------------------------------------------------------------------------------
def propagate_transfer_categories(transactions: list[Transaction]) -> int:
    """
    Ensure linked transfer pairs have consistent categorisation.

    When two transactions are linked via transfer_link_id, this function ensures
    they both have type=TRANSFER and propagates the category from the more specific
    enrichment to the other.

    Priority for category selection:
        1. Non-OTHER transfer category
        2. Has a matched rule (higher confidence)
        3. Outflow side (sending money)

    Args:
        transactions: List of enriched transactions (modified in place).

    Returns:
        Number of transfer pairs where categories were propagated.
    """
    # Group transactions by transfer_link_id
    by_link_id: dict[UUID, list[Transaction]] = {}
    for txn in transactions:
        if txn.transfer_link_id is not None:
            by_link_id.setdefault(txn.transfer_link_id, []).append(txn)

    pairs_updated = 0

    for link_id, linked_txns in by_link_id.items():
        if len(linked_txns) != 2:
            continue

        txn_a, txn_b = linked_txns

        # Ensure both are marked as transfers
        if txn_a.enrichment and txn_a.enrichment.transaction_type != TransactionType.TRANSFER:
            updates: dict = {'transaction_type': TransactionType.TRANSFER}
            if not isinstance(txn_a.enrichment.category, TransferCategory):
                updates['category'] = TransferCategory.OTHER
            txn_a.enrichment = Enrichment.model_validate(
                txn_a.enrichment.model_dump() | updates
            )
        if txn_b.enrichment and txn_b.enrichment.transaction_type != TransactionType.TRANSFER:
            updates: dict = {'transaction_type': TransactionType.TRANSFER}
            if not isinstance(txn_b.enrichment.category, TransferCategory):
                updates['category'] = TransferCategory.OTHER
            txn_b.enrichment = Enrichment.model_validate(
                txn_b.enrichment.model_dump() | updates
            )

        if not txn_a.enrichment or not txn_b.enrichment:
            continue

        cat_a = txn_a.enrichment.category
        cat_b = txn_b.enrichment.category

        # Skip if both have the same category
        if cat_a == cat_b:
            continue

        # Determine which category to use
        def category_score(txn: Transaction) -> tuple:
            """Higher score = prefer this category."""
            enr = txn.enrichment
            is_other = enr.category is not None and enr.category.value == "other"
            has_rule = enr.applied_rule is not None
            is_outflow = txn.direction == TransactionDirection.OUTFLOW
            return (not is_other, has_rule, enr.confidence, is_outflow)

        score_a = category_score(txn_a)
        score_b = category_score(txn_b)

        # Propagate the category from the higher-scored transaction
        if score_a > score_b:
            source, target = txn_a, txn_b
        else:
            source, target = txn_b, txn_a

        # Only propagate if source has a specific category
        if source.enrichment.category is not None:
            target.enrichment = Enrichment.model_validate(
                target.enrichment.model_dump() | {'category': source.enrichment.category}
            )
            pairs_updated += 1

    return pairs_updated


# %% 9. Statistics -------------------------------------------------------------------------------------------
@dataclass
class EnrichmentStats:
    """
    Statistics about the enrichment process.

    Attributes:
        total: Total number of transactions processed.
        matched: Number matched by a non-catchall rule.
        unmatched: Number unmatched or matched by catchall only.
        by_rule: Count of transactions per rule name.
        by_type: Count of transactions per transaction type.
        by_category: Count of transactions per category.
        match_rate: Percentage of transactions matched (property).
    """

    total: int = 0
    matched: int = 0
    unmatched: int = 0
    by_rule: dict[str, int] = field(default_factory=dict)
    by_type: dict[str, int] = field(default_factory=dict)
    by_category: dict[str, int] = field(default_factory=dict)

    @property
    def match_rate(self) -> float:
        """Return percentage of transactions matched by a rule."""
        if self.total == 0:
            return 0.0
        return (self.matched / self.total) * 100


def calculate_enrichment_stats(transactions: list[Transaction]) -> EnrichmentStats:
    """
    Calculate statistics about enriched transactions.

    Args:
        transactions: List of enriched transactions.

    Returns:
        EnrichmentStats with counts and breakdowns.
    """
    stats = EnrichmentStats(total=len(transactions))

    for txn in transactions:
        if txn.enrichment is None:
            stats.unmatched += 1
            continue

        enrichment = txn.enrichment

        # Count matched vs unmatched (catch-all = unmatched for practical purposes)
        if enrichment.applied_rule and enrichment.applied_rule not in CATCHALL_RULES:
            stats.matched += 1
            stats.by_rule[enrichment.applied_rule] = stats.by_rule.get(enrichment.applied_rule, 0) + 1
        else:
            stats.unmatched += 1
            if enrichment.applied_rule:
                stats.by_rule[enrichment.applied_rule] = stats.by_rule.get(enrichment.applied_rule, 0) + 1

        # Count by type
        type_name = enrichment.transaction_type.value
        stats.by_type[type_name] = stats.by_type.get(type_name, 0) + 1

        # Count by category
        if enrichment.category:
            cat_name = enrichment.category.value
            stats.by_category[cat_name] = stats.by_category.get(cat_name, 0) + 1

    return stats