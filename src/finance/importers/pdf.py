# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                                   Importers - PDF                                                    #
# -------------------------------------------------------------------------------------------------------------------- #
"""
PDF statement importer for ANZ Plus bank statements.

This module provides tools for parsing ANZ Plus PDF bank statements and extracting transactions. It uses word-level
positioning via pdfplumber to reliably distinguish between Credit and Debit columns, rather than inferring direction
from balance changes.

Key Components
--------------
ANZPDFParser
    Parser for ANZ Plus PDF statements that extracts transactions using column positioning.
AccountRegistry
    Registry mapping bank account numbers (BSB-AccountNumber) to internal Account UUIDs.
TransferMatcher
    Links internal transfer pairs across multiple account statements.
normalize_description
    Normalises transaction descriptions for consistent rule matching.

Data Flow
---------
1. PDF is opened with pdfplumber
2. Account info (BSB, account number, closing balance) extracted from header
3. Each page is parsed for transactions using word positions
4. Descriptions are normalised (lowercase, card prefixes stripped)
5. Transactions converted to TransactionRaw objects with fingerprints
6. Duplicates filtered using existing_fingerprints set

Example
-------
    from finance.importers.pdf import import_anz_pdf, AccountRegistry, TransferMatcher

    # Simple import
    result = import_anz_pdf(
        pdf_path="statements/2025-01_everyday.pdf",
        account_id=everyday_account.id,
        account_name="ANZ Everyday",
    )

    # With transfer linking
    registry = AccountRegistry()
    registry.register('062000', '123456789', everyday_id, 'ANZ Everyday')
    registry.register('062000', '987654321', savings_id, 'ANZ Savings')

    matcher = TransferMatcher(registry)
    pairs_linked = matcher.link_transfers(all_transactions)
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pdfplumber

from finance.models.account import AccountRegistry
from finance.models.transaction import TransactionRaw, TransactionDirection, TransactionSource


# %% 2. Description Normalisation ----------------------------------------------------------------------------
# Patterns to remove from descriptions
_CARD_PREFIXES = [
    r"^visa debit purchase card \d+\s*",
    r"^funds transfer card \d+\s*",
    r"^eftpos\s+",
]
_CARD_PREFIX_PATTERN = re.compile("|".join(_CARD_PREFIXES), re.IGNORECASE)

# Statement artefacts to remove
_STATEMENT_ARTEFACTS = [
    "opening balance please check your statement carefully.",
    "opening balance",
]


def normalize_description(description: str) -> str:
    """
    Normalise a transaction description for consistent matching.

    Transforms:
        - Convert to lowercase
        - Remove statement artefacts ("opening balance please check your statement carefully.", etc.)
        - Strip card boilerplate prefixes ("VISA DEBIT PURCHASE CARD 8590", "FUNDS TRANSFER CARD 8590")
        - Collapse whitespace and strip

    Args:
        description: Raw description from bank statement.

    Returns:
        Normalised lowercase description suitable for rule matching.

    Examples:
        >>> normalize_description("VISA DEBIT PURCHASE CARD 8590 WOOLWORTHS SYDNEY")
        'woolworths sydney'
        >>> normalize_description("FUNDS TRANSFER CARD 8590 BEEM IT")
        'beem it'
        >>> normalize_description("TRANSFER TO 062000-987654321 #12345")
        'transfer to 062000-987654321 #12345'
    """
    # Lowercase
    desc = description.lower().strip()

    # Remove statement artefacts
    for artefact in _STATEMENT_ARTEFACTS:
        desc = desc.replace(artefact, "")

    # Remove card prefixes
    desc = _CARD_PREFIX_PATTERN.sub("", desc)

    # Collapse whitespace and strip
    desc = re.sub(r"\s+", " ", desc).strip()

    return desc




# %% 3. Parser -----------------------------------------------------------------------------------------------
@dataclass
class ANZImportResult:
    """
    Results from importing an ANZ PDF statement.

    Attributes:
        transactions: List of successfully parsed TransactionRaw objects.
        account_bsb: BSB number extracted from statement header.
        account_number: Account number extracted from statement header.
        closing_balance: Closing balance extracted from statement header.
        duplicates_skipped: Count of transactions skipped due to duplicate fingerprints.
        errors: List of error messages encountered during parsing.
    """

    transactions: list[TransactionRaw] = field(default_factory=list)
    account_bsb: str = ""
    account_number: str = ""
    closing_balance: Decimal | None = None
    duplicates_skipped: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def success_count(self) -> int:
        """Return the number of successfully imported transactions."""
        return len(self.transactions)

    def summary(self) -> str:
        """
        Generate a human-readable summary of the import results.

        Returns:
            Multi-line string with account info and counts.
        """
        return (
            f"Account: {self.account_bsb}-{self.account_number}\n"
            f"Transactions: {self.success_count}\n"
            f"Duplicates skipped: {self.duplicates_skipped}\n"
            f"Errors: {len(self.errors)}"
        )


class ANZPDFParser:
    """
    Parser for ANZ Plus PDF transaction lists.

    Uses word positions to directly read Credit vs Debit columns. This is more reliable than inferring
    transaction direction from balance changes, which can fail for statements with out-of-order
    transactions or missing balances.

    Column positions are based on ANZ Plus statement format as of December 2025.

    Attributes:
        CREDIT_X_MIN: Minimum x-coordinate for Credit column.
        CREDIT_X_MAX: Maximum x-coordinate for Credit column.
        DEBIT_X_MIN: Minimum x-coordinate for Debit column.
        DEBIT_X_MAX: Maximum x-coordinate for Debit column.
        BALANCE_X_MIN: Minimum x-coordinate for Balance column.
        DESCRIPTION_X_MAX: Maximum x-coordinate for description text.
        MONTHS: Mapping of month abbreviations to month numbers.
    """

    # Column boundaries (x-coordinates in PDF)
    # These are based on ANZ Plus statement format as of Dec 2025
    CREDIT_X_MIN = 320
    CREDIT_X_MAX = 400
    DEBIT_X_MIN = 400
    DEBIT_X_MAX = 510
    BALANCE_X_MIN = 510
    DESCRIPTION_X_MAX = 320

    MONTHS = {
        "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
        "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12
    }

    # BSB can be "062000" or "014 111", account can be "123456789" or "331 658 026"
    ACCOUNT_PATTERN = re.compile(r"(\d{3}\s*\d{3})\s+(\d{3}\s*\d{3}\s*\d{3})")
    EFFECTIVE_DATE_PATTERN = re.compile(r"(\d{2}/\d{2}/\d{4})")

    def parse(
            self,
            pdf_path: Path | str,
            account_id: UUID,
            account_name: str | None = None,
            year: int | None = None,
            existing_fingerprints: set[str] | None = None,
    ) -> ANZImportResult:
        """
        Parse an ANZ PDF statement and extract transactions.

        Args:
            pdf_path: Path to the PDF file.
            account_id: Internal UUID for the account this statement belongs to.
            account_name: Optional human-readable account name for the transactions.
            year: Statement year. If not provided, inferred from statement content.
            existing_fingerprints: Set of fingerprints to skip (for deduplication).

        Returns:
            ANZImportResult containing parsed transactions and metadata.

        Notes:
            - Transactions are deduplicated using fingerprints (hash of date, amount, description, account).
            - Multi-line descriptions are concatenated.
            - Effective dates (processing dates) are extracted when present.
        """
        pdf_path = Path(pdf_path)
        result = ANZImportResult()
        existing_fingerprints = existing_fingerprints or set()

        try:
            with pdfplumber.open(pdf_path) as pdf:
                # Extract account info from first page
                self._extract_account_info(pdf.pages[0], result)

                # Infer year if not provided
                if year is None:
                    year = self._infer_year(pdf.pages[0])

                # Parse transactions from all pages
                raw_txns = []
                for page in pdf.pages:
                    page_txns = self._parse_page(page, year)
                    raw_txns.extend(page_txns)

                # Convert to TransactionRaw and deduplicate
                for i, raw in enumerate(raw_txns):
                    try:
                        txn = self._to_transaction(raw, account_id, account_name, str(pdf_path), i)

                        if txn.fingerprint in existing_fingerprints:
                            result.duplicates_skipped += 1
                            continue

                        result.transactions.append(txn)
                        existing_fingerprints.add(txn.fingerprint)

                    except Exception as e:
                        result.errors.append(f"Row {i}: {e}")

        except Exception as e:
            result.errors.append(f"Failed to parse PDF: {e}")

        return result

    def _extract_account_info(self, page, result: ANZImportResult) -> None:
        """
        Extract BSB and account number from the statement header.

        Args:
            page: pdfplumber page object (first page of statement).
            result: ANZImportResult to populate with account info.
        """
        text = page.extract_text() or ""

        match = self.ACCOUNT_PATTERN.search(text)
        if match:
            result.account_bsb = match.group(1).replace(" ", "")
            result.account_number = match.group(2).replace(" ", "")

            # Extract opening/closing balance from the same line as account number
            # Format: "014 111 331 658 026 $0.00 $1,392.94"
            # Find where the match ends and look for the next two dollar amounts
            match_end = match.end()
            remaining_text = text[match_end:match_end + 100]  # Next 100 chars after account
            balances = re.findall(r"\$[\d,]+\.\d{2}", remaining_text)

            if len(balances) >= 2:
                # Opening balance is first, closing is second
                result.closing_balance = Decimal(balances[1].replace("$", "").replace(",", ""))
            elif len(balances) == 1:
                result.closing_balance = Decimal(balances[0].replace("$", "").replace(",", ""))

    def _infer_year(self, page) -> int:
        """
        Infer the statement year from page content.

        Args:
            page: pdfplumber page object.

        Returns:
            Year as integer. Defaults to current year if not found.
        """
        text = page.extract_text() or ""
        match = re.search(r"\b(202\d)\b", text)
        if match:
            return int(match.group(1))
        return datetime.now().year

    def _parse_page(self, page, year: int) -> list[dict]:
        """
        Parse transactions from a single page using word positions.

        Args:
            page: pdfplumber page object.
            year: Year to use for transaction dates.

        Returns:
            List of transaction dictionaries with keys: date, description, amount,
            balance, direction, effective_date, line_top.
        """
        words = page.extract_words()

        # Group words by line (using top position)
        lines = defaultdict(list)
        for w in words:
            line_key = round(w['top'], 0)
            lines[line_key].append(w)

        # Build list of (line_top, line_words) sorted by position
        sorted_lines = []
        for line_top in sorted(lines.keys()):
            line_words = sorted(lines[line_top], key=lambda w: w['x0'])
            sorted_lines.append((line_top, line_words))

        transactions = []
        i = 0

        while i < len(sorted_lines):
            line_top, line_words = sorted_lines[i]

            if len(line_words) < 3:
                i += 1
                continue

            first_word = line_words[0]['text']
            second_word = line_words[1]['text'] if len(line_words) > 1 else ""

            # Check for date pattern (DD Mon)
            if not (first_word.isdigit() and second_word in self.MONTHS):
                i += 1
                continue

            day = int(first_word)
            month = self.MONTHS[second_word]

            try:
                txn_date = date(year, month, day)
            except ValueError:
                i += 1
                continue

            # Extract amounts based on column position
            credit_amount = None
            debit_amount = None
            balance_amount = None
            description_parts = []

            for w in line_words[2:]:  # Skip date words
                text = w['text']
                x0 = w['x0']

                if text.startswith('$'):
                    amount = Decimal(text.replace('$', '').replace(',', ''))

                    if self.CREDIT_X_MIN <= x0 < self.CREDIT_X_MAX:
                        credit_amount = amount
                    elif self.DEBIT_X_MIN <= x0 < self.BALANCE_X_MIN:
                        debit_amount = amount
                    elif x0 >= self.BALANCE_X_MIN:
                        balance_amount = amount
                else:
                    # Part of description (left of amount columns)
                    if x0 < self.DESCRIPTION_X_MAX:
                        description_parts.append(text)

            # Determine direction from which column has the amount
            if credit_amount is not None:
                direction = TransactionDirection.INFLOW
                amount = credit_amount
            elif debit_amount is not None:
                direction = TransactionDirection.OUTFLOW
                amount = debit_amount
            else:
                i += 1
                continue  # Skip if no amount found

            # Now look ahead for continuation lines (description continuation and/or effective date)
            effective_date = None
            j = i + 1
            prev_line_top = line_top  # Track previous line for distance calculation

            while j < len(sorted_lines):
                next_line_top, next_line_words = sorted_lines[j]

                # Check if this line is close enough to be a continuation
                # Normal continuation lines are ~15 points apart; footers are ~50+ points away
                if next_line_top - prev_line_top > 35:
                    break

                if len(next_line_words) == 0:
                    j += 1
                    continue

                next_first = next_line_words[0]['text']

                # If this line starts with a date pattern, it's a new transaction
                if len(next_line_words) > 1:
                    next_second = next_line_words[1]['text']
                    if next_first.isdigit() and next_second in self.MONTHS:
                        break

                # Build the line text to check for patterns
                line_text = ' '.join(w['text'] for w in next_line_words)

                # Skip footer lines - don't continue past them
                if self._is_footer_line(line_text):
                    break  # Footer marks end of transaction content on this page

                # Check for "Effective Date DD/MM/YYYY" pattern
                eff_match = re.search(r'Effective\s+Date\s+(\d{2})/(\d{2})/(\d{4})', line_text)

                if eff_match:
                    eff_day, eff_month, eff_year = int(eff_match.group(1)), int(eff_match.group(2)), int(
                        eff_match.group(3))
                    try:
                        effective_date = date(eff_year, eff_month, eff_day)
                    except ValueError:
                        pass
                else:
                    # This is a description continuation line - add to description
                    # Only add words that are in the description column area
                    for w in next_line_words:
                        if w['x0'] < self.DESCRIPTION_X_MAX:
                            description_parts.append(w['text'])

                # Update prev_line_top for next iteration's distance check
                prev_line_top = next_line_top
                j += 1

            description = ' '.join(description_parts)

            # If no effective date found, use the transaction date
            if effective_date is None:
                effective_date = txn_date

            transactions.append({
                'date': txn_date,
                'description': description,
                'amount': amount,
                'balance': balance_amount,
                'direction': direction,
                'effective_date': effective_date,
                'line_top': sorted_lines[i][0],  # Original line top for reference
            })

            i = j  # Skip to after the continuation lines

        return transactions

    def _is_footer_line(self, line_text: str) -> bool:
        """
        Check if a line is a page footer that should be skipped.

        Args:
            line_text: Combined text of all words on the line.

        Returns:
            True if the line matches a footer pattern.
        """
        footer_patterns = [
            'Australia and New Zealand Banking Group',
            'ABN 11 005 357 522',
            'AFSL 234527',
            'Credit License',
            'Page',
            'ANZ Plus',
            'Account Statement',
        ]
        return any(pattern in line_text for pattern in footer_patterns)

    def _to_transaction(
            self,
            raw: dict,
            account_id: UUID,
            account_name: str | None,
            source_file: str,
            row_num: int,
    ) -> TransactionRaw:
        """
        Convert a parsed dictionary to a TransactionRaw object.

        Args:
            raw: Dictionary with keys: date, description, amount, balance, direction, effective_date.
            account_id: Internal UUID for the account.
            account_name: Human-readable account name.
            source_file: Path to the source PDF file.
            row_num: Row number within the PDF for error tracking.

        Returns:
            TransactionRaw object with normalised description.
        """
        # Normalise the description for consistent rule matching
        normalized_desc = normalize_description(raw['description'])

        return TransactionRaw(
            date=raw['date'],  # Statement date
            amount=raw['amount'],
            direction=raw['direction'],
            description=normalized_desc,
            account_id=account_id,
            account_name=account_name,
            statement_balance=raw['balance'],
            effective_date=raw.get('effective_date'),  # Processing date (may equal date)
            source=TransactionSource.BANK_STATEMENT,
            source_file=source_file,
            source_row=row_num,
        )


# %% 4. Transfer Matcher -------------------------------------------------------------------------------------
class TransferMatcher:
    """
    Matches internal transfers across multiple account statements.

    Internal transfers appear as two separate transactions: an outflow from one account and an inflow to another.
    This class links matching pairs by setting transfer_link_id on both transactions.

    Matching criteria:
        - Same reference number (extracted from description)
        - Same amount
        - Dates within tolerance (default 7 days)
        - Account cross-reference (outgoing target matches incoming account)

    Example:
        >>> matcher = TransferMatcher(registry)
        >>> pairs_linked = matcher.link_transfers(all_transactions)
        >>> print(f"Linked {pairs_linked} transfer pairs")
    """

    TRANSFER_PATTERN = re.compile(r"transfer\s+(from|to)\s+(\d{6}-\d+)\s+#(\d+)", re.IGNORECASE)

    def __init__(self, account_registry: AccountRegistry):
        """
        Initialise the transfer matcher.

        Args:
            account_registry: Registry of internal accounts for identifying transfer counterparties.
        """
        self.account_registry = account_registry

    def link_transfers(
            self,
            transactions: list[TransactionRaw],
            date_tolerance: int = 7,
    ) -> int:
        """
        Find and link internal transfer pairs.

        Modifies transactions in place, setting:
            - transfer_link_id: Shared UUID linking the pair
            - transfer_counterpart_account_id: UUID of the other account
            - transfer_counterpart_account_name: Name of the other account

        Args:
            transactions: List of transactions to process (modified in place).
            date_tolerance: Maximum days between matching transactions (default 7).

        Returns:
            Number of transfer pairs successfully linked.
        """
        outgoing = []
        incoming = []

        for txn in transactions:
            transfer_info = self._parse_transfer_info(txn.description)
            if not transfer_info:
                continue

            direction, other_account, reference = transfer_info

            if not self.account_registry.is_internal_account(other_account):
                continue

            if direction == "TO":
                outgoing.append((txn, other_account, reference))
            else:
                incoming.append((txn, other_account, reference))

        pairs_linked = 0
        matched_ids: set[UUID] = set()

        for out_txn, out_target, out_ref in outgoing:
            if out_txn.id in matched_ids:
                continue

            for in_txn, in_source, in_ref in incoming:
                if in_txn.id in matched_ids:
                    continue

                # Match by reference number, amount, and accounts
                if self._is_match(out_txn, out_target, out_ref, in_txn, in_source, in_ref, date_tolerance):
                    link_id = uuid4()

                    # Get account names from registry
                    out_account_info = self.account_registry.lookup_by_uuid(out_txn.account_id)
                    in_account_info = self.account_registry.lookup_by_uuid(in_txn.account_id)
                    out_account_name = out_account_info.name if out_account_info else None
                    in_account_name = in_account_info.name if in_account_info else None

                    # Link outgoing transaction
                    object.__setattr__(out_txn, 'transfer_link_id', link_id)
                    object.__setattr__(out_txn, 'transfer_counterpart_account_id', in_txn.account_id)
                    object.__setattr__(out_txn, 'transfer_counterpart_account_name', in_account_name)

                    # Link incoming transaction
                    object.__setattr__(in_txn, 'transfer_link_id', link_id)
                    object.__setattr__(in_txn, 'transfer_counterpart_account_id', out_txn.account_id)
                    object.__setattr__(in_txn, 'transfer_counterpart_account_name', out_account_name)

                    matched_ids.add(out_txn.id)
                    matched_ids.add(in_txn.id)
                    pairs_linked += 1
                    break

        return pairs_linked

    def _parse_transfer_info(self, description: str) -> tuple[str, str, str] | None:
        """
        Extract transfer direction, account, and reference from description.

        Args:
            description: Transaction description (normalised, lowercase).

        Returns:
            Tuple of (direction, account_number, reference) or None if not a transfer.
            Direction is "TO" or "FROM".
        """
        match = self.TRANSFER_PATTERN.search(description)
        if match:
            return match.group(1).upper(), match.group(2), match.group(3)
        return None

    def _is_match(
            self,
            out_txn: TransactionRaw,
            out_target: str,
            out_ref: str,
            in_txn: TransactionRaw,
            in_source: str,
            in_ref: str,
            date_tolerance: int,
    ) -> bool:
        """
        Check if two transactions are a matching transfer pair.

        Args:
            out_txn: Outgoing transaction.
            out_target: Target account number from outgoing description.
            out_ref: Reference number from outgoing description.
            in_txn: Incoming transaction.
            in_source: Source account number from incoming description.
            in_ref: Reference number from incoming description.
            date_tolerance: Maximum days between transactions.

        Returns:
            True if the transactions match as a transfer pair.
        """
        # Must have same reference number
        if out_ref != in_ref:
            return False

        # Must have same amount
        if out_txn.amount != in_txn.amount:
            return False

        # Check date is within tolerance
        date_diff = abs((out_txn.date - in_txn.date).days)
        if date_diff > date_tolerance:
            return False

        # Verify account cross-reference
        out_account_info = self.account_registry.lookup_by_uuid(out_txn.account_id)
        in_account_info = self.account_registry.lookup_by_uuid(in_txn.account_id)

        if not out_account_info or not in_account_info:
            return False

        if out_target != in_account_info.full_number:
            return False
        if in_source != out_account_info.full_number:
            return False

        return True


# %% 5. Convenience Function ---------------------------------------------------------------------------------
def import_anz_pdf(
        pdf_path: Path | str,
        account_id: UUID,
        account_name: str | None = None,
        year: int | None = None,
        existing_fingerprints: set[str] | None = None,
) -> ANZImportResult:
    """
    Import an ANZ PDF statement.

    Convenience function that creates an ANZPDFParser and calls parse().

    Args:
        pdf_path: Path to the PDF file.
        account_id: Internal UUID for the account.
        account_name: Optional human-readable account name.
        year: Statement year. If not provided, inferred from statement content.
        existing_fingerprints: Set of fingerprints to skip (for deduplication).

    Returns:
        ANZImportResult containing parsed transactions and metadata.

    Example:
        >>> result = import_anz_pdf("statements/2025-01_everyday.pdf", everyday_id)
        >>> print(f"Imported {result.success_count} transactions")
    """
    parser = ANZPDFParser()
    return parser.parse(pdf_path, account_id, account_name, year, existing_fingerprints)