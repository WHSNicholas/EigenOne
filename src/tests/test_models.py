# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                                    Test Suite                                                        #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Comprehensive test suite for the personal finance system.

Run with: pytest src/tests/test_models.py -v
"""

import sys

from pathlib import Path

import pytest

# Ensure `src/` is on sys.path so `import finance...` works when running this file directly.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

 # Default config directory (repo-root/config). If YAML files live under src/config instead,
 # fall back automatically so the test suite works regardless of layout.
CONFIG_DIR = PROJECT_ROOT / "config"
if not (CONFIG_DIR / "entities.yaml").exists() or not (CONFIG_DIR / "accounts.yaml").exists():
    alt_dir = SRC_DIR / "config"
    if (alt_dir / "entities.yaml").exists() and (alt_dir / "accounts.yaml").exists():
        CONFIG_DIR = alt_dir


from datetime import date
from decimal import Decimal
from uuid import uuid4, UUID


# ============================================================================
# Test 1: Entity Model
# ============================================================================
def test_entity_model():
    from finance.models.entity import Entity, EntityType

    # 1.1: Create entity with all fields
    entity = Entity(
        key="woolworths",
        name="Woolworths",
        entity_type=EntityType.MERCHANT,
        aliases=["Woolies", "WW Metro"],
        notes="Australian supermarket chain",
    )
    assert entity.name == "Woolworths"
    assert entity.key == "woolworths"
    assert entity.entity_type == EntityType.MERCHANT
    assert entity.aliases == ["Woolies", "WW Metro"]
    assert entity.notes == "Australian supermarket chain"
    assert isinstance(entity.id, UUID)

    # 1.2: Entity with defaults
    simple_entity = Entity(key="test", name="Test Entity")
    assert simple_entity.entity_type == EntityType.OTHER
    assert simple_entity.aliases == []
    assert simple_entity.notes is None

    # 1.3: All entity types are constructable
    for etype in EntityType:
        e = Entity(key=f"test_{etype.value}", name=f"Test {etype.value}", entity_type=etype)
        assert e.entity_type == etype
        assert e.name == f"Test {etype.value}"

    # 1.4: Verify enum values
    assert EntityType.EMPLOYER.value == "employer"
    assert EntityType.MERCHANT.value == "merchant"
    assert EntityType.PERSON.value == "person"
    assert EntityType.INSTITUTION.value == "institution"
    assert EntityType.OTHER.value == "other"


# ============================================================================
# Test 2: Account Model
# ============================================================================
def test_account_model():
    from finance.models.account import Account, AccountType, AccountSubType, BankDetails, SubAccount

    owner_id = uuid4()
    institution_id = uuid4()

    # 2.1: Create full bank account
    account = Account(
        key="anz_everyday",
        name="ANZ Plus - Everyday",
        account_type=AccountType.ASSET,
        sub_type=AccountSubType.BANK_TRANSACTION,
        owner_ids=[owner_id],
        institution_id=institution_id,
        opening_balance=Decimal("1000.00"),
        opening_date=date(2023, 3, 18),
        bank_details=BankDetails(bsb="062000", account_number="123456789"),
    )
    assert account.name == "ANZ Plus - Everyday"
    assert account.key == "anz_everyday"
    assert account.account_type == AccountType.ASSET
    assert account.sub_type == AccountSubType.BANK_TRANSACTION
    assert account.owner_ids == [owner_id]
    assert account.institution_id == institution_id
    assert account.opening_balance == Decimal("1000.00")
    assert account.opening_date == date(2023, 3, 18)
    assert account.bank_details is not None
    assert account.bank_details.full_number == "062000-123456789"

    # 2.2: Account with subaccounts
    savings = Account(
        key="anz_savings",
        name="ANZ Savings",
        account_type=AccountType.ASSET,
        sub_type=AccountSubType.BANK_SAVINGS,
        owner_ids=[owner_id],
        subaccounts=[
            SubAccount(name="Emergency", target=Decimal("10000")),
            SubAccount(name="Holidays", target=Decimal("5000")),
        ],
    )
    assert len(savings.subaccounts) == 2
    assert savings.subaccounts[0].name == "Emergency"
    assert savings.subaccounts[0].target == Decimal("10000")
    assert savings.subaccounts[1].name == "Holidays"
    assert savings.subaccounts[1].target == Decimal("5000")

    # 2.3: Account with multiple owners
    owner2_id = uuid4()
    joint = Account(
        key="joint",
        name="Joint Account",
        account_type=AccountType.ASSET,
        sub_type=AccountSubType.BANK_TRANSACTION,
        owner_ids=[owner_id, owner2_id],
    )
    assert len(joint.owner_ids) == 2
    assert owner_id in joint.owner_ids
    assert owner2_id in joint.owner_ids

    # 2.4: Validation - account without owner must raise ValueError
    with pytest.raises(ValueError, match="at least one owner"):
        Account(
            key="no_owner",
            name="No Owner",
            account_type=AccountType.ASSET,
            sub_type=AccountSubType.BANK_TRANSACTION,
            owner_ids=[],
        )

    # 2.5: Validation - incompatible subtype must raise ValueError
    with pytest.raises(ValueError, match="not valid for account_type"):
        Account(
            key="bad",
            name="Bad",
            account_type=AccountType.ASSET,
            sub_type=AccountSubType.CREDIT_CARD,  # Credit card is LIABILITY, not ASSET
            owner_ids=[owner_id],
        )

    # 2.6: All valid type/subtype combinations
    valid_combos = [
        (AccountType.ASSET, AccountSubType.BANK_TRANSACTION),
        (AccountType.ASSET, AccountSubType.BANK_SAVINGS),
        (AccountType.ASSET, AccountSubType.INVESTMENT),
        (AccountType.LIABILITY, AccountSubType.CREDIT_CARD),
        (AccountType.LIABILITY, AccountSubType.STUDENT_LOAN),
        (AccountType.EQUITY, AccountSubType.CAPITAL),
        (AccountType.EQUITY, AccountSubType.RETAINED_EARNINGS),
    ]
    for atype, stype in valid_combos:
        a = Account(
            key=f"{atype.value}_{stype.value}",
            name=f"Test {stype.value}",
            account_type=atype,
            sub_type=stype,
            owner_ids=[owner_id],
        )
        assert a.account_type == atype
        assert a.sub_type == stype


# ============================================================================
# Test 3: Transaction Model
# ============================================================================
def test_transaction_model():
    from finance.models.transaction import (
        TransactionRaw, TransactionDirection, TransactionSource,
        Enrichment, Transaction, TransactionType,
        IncomeCategory, ExpenseCategory, TransferCategory, AnnotationSource
    )

    account_id = uuid4()

    # 3.1: Create TransactionRaw
    raw = TransactionRaw(
        date=date(2025, 1, 15),
        amount=Decimal("50.00"),
        direction=TransactionDirection.OUTFLOW,
        description="WOOLWORTHS SYDNEY",
        account_id=account_id,
    )
    assert raw.date == date(2025, 1, 15)
    assert raw.amount == Decimal("50.00")
    assert raw.direction == TransactionDirection.OUTFLOW
    assert raw.description == "WOOLWORTHS SYDNEY"
    assert raw.account_id == account_id
    assert raw.signed_amount == Decimal("-50.00")
    assert raw.is_internal_transfer is False
    assert isinstance(raw.fingerprint, str)
    assert len(raw.fingerprint) == 32

    # 3.2: Fingerprint determinism
    raw2 = TransactionRaw(
        date=date(2025, 1, 15),
        amount=Decimal("50.00"),
        direction=TransactionDirection.OUTFLOW,
        description="WOOLWORTHS SYDNEY",
        account_id=account_id,
    )
    assert raw.fingerprint == raw2.fingerprint, "Same inputs must produce the same fingerprint"

    # 3.3: Create Enrichment for expense
    counterparty_id = uuid4()
    enrichment = Enrichment(
        transaction_id=raw.id,
        description="Groceries at Woolworths",
        transaction_type=TransactionType.EXPENSE,
        category=ExpenseCategory.GROCERIES,
        from_account_id=account_id,
        counterparty_id=counterparty_id,
        tags=["weekly-shop"],
    )
    assert enrichment.category == ExpenseCategory.GROCERIES
    assert enrichment.transaction_type == TransactionType.EXPENSE
    assert enrichment.source == AnnotationSource.MANUAL
    assert enrichment.tags == ["weekly-shop"]
    assert enrichment.counterparty_id == counterparty_id

    # 3.4: Compose Transaction
    txn = Transaction(transaction_raw=raw, enrichment=enrichment)
    assert txn.date == date(2025, 1, 15)
    assert txn.amount == Decimal("50.00")
    assert txn.signed_amount == Decimal("-50.00")
    assert txn.category == ExpenseCategory.GROCERIES
    assert txn.is_enriched is True
    assert txn.is_categorized is True
    assert txn.description == "Groceries at Woolworths"
    assert txn.transaction_type == TransactionType.EXPENSE

    # 3.5: Transaction without enrichment
    raw3 = TransactionRaw(
        date=date(2025, 1, 16),
        amount=Decimal("100.00"),
        direction=TransactionDirection.INFLOW,
        description="UNKNOWN DEPOSIT",
        account_id=account_id,
    )
    txn_unenriched = Transaction(transaction_raw=raw3)
    assert txn_unenriched.description == "UNKNOWN DEPOSIT"  # falls back to raw
    assert txn_unenriched.category is None
    assert txn_unenriched.transaction_type is None
    assert txn_unenriched.is_enriched is False
    assert txn_unenriched.is_categorized is False

    # 3.6: Validation - wrong category type for transaction type
    with pytest.raises(ValueError, match="must use"):
        Enrichment(
            transaction_id=uuid4(),
            description="Test",
            transaction_type=TransactionType.EXPENSE,
            category=IncomeCategory.SALARY,  # Wrong! Expense needs ExpenseCategory
            from_account_id=uuid4(),
        )

    # 3.7: Validation - direction mismatch (inflow raw with expense enrichment)
    raw_inflow = TransactionRaw(
        date=date(2025, 1, 1),
        amount=Decimal("100.00"),
        direction=TransactionDirection.INFLOW,
        description="TEST",
        account_id=account_id,
    )
    with pytest.raises(ValueError, match="OUTFLOW"):
        Transaction(
            transaction_raw=raw_inflow,
            enrichment=Enrichment(
                transaction_id=raw_inflow.id,
                description="Test",
                transaction_type=TransactionType.EXPENSE,
                category=ExpenseCategory.OTHER,
                from_account_id=account_id,
            )
        )


# ============================================================================
# Test 4: Config Loader
# ============================================================================
def test_config_loader():
    from config.loader import load_config, generate_uuid

    # 4.1: Load full config
    config = load_config(CONFIG_DIR)
    assert len(config.entities) > 0, "Config must contain at least one entity"
    assert len(config.accounts) > 0, "Config must contain at least one account"
    assert len(config.accounts_by_bank_number) > 0, "Config must have at least one bank number mapping"

    # 4.2: Entity lookups
    nicholas = config.get_entity("james_smith")
    assert nicholas is not None, "Entity 'james_smith' must exist in config"
    assert nicholas.name is not None
    assert len(nicholas.aliases) > 0, "james_smith should have aliases"

    nicholas_by_id = config.get_entity_by_id(nicholas.id)
    assert nicholas_by_id is not None
    assert nicholas_by_id.name == nicholas.name
    assert nicholas_by_id.id == nicholas.id

    # 4.3: Account lookups
    everyday = config.get_account("anz_everyday")
    assert everyday is not None, "Account 'anz_everyday' must exist in config"
    assert everyday.bank_details is not None, "anz_everyday must have bank details"
    assert len(everyday.owner_ids) > 0, "anz_everyday must have at least one owner"

    everyday_by_bank = config.get_account_by_bank_number(everyday.bank_details.full_number)
    assert everyday_by_bank is not None
    assert everyday_by_bank.name == everyday.name
    assert everyday_by_bank.id == everyday.id

    # 4.4: UUID determinism
    uuid1 = generate_uuid("entity:james_smith")
    uuid2 = generate_uuid("entity:james_smith")
    assert uuid1 == uuid2, "Same input must produce the same UUID"
    assert uuid1 == nicholas.id, "Generated UUID must match loaded entity ID"

    # 4.5: All accounts have valid types
    for key, acct in config.accounts.items():
        assert acct.account_type is not None, f"Account {key} must have an account_type"
        assert acct.sub_type is not None, f"Account {key} must have a sub_type"


# ============================================================================
# Test 5: Ledger Service
# ============================================================================
def test_ledger_service():
    from config.loader import load_config
    from finance.models.transaction import (
        TransactionRaw, TransactionDirection, Enrichment, Transaction,
        TransactionType, IncomeCategory, ExpenseCategory, TransferCategory
    )
    from finance.services.ledger import (
        calculate_balance, calculate_all_balances,
        get_account_transactions, calculate_running_balance
    )

    # Load config
    config = load_config(CONFIG_DIR)
    everyday = config.get_account("anz_everyday")
    savings = config.get_account("anz_growth_saver")
    macquarie = config.get_entity("meridian_group")
    woolworths = config.get_entity("woolworths")

    # 5.1: Setup test transactions
    transactions = []

    # Transaction 1: Salary income
    raw1 = TransactionRaw(
        date=date(2025, 1, 1),
        amount=Decimal("5000.00"),
        direction=TransactionDirection.INFLOW,
        description="MERIDIAN GROUP SALARY",
        account_id=everyday.id,
    )
    enrich1 = Enrichment(
        transaction_id=raw1.id,
        description="January Salary",
        transaction_type=TransactionType.INCOME,
        category=IncomeCategory.SALARY,
        to_account_id=everyday.id,
        counterparty_id=macquarie.id,
    )
    transactions.append(Transaction(transaction_raw=raw1, enrichment=enrich1))

    # Transaction 2: Groceries expense
    raw2 = TransactionRaw(
        date=date(2025, 1, 5),
        amount=Decimal("150.00"),
        direction=TransactionDirection.OUTFLOW,
        description="WOOLWORTHS SYDNEY",
        account_id=everyday.id,
    )
    enrich2 = Enrichment(
        transaction_id=raw2.id,
        description="Weekly groceries",
        transaction_type=TransactionType.EXPENSE,
        category=ExpenseCategory.GROCERIES,
        from_account_id=everyday.id,
        counterparty_id=woolworths.id,
    )
    transactions.append(Transaction(transaction_raw=raw2, enrichment=enrich2))

    # Transaction 3 & 4: Internal transfer (both legs)
    transfer_link = uuid4()

    raw3 = TransactionRaw(
        date=date(2025, 1, 10),
        amount=Decimal("1000.00"),
        direction=TransactionDirection.OUTFLOW,
        description="TRANSFER TO 062000-987654321",
        account_id=everyday.id,
        transfer_link_id=transfer_link,
        transfer_counterpart_account_id=savings.id,
    )
    enrich3 = Enrichment(
        transaction_id=raw3.id,
        description="Transfer to emergency fund",
        transaction_type=TransactionType.TRANSFER,
        category=TransferCategory.SAVINGS_EMERGENCY,
        from_account_id=everyday.id,
        to_account_id=savings.id,
    )
    transactions.append(Transaction(transaction_raw=raw3, enrichment=enrich3))

    raw4 = TransactionRaw(
        date=date(2025, 1, 10),
        amount=Decimal("1000.00"),
        direction=TransactionDirection.INFLOW,
        description="TRANSFER FROM 062000-123456789",
        account_id=savings.id,
        transfer_link_id=transfer_link,
        transfer_counterpart_account_id=everyday.id,
    )
    enrich4 = Enrichment(
        transaction_id=raw4.id,
        description="Transfer from everyday",
        transaction_type=TransactionType.TRANSFER,
        category=TransferCategory.SAVINGS_EMERGENCY,
        from_account_id=everyday.id,
        to_account_id=savings.id,
    )
    transactions.append(Transaction(transaction_raw=raw4, enrichment=enrich4))

    assert len(transactions) == 4

    # 5.2: Calculate balance
    # Everyday: opening + 5000 - 150 - 1000
    # Savings:  opening + 1000
    everyday_balance = calculate_balance(everyday, transactions)
    savings_balance = calculate_balance(savings, transactions)

    expected_everyday = everyday.opening_balance + Decimal("5000.00") - Decimal("150.00") - Decimal("1000.00")
    expected_savings = savings.opening_balance + Decimal("1000.00")

    assert everyday_balance == expected_everyday, (
        f"Everyday balance: got {everyday_balance}, expected {expected_everyday}"
    )
    assert savings_balance == expected_savings, (
        f"Savings balance: got {savings_balance}, expected {expected_savings}"
    )

    # 5.3: Point-in-time balance (as of Jan 5, before the transfer)
    balance_jan5 = calculate_balance(everyday, transactions, as_of=date(2025, 1, 5))
    expected_jan5 = everyday.opening_balance + Decimal("5000.00") - Decimal("150.00")
    assert balance_jan5 == expected_jan5, (
        f"Everyday balance as of Jan 5: got {balance_jan5}, expected {expected_jan5}"
    )

    # 5.4: Calculate all balances
    all_balances = calculate_all_balances([everyday, savings], transactions)
    assert len(all_balances) == 2
    assert everyday.id in all_balances
    assert savings.id in all_balances
    assert all_balances[everyday.id] == everyday_balance
    assert all_balances[savings.id] == savings_balance

    # 5.5: Get account transactions
    everyday_txns = get_account_transactions(everyday, transactions)
    assert len(everyday_txns) == 3, f"Everyday should have 3 transactions, got {len(everyday_txns)}"

    savings_txns = get_account_transactions(savings, transactions)
    assert len(savings_txns) == 1, f"Savings should have 1 transaction, got {len(savings_txns)}"

    # 5.6: Running balance
    running = calculate_running_balance(everyday, transactions)
    assert len(running) == 3, f"Running balance should have 3 entries, got {len(running)}"
    assert running[-1][1] == everyday_balance, (
        f"Final running balance {running[-1][1]} should match calculated balance {everyday_balance}"
    )

    # Verify running balance progression
    # After salary: opening + 5000
    assert running[0][1] == everyday.opening_balance + Decimal("5000.00")
    # After groceries: opening + 5000 - 150
    assert running[1][1] == everyday.opening_balance + Decimal("5000.00") - Decimal("150.00")
    # After transfer: opening + 5000 - 150 - 1000
    assert running[2][1] == expected_everyday


# ============================================================================
# Test 6: Integration - Real-world scenario
# ============================================================================
def test_integration():
    from collections import defaultdict

    from config.loader import load_config
    from finance.models.transaction import (
        TransactionRaw, TransactionDirection, Enrichment, Transaction,
        TransactionType, IncomeCategory, ExpenseCategory
    )
    from finance.services.ledger import calculate_balance, calculate_running_balance

    config = load_config(CONFIG_DIR)

    everyday = config.get_account("anz_everyday")
    woolworths = config.get_entity("woolworths")
    macquarie = config.get_entity("meridian_group")

    assert everyday is not None
    assert woolworths is not None
    assert macquarie is not None

    # Simulate a month of transactions
    transactions = []

    # Helper to create expense
    def add_expense(txn_date, amount, desc, raw_desc, category, counterparty=None):
        raw = TransactionRaw(
            date=txn_date,
            amount=Decimal(str(amount)),
            direction=TransactionDirection.OUTFLOW,
            description=raw_desc,
            account_id=everyday.id,
        )
        enrich = Enrichment(
            transaction_id=raw.id,
            description=desc,
            transaction_type=TransactionType.EXPENSE,
            category=category,
            from_account_id=everyday.id,
            counterparty_id=counterparty.id if counterparty else None,
        )
        transactions.append(Transaction(transaction_raw=raw, enrichment=enrich))

    # Helper to create income
    def add_income(txn_date, amount, desc, raw_desc, category, counterparty=None):
        raw = TransactionRaw(
            date=txn_date,
            amount=Decimal(str(amount)),
            direction=TransactionDirection.INFLOW,
            description=raw_desc,
            account_id=everyday.id,
        )
        enrich = Enrichment(
            transaction_id=raw.id,
            description=desc,
            transaction_type=TransactionType.INCOME,
            category=category,
            to_account_id=everyday.id,
            counterparty_id=counterparty.id if counterparty else None,
        )
        transactions.append(Transaction(transaction_raw=raw, enrichment=enrich))

    # Add transactions
    add_income(date(2025, 1, 1), 5500, "Salary", "MERIDIAN GROUP", IncomeCategory.SALARY, macquarie)
    add_expense(date(2025, 1, 3), 120, "Weekly groceries", "WOOLWORTHS", ExpenseCategory.GROCERIES, woolworths)
    add_expense(date(2025, 1, 5), 45, "Dinner out", "UBER EATS", ExpenseCategory.DINING)
    add_expense(date(2025, 1, 7), 50, "Opal top-up", "TRANSPORT NSW", ExpenseCategory.TRANSPORT)
    add_expense(date(2025, 1, 10), 130, "Weekly groceries", "WOOLWORTHS", ExpenseCategory.GROCERIES, woolworths)
    add_expense(date(2025, 1, 12), 80, "Gym membership", "ANYTIME FITNESS", ExpenseCategory.HEALTH)
    add_income(date(2025, 1, 15), 5500, "Salary", "MERIDIAN GROUP", IncomeCategory.SALARY, macquarie)
    add_expense(date(2025, 1, 17), 125, "Weekly groceries", "WOOLWORTHS", ExpenseCategory.GROCERIES, woolworths)
    add_expense(date(2025, 1, 20), 200, "Shopping", "TARGET", ExpenseCategory.SHOPPING)
    add_expense(date(2025, 1, 24), 115, "Weekly groceries", "WOOLWORTHS", ExpenseCategory.GROCERIES, woolworths)
    add_expense(date(2025, 1, 28), 35, "Lunch", "MAMAK", ExpenseCategory.DINING)

    assert len(transactions) == 11

    # Calculate totals
    total_income = sum(t.amount for t in transactions if t.transaction_type == TransactionType.INCOME)
    total_expenses = sum(t.amount for t in transactions if t.transaction_type == TransactionType.EXPENSE)

    assert total_income == Decimal("11000"), f"Total income should be 11000, got {total_income}"
    assert total_expenses == Decimal("900"), f"Total expenses should be 900, got {total_expenses}"

    # 6.2: Spending by category
    by_category = defaultdict(Decimal)
    for t in transactions:
        if t.transaction_type == TransactionType.EXPENSE:
            by_category[t.category.value] += t.amount

    assert by_category["groceries"] == Decimal("490"), (
        f"Groceries total should be 490, got {by_category['groceries']}"
    )
    assert by_category["dining"] == Decimal("80"), (
        f"Dining total should be 80, got {by_category['dining']}"
    )
    assert by_category["transport"] == Decimal("50")
    assert by_category["health"] == Decimal("80")
    assert by_category["shopping"] == Decimal("200")

    # 6.3: Spending by counterparty
    by_counterparty = defaultdict(Decimal)
    for t in transactions:
        if t.transaction_type == TransactionType.EXPENSE and t.counterparty_id:
            entity = config.get_entity_by_id(t.counterparty_id)
            assert entity is not None, f"Counterparty entity with id {t.counterparty_id} must exist"
            by_counterparty[entity.name] += t.amount

    assert "Woolworths" in by_counterparty
    assert by_counterparty["Woolworths"] == Decimal("490")

    # 6.4: Running balance check
    running = calculate_running_balance(everyday, transactions)
    assert len(running) == 11, f"Running balance should have 11 entries, got {len(running)}"

    expected_final = everyday.opening_balance + total_income - total_expenses
    assert running[-1][1] == expected_final, (
        f"Final running balance {running[-1][1]} should equal "
        f"opening ({everyday.opening_balance}) + income ({total_income}) - expenses ({total_expenses}) = {expected_final}"
    )

    # Verify first entry is the first salary
    assert running[0][0].description == "Salary"
    assert running[0][1] == everyday.opening_balance + Decimal("5500")
