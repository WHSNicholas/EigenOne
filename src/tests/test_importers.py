#!/usr/bin/env python3
# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                              Test Suite - PDF Importer                                               #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Test suite for the PDF importer module.

Run with: pytest src/tests/test_importers.py
"""

import sys
from pathlib import Path

# Ensure src/ is on sys.path so `finance` and `config` can be imported when running
# this file directly (e.g. `python src/tests/test_importers.py`).
SRC_DIR = Path(__file__).resolve().parents[1]  # .../src
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

PROJECT_ROOT = SRC_DIR.parent

import pytest
from datetime import date
from decimal import Decimal
from uuid import uuid4, UUID


def _default_config_dir() -> Path:
    """Return the most likely config directory containing entities.yaml and accounts.yaml."""
    candidates = [
        PROJECT_ROOT / "config",   # repo-root/config
        SRC_DIR / "config",        # repo-root/src/config
    ]
    for p in candidates:
        if (p / "entities.yaml").exists() and (p / "accounts.yaml").exists():
            return p
    # Fall back to repo-root/config to keep behaviour deterministic.
    return candidates[0]


# ============================================================================
# Test 1: AccountRegistry
# ============================================================================
def test_account_registry():
    from finance.models.account import AccountRegistry, AccountInfo

    # Basic registration and lookup
    registry = AccountRegistry()

    everyday_id = uuid4()
    savings_id = uuid4()

    registry.register('062000', '123456789', everyday_id, 'ANZ Everyday')
    registry.register('062000', '987654321', savings_id, 'ANZ Savings')

    info = registry.lookup('062000-123456789')
    assert info is not None, "Lookup should return account"
    assert info.name == 'ANZ Everyday', f"Name mismatch: {info.name}"
    assert info.account_id == everyday_id, "Account ID mismatch"

    # Lookup with spaces in account number
    info2 = registry.lookup('062000-123 456 789')
    assert info2 is not None, "Should handle spaces in account number"

    # Without dash - test current behaviour (may return None)
    info3 = registry.lookup('062000123456789')
    # Current implementation requires the dash format; just verify no crash
    assert info3 is None or info3.account_id == everyday_id

    # Lookup by UUID
    info_by_uuid = registry.lookup_by_uuid(everyday_id)
    assert info_by_uuid is not None, "UUID lookup should work"
    assert info_by_uuid.name == 'ANZ Everyday'

    # is_internal_account
    assert registry.is_internal_account('062000-123456789') is True
    assert registry.is_internal_account('062000-999999999') is False

    # get_account_id
    found_id = registry.get_account_id('062000-123456789')
    assert found_id == everyday_id

    missing_id = registry.get_account_id('000000-000000000')
    assert missing_id is None

    # AccountInfo properties
    info = AccountInfo(
        bsb='062000',
        account_number='123456789',
        account_id=everyday_id,
        name='Test Account'
    )
    assert info.full_number == '062000-123456789'


# ============================================================================
# Test 2: ANZImportResult
# ============================================================================
def test_import_result():
    try:
        from finance.importers.pdf import ANZImportResult
    except ModuleNotFoundError:
        from finance.importers.anz_pdf import ANZImportResult
    from finance.models.transaction import TransactionRaw, TransactionDirection

    # Empty result
    result = ANZImportResult()
    assert result.success_count == 0
    assert result.duplicates_skipped == 0
    assert len(result.errors) == 0

    # Populate with transactions
    result.account_bsb = '062000'
    result.account_number = '123456789'
    result.closing_balance = Decimal('1234.56')

    for i in range(5):
        txn = TransactionRaw(
            date=date(2025, 1, i + 1),
            amount=Decimal('100.00'),
            direction=TransactionDirection.OUTFLOW,
            description=f'Transaction {i + 1}',
            account_id=uuid4(),
        )
        result.transactions.append(txn)

    result.duplicates_skipped = 2
    result.errors.append("Test error")

    assert result.success_count == 5
    assert result.duplicates_skipped == 2
    assert len(result.errors) == 1

    # Summary
    summary = result.summary()
    assert '062000-123456789' in summary
    assert '5' in summary  # transaction count


# ============================================================================
# Test 3: TransferMatcher
# ============================================================================
def test_transfer_matcher():
    from finance.importers.pdf import AccountRegistry, TransferMatcher
    from finance.models.transaction import TransactionRaw, TransactionDirection

    # Setup registry with two accounts
    registry = AccountRegistry()
    everyday_id = uuid4()
    savings_id = uuid4()

    registry.register('062000', '123456789', everyday_id, 'ANZ Everyday')
    registry.register('062000', '987654321', savings_id, 'ANZ Savings')

    matcher = TransferMatcher(registry)

    # Parse transfer descriptions
    test_cases = [
        ("TRANSFER TO 062000-987654321 #12345", ("TO", "062000-987654321", "12345")),
        ("TRANSFER FROM 062000-123456789 #67890", ("FROM", "062000-123456789", "67890")),
        ("WOOLWORTHS SYDNEY", None),  # Not a transfer
        ("Transfer to 062000-987654321 #99999", ("TO", "062000-987654321", "99999")),  # Case insensitive
    ]

    for desc, expected in test_cases:
        result = matcher._parse_transfer_info(desc)
        if expected is None:
            assert result is None, f"Should return None for: {desc}"
        else:
            assert result is not None, f"Should parse: {desc}"
            assert result == expected, f"Mismatch for {desc}: got {result}"

    # Link matching transfer pairs
    txn_out = TransactionRaw(
        date=date(2025, 1, 10),
        amount=Decimal('500.00'),
        direction=TransactionDirection.OUTFLOW,
        description='TRANSFER TO 062000-987654321 #12345',
        account_id=everyday_id,
    )
    txn_in = TransactionRaw(
        date=date(2025, 1, 10),
        amount=Decimal('500.00'),
        direction=TransactionDirection.INFLOW,
        description='TRANSFER FROM 062000-123456789 #12345',
        account_id=savings_id,
    )
    txn_expense = TransactionRaw(
        date=date(2025, 1, 10),
        amount=Decimal('50.00'),
        direction=TransactionDirection.OUTFLOW,
        description='WOOLWORTHS SYDNEY',
        account_id=everyday_id,
    )
    transactions = [txn_out, txn_in, txn_expense]

    pairs_linked = matcher.link_transfers(transactions)

    assert pairs_linked == 1, f"Should link 1 pair, got {pairs_linked}"
    assert txn_out.transfer_link_id is not None, "Outgoing should have link ID"
    assert txn_in.transfer_link_id is not None, "Incoming should have link ID"
    assert txn_out.transfer_link_id == txn_in.transfer_link_id, "Link IDs should match"
    assert txn_out.transfer_counterpart_account_id == savings_id
    assert txn_in.transfer_counterpart_account_id == everyday_id
    assert txn_expense.transfer_link_id is None, "Non-transfer should not be linked"

    # Amount mismatch should not link
    txn_out2 = TransactionRaw(
        date=date(2025, 1, 15),
        amount=Decimal('500.00'),
        direction=TransactionDirection.OUTFLOW,
        description='TRANSFER TO 062000-987654321 #99999',
        account_id=everyday_id,
    )
    txn_in2 = TransactionRaw(
        date=date(2025, 1, 15),
        amount=Decimal('400.00'),  # Different amount!
        direction=TransactionDirection.INFLOW,
        description='TRANSFER FROM 062000-123456789 #99999',
        account_id=savings_id,
    )

    pairs_linked2 = matcher.link_transfers([txn_out2, txn_in2])
    assert pairs_linked2 == 0, "Should not link mismatched amounts"
    assert txn_out2.transfer_link_id is None

    # Date tolerance: 1 day difference should match with tolerance=1
    txn_out3 = TransactionRaw(
        date=date(2025, 1, 10),
        amount=Decimal('200.00'),
        direction=TransactionDirection.OUTFLOW,
        description='TRANSFER TO 062000-987654321 #88888',
        account_id=everyday_id,
    )
    txn_in3 = TransactionRaw(
        date=date(2025, 1, 11),  # Next day
        amount=Decimal('200.00'),
        direction=TransactionDirection.INFLOW,
        description='TRANSFER FROM 062000-123456789 #88888',
        account_id=savings_id,
    )

    pairs_linked3 = matcher.link_transfers([txn_out3, txn_in3], date_tolerance=1)
    assert pairs_linked3 == 1, "Should link with 1-day tolerance"

    # 0 tolerance with 1-day diff should not match
    txn_out4 = TransactionRaw(
        date=date(2025, 1, 10),
        amount=Decimal('200.00'),
        direction=TransactionDirection.OUTFLOW,
        description='TRANSFER TO 062000-987654321 #77777',
        account_id=everyday_id,
    )
    txn_in4 = TransactionRaw(
        date=date(2025, 1, 11),
        amount=Decimal('200.00'),
        direction=TransactionDirection.INFLOW,
        description='TRANSFER FROM 062000-123456789 #77777',
        account_id=savings_id,
    )

    pairs_linked4 = matcher.link_transfers([txn_out4, txn_in4], date_tolerance=0)
    assert pairs_linked4 == 0, "Should not link with 0 tolerance and 1-day diff"


# ============================================================================
# Test 4: ANZPDFParser structure
# ============================================================================
def test_parser_structure():
    try:
        from finance.importers.pdf import ANZPDFParser, ANZImportResult
    except ModuleNotFoundError:
        from finance.importers.anz_pdf import ANZPDFParser, ANZImportResult

    # Parser instantiation
    parser = ANZPDFParser()

    assert hasattr(parser, 'CREDIT_X_MIN')
    assert hasattr(parser, 'DEBIT_X_MIN')
    assert hasattr(parser, 'BALANCE_X_MIN')

    # Month mapping
    assert parser.MONTHS['Jan'] == 1
    assert parser.MONTHS['Dec'] == 12
    assert len(parser.MONTHS) == 12

    # Regex patterns - account pattern
    account_match = parser.ACCOUNT_PATTERN.search("BSB 062000 123 456 789")
    assert account_match is not None
    assert account_match.group(1) == '062000'

    # Regex patterns - effective date pattern
    date_match = parser.EFFECTIVE_DATE_PATTERN.search("Effective 15/01/2025")
    assert date_match is not None
    assert date_match.group(1) == '15/01/2025'

    # _to_transaction conversion
    from finance.models.transaction import TransactionDirection

    raw_dict = {
        'date': date(2025, 1, 15),
        'description': 'WOOLWORTHS SYDNEY',
        'amount': Decimal('123.45'),
        'balance': Decimal('5000.00'),
        'direction': TransactionDirection.OUTFLOW,
        'effective_date': None,
    }

    account_id = uuid4()
    txn = parser._to_transaction(raw_dict, account_id, 'Test Account', 'test.pdf', 0)

    assert txn.date == date(2025, 1, 15)
    assert txn.amount == Decimal('123.45')
    assert txn.direction == TransactionDirection.OUTFLOW
    assert txn.description == 'woolworths sydney'  # normalized to lowercase
    assert txn.account_id == account_id
    assert txn.statement_balance == Decimal('5000.00')
    assert txn.source_file == 'test.pdf'
    assert txn.source_row == 0

    # Effective date handling
    raw_dict_with_effective = {
        'date': date(2025, 1, 15),
        'description': 'PENDING TRANSACTION',
        'amount': Decimal('50.00'),
        'balance': None,
        'direction': TransactionDirection.OUTFLOW,
        'effective_date': date(2025, 1, 17),  # Different from transaction date
    }

    txn2 = parser._to_transaction(raw_dict_with_effective, account_id, 'Test Account', 'test.pdf', 1)
    assert txn2.date == date(2025, 1, 15), "Should use original statement date for date field"
    assert txn2.effective_date == date(2025, 1, 17), "Should store effective_date separately"


# ============================================================================
# Test 5: Integration with Config Loader
# ============================================================================
def test_integration_with_loader():
    from config.loader import load_config, build_account_registry
    from finance.importers.pdf import TransferMatcher
    from finance.models.transaction import TransactionRaw, TransactionDirection

    # Build registry from config
    config = load_config(_default_config_dir())
    registry = build_account_registry(config)

    # Verify accounts are registered
    everyday = config.get_account('anz_everyday')
    savings = config.get_account('anz_growth_saver')

    info_everyday = registry.lookup(everyday.bank_details.full_number)
    info_savings = registry.lookup(savings.bank_details.full_number)

    assert info_everyday is not None, "Everyday account should be in registry"
    assert info_savings is not None, "Savings account should be in registry"
    assert info_everyday.account_id == everyday.id
    assert info_savings.account_id == savings.id

    # Transfer matching with real account IDs
    matcher = TransferMatcher(registry)

    transactions = [
        TransactionRaw(
            date=date(2025, 1, 10),
            amount=Decimal('1000.00'),
            direction=TransactionDirection.OUTFLOW,
            description=f'TRANSFER TO {savings.bank_details.full_number} #12345',
            account_id=everyday.id,
        ),
        TransactionRaw(
            date=date(2025, 1, 10),
            amount=Decimal('1000.00'),
            direction=TransactionDirection.INFLOW,
            description=f'TRANSFER FROM {everyday.bank_details.full_number} #12345',
            account_id=savings.id,
        ),
    ]

    pairs = matcher.link_transfers(transactions)
    assert pairs == 1
    assert transactions[0].transfer_link_id == transactions[1].transfer_link_id
    assert transactions[0].transfer_counterpart_account_id == savings.id
    assert transactions[1].transfer_counterpart_account_id == everyday.id


# ============================================================================
# Test 6: import_anz_pdf function
# ============================================================================
def test_import_function():
    from finance.importers.pdf import import_anz_pdf, ANZImportResult
    import inspect

    # Function exists and has correct signature
    sig = inspect.signature(import_anz_pdf)
    params = list(sig.parameters.keys())

    assert 'pdf_path' in params
    assert 'account_id' in params
    assert 'year' in params
    assert 'existing_fingerprints' in params

    # Call with non-existent file should handle gracefully
    result = import_anz_pdf(
        pdf_path='/nonexistent/file.pdf',
        account_id=uuid4(),
    )

    assert isinstance(result, ANZImportResult)
    assert len(result.errors) > 0, "Should have error for missing file"
    assert result.success_count == 0