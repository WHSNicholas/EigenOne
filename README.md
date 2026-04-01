# Personal Finance

> A command-line tool that turns bank statement PDFs into proper financial reports.
> Balance sheets, income statements, investment tracking, and monthly budgets.
> **All your data stays local — nothing leaves your machine.**

<br>

You drop your bank statements into a folder, run a few commands, and get a clear picture of your net worth, where your money is going, and how your investments are performing.

<br>

## Table of Contents

- [How It Works](#how-it-works)
- [Installation](#installation)
- [Getting Started](#getting-started)
- [Command Reference](#command-reference)
  - [`pf status`](#pf-status) · [`pf import`](#pf-import) · [`pf enrich`](#pf-enrich) · [`pf journal`](#pf-journal) · [`pf report`](#pf-report) · [`pf budget`](#pf-budget) · [`pf web`](#pf-web) · [`pf setup`](#pf-setup)
- [Configuration](#configuration)
- [Data Files](#data-files)
- [Project Structure](#project-structure)
- [Accounting Concepts](#accounting-concepts)
- [Development](#development)

<br>

---

## How It Works

The system processes your financial data in five stages. You run them in order:

```
  ┌──────────────────────┐
  │  Bank Statements     │    PDF files from your bank
  │  (PDF)               │
  └─────────┬────────────┘
            │
  ┌─────────▼────────────┐
  │  1. pf import        │    Extract transactions from PDFs
  └─────────┬────────────┘
            │
  ┌─────────▼────────────┐
  │  2. pf enrich        │    Categorise each transaction
  └─────────┬────────────┘    (groceries, salary, rent, etc.)
            │
  ┌─────────▼────────────┐
  │  3. pf journal       │    Convert to double-entry
  └─────────┬────────────┘    accounting records
            │
       ┌────┴─────┐
       ▼          ▼
  ┌─────────┐ ┌─────────┐
  │ 4. pf   │ │ 5. pf   │    Financial reports
  │ report  │ │ budget  │    & budget tracking
  └─────────┘ └─────────┘
```

**Import** reads your bank statement PDFs and extracts every transaction — the date, amount, and description. It detects duplicates automatically so you can re-run it safely.

**Enrich** figures out what each transaction is. "WOOLWORTHS" becomes a grocery expense, "SALARY ACME" becomes salary income. It uses customisable rules — anything it can't match goes into a manual review queue.

**Journal** converts single-entry bank transactions into proper double-entry accounting. Every dollar that leaves one account enters another — this is what makes the balance sheet balance.

**Report** produces financial statements: a balance sheet (what you own and owe), an income statement (what you earned and spent), and an investment report (how your portfolio is doing).

**Budget** lets you plan monthly spending by category and tracks actuals against those targets.

<br>

---

## Installation

### Quick Setup (Recommended)

```bash
git clone https://github.com/yourusername/personal-finance.git
cd personal-finance
python -m venv .venv && source .venv/bin/activate
pip install -e ".[all]"
pf setup
source ~/.zshrc  # reload shell
```

`pf setup` installs system dependencies for PDF generation, configures direnv for project-local environment variables, and verifies everything works.

<details>
<summary><strong>Manual Installation</strong></summary>

<br>

#### 1. Clone the repository

```bash
git clone https://github.com/yourusername/personal-finance.git
cd personal-finance
```

#### 2. Install system dependencies (macOS)

PDF generation requires WeasyPrint, which needs system libraries:

```bash
brew install pango cairo gdk-pixbuf libffi gobject-introspection
```

#### 3. Set up project environment (recommended: direnv)

Use [direnv](https://direnv.net/) for project-specific environment variables:

```bash
brew install direnv

# Add to ~/.zshrc (one-time setup):
echo 'eval "$(direnv hook zsh)"' >> ~/.zshrc
source ~/.zshrc

# Allow the project's .envrc:
cd /path/to/personal-finance
direnv allow
```

This automatically sets the library path and activates the venv when you enter the project directory.

**Alternative** — run commands with the library path inline:
```bash
DYLD_LIBRARY_PATH=/opt/homebrew/lib pf report balance --pdf
```

#### 4. Create virtual environment

```bash
python -m venv .venv
source .venv/bin/activate
```

#### 5. Install Python dependencies

```bash
pip install -e .         # Core only
pip install -e ".[all]"  # Everything (recommended)
```

Optional groups: `dev` (testing/linting), `ml` (ML categorisation), `web` (dashboard), `reports` (PDF export), `prices` (live investment prices).

#### 6. Set up the CLI alias (if not using pip install)

```bash
# Add to your shell profile (.bashrc, .zshrc, etc.):
alias pf='python /path/to/personal-finance/src/scripts/pf.py'
```

#### 7. Verify installation

```bash
pf setup --check
pf status
```

</details>

<details>
<summary><strong>Troubleshooting</strong></summary>

<br>

#### WeasyPrint "cannot load library" error

If you see `OSError: cannot load library 'libpango-1.0-0'`:

1. Ensure Homebrew libraries are installed:
   ```bash
   brew install pango cairo gdk-pixbuf libffi gobject-introspection
   ```

2. Set up direnv (recommended):
   ```bash
   brew install direnv
   echo 'eval "$(direnv hook zsh)"' >> ~/.zshrc
   source ~/.zshrc
   direnv allow   # run from project directory
   ```

3. Or run commands with the path inline:
   ```bash
   DYLD_LIBRARY_PATH=/opt/homebrew/lib pf report balance --pdf
   ```

> **Note:** Avoid adding `DYLD_LIBRARY_PATH` globally to your shell profile — it can cause conflicts with other applications. Use direnv for project-specific environment variables.

</details>

<br>

---

## Getting Started

A step-by-step walkthrough from zero to your first financial reports.

### 1. Add your bank statements

Place your bank statement PDFs in the `statements/` folder using this naming format:

```
YYYY-MM_account-key.pdf
```

```
statements/
  2025-01_everyday.pdf
  2025-01_growth_saver.pdf
  2025-02_everyday.pdf
  2025-02_growth_saver.pdf
```

> **Note:** The account key (e.g. `everyday`, `growth_saver`) must match a key defined in `src/config/accounts.yaml`.

### 2. Import

```bash
pf import
```

Reads every PDF in `statements/` and extracts the transactions. You'll see a summary of how many were found per account and period.

### 3. Enrich

```bash
pf enrich
```

Applies rules from `src/config/rules.yaml` to categorise each transaction. Unmatched transactions are added to a manual review queue:

```bash
pf enrich --manual
```

You'll be prompted to classify each one. Your choices are saved permanently.

### 4. Generate the journal

```bash
pf journal
```

Converts categorised transactions into double-entry journal records with proper debit and credit entries.

### 5. Generate reports

```bash
pf report balance              # Balance Sheet — what you own and owe
pf report income               # Income Statement — earnings and spending
pf report investments          # Investment Report — portfolio performance
```

> **Tip:** Add `--pdf` to any report command to export a formatted PDF.

### 6. Set up a budget (optional)

```bash
pf budget create               # Interactive — prompts for each category
pf budget                      # View budget vs actuals for current month
```

### Check your pipeline

At any point:

```bash
pf status
```

Shows the state of your data, enrichment coverage, and suggests what to do next.

<br>

---

## Command Reference

Every command is run as `pf <command>`. Global flags: `--quiet` / `-q` for minimal output, `--verbose` / `-v` for detailed output.

<br>

### `pf status`

Show pipeline health and data summary — file counts, enrichment coverage, account balances, and suggested next steps.

```bash
pf status
```

<br>

---

### `pf import`

Import transactions from bank statement PDFs in `statements/`.

```bash
pf import                      # Import new statements
pf import --reprocess          # Re-import everything from scratch
pf import --summary            # Show summary of imported transactions
pf import --balances           # Show current account balances
```

| Flag | Description |
|:-----|:------------|
| `--reprocess` | Re-import all statements, ignoring import history |
| `--summary` | Show summary of raw transactions |
| `--balances` | Show account balances from raw data |
| `--export FORMAT` | Export raw transactions (`csv`, `parquet`, or `dataframe`) |

<br>

---

### `pf enrich`

Categorise transactions using rules from `src/config/rules.yaml`.

```bash
pf enrich                      # Auto-categorise all transactions
pf enrich --manual             # Open the manual review queue
pf enrich --preview            # Preview without saving
pf enrich --stats              # Show categorisation statistics
pf enrich --unmatched          # List unmatched with suggestions
```

| Flag | Description |
|:-----|:------------|
| `--auto` | Run automatic enrichment only (no manual prompts) |
| `--manual` | Jump to manual review queue |
| `--preview` | Preview enrichment without saving |
| `--stats` | Show enrichment statistics |
| `--unmatched` | List unmatched transactions with suggestions |
| `--list` | List transactions pending manual review |
| `--rule NAME` | Process only transactions matching a specific rule (with `--manual`) |
| `--unmatched-only` | Process only unmatched transactions (with `--manual`) |

<br>

---

### `pf journal`

Generate double-entry journal entries and manage manual transactions (investments, loans, adjustments).

#### Generate journal entries

```bash
pf journal                     # Generate from all sources
pf journal generate            # Same as above
pf journal --bank-only         # Bank transactions only
pf journal --validate          # Validate journal entries
```

#### Record investment trades

<details>
<summary><code>pf journal add buy</code> — Purchase an investment</summary>

<br>

```bash
pf journal add buy -a equities -s VGS -u 10 -p 95.50 -f 5.00
pf journal add buy -a crypto -s BTC -u 0.01 -p 65000 --from-account anz_everyday
```

| Flag | Required | Description |
|:-----|:---------|:------------|
| `-a, --account` | Yes | Investment account key (e.g. `equities`, `crypto`) |
| `-s, --symbol` | Yes | Ticker symbol (e.g. `VGS`, `BTC`, `ETH`) |
| `-u, --units` | Yes | Number of units purchased |
| `-p, --price` | Yes | Price per unit |
| `-f, --fee` | No | Transaction fee (default: 0) |
| `--from-account` | No | Source bank account (default: `anz_everyday`) |
| `-d, --date` | No | Transaction date, YYYY-MM-DD (default: today) |
| `--name` | No | Investment name |
| `--asset-class` | No | `etf`, `stock`, `crypto`, `managed_fund` (default: `etf`) |
| `--market` | No | Market designation (default: `ASX`) |
| `--notes` | No | Additional notes |
| `-y, --yes` | No | Skip confirmation prompt |

</details>

<details>
<summary><code>pf journal add sell</code> — Sell an investment</summary>

<br>

```bash
pf journal add sell -a equities -s VGS -u 5 -p 100.00 -f 5.00
```

Same flags as `buy`, except `--from-account` becomes `--to-account` (where sale proceeds go).

</details>

<details>
<summary><code>pf journal add dividend</code> — Record a dividend payment</summary>

<br>

```bash
pf journal add dividend -a equities -s VGS --amount 45.20
```

| Flag | Required | Description |
|:-----|:---------|:------------|
| `-a, --account` | Yes | Investment account |
| `-s, --symbol` | Yes | Ticker symbol |
| `--amount` | Yes | Dividend amount |
| `--to-account` | No | Destination account (default: `anz_everyday`) |
| `-d, --date` | No | Transaction date |
| `-y, --yes` | No | Skip confirmation |

</details>

<details>
<summary><code>pf journal add units</code> — Adjust unit count (e.g. staking rewards)</summary>

<br>

```bash
pf journal add units -a crypto -s SOL -u 105.5
```

| Flag | Required | Description |
|:-----|:---------|:------------|
| `-a, --account` | Yes | Investment account |
| `-s, --symbol` | Yes | Ticker symbol |
| `-u, --units` | Yes | New total unit count |
| `-d, --date` | No | Transaction date |
| `-y, --yes` | No | Skip confirmation |

</details>

#### Record capital contributions

<details>
<summary><code>pf journal add capital</code> — Capital contribution or bank-funded purchase</summary>

<br>

```bash
# Capital contribution (no source bank account)
pf journal add capital -a crypto -s BTC -u 0.5 -p 60000

# Purchase from bank account
pf journal add capital -a equities -s VGS -u 20 -p 95 --from anz_everyday -f 9.50

# Set total value instead of units x price
pf journal add capital -a superannuation --amount 1500
```

| Flag | Required | Description |
|:-----|:---------|:------------|
| `-a, --account` | Yes | Asset account (e.g. `crypto`, `equities`, `superannuation`) |
| `-s, --symbol` | No | Ticker symbol |
| `-u, --units` | No | Number of units |
| `-p, --price` | No | Price per unit (auto-fetched if omitted) |
| `--amount` | No | Total value (alternative to units x price) |
| `--from` | No | Omit or `capital` for capital contribution; bank account key for bank purchase |
| `-f, --fee` | No | Transaction fee (only with bank purchase) |
| `-d, --date` | No | Transaction date (default: today) |
| `--name` | No | Full investment name |
| `--asset-class` | No | `etf`, `stock`, `crypto`, `managed_fund` (default: `crypto`) |
| `--market` | No | Market code (default: `CRYPTO`) |
| `--description` | No | Custom description |
| `--holdings-only` | No | Only update holdings file, skip journal entry |
| `-y, --yes` | No | Skip confirmation |

</details>

#### Record superannuation

<details>
<summary><code>pf journal add super</code> — Superannuation contribution or earnings</summary>

<br>

```bash
pf journal add super --amount 645.09                   # Employer contribution
pf journal add super --balance 1722.06                  # Set total balance
pf journal add super --amount 21.47 --earnings          # Super earnings
```

| Flag | Required | Description |
|:-----|:---------|:------------|
| `-a, --account` | No | Super account (default: `superannuation`) |
| `--amount` | No | Contribution or earnings amount |
| `--balance` | No | Set total super balance (computes earnings from delta) |
| `--earnings` | No | Record as earnings instead of contribution |
| `-d, --date` | No | Transaction date |
| `--description` | No | Description (e.g. "Employer contribution Q1 2026") |
| `-y, --yes` | No | Skip confirmation |

</details>

#### Record loan transactions

<details>
<summary><code>pf journal add loan-payment</code> — Make a loan payment</summary>

<br>

```bash
pf journal add loan-payment -a student_loan --amount 500
```

| Flag | Required | Description |
|:-----|:---------|:------------|
| `-a, --account` | Yes | Loan account key |
| `--amount` | Yes | Payment amount |
| `--from-account` | No | Source account (default: `anz_everyday`) |
| `-d, --date` | No | Transaction date |
| `-y, --yes` | No | Skip confirmation |

</details>

<details>
<summary><code>pf journal add loan-adjust</code> — Adjust loan balance (e.g. indexation)</summary>

<br>

```bash
pf journal add loan-adjust -a student_loan --new-balance 25000 --reason "Indexation"
```

| Flag | Required | Description |
|:-----|:---------|:------------|
| `-a, --account` | Yes | Loan account key |
| `--new-balance` | Yes | New loan balance |
| `--previous-balance` | No | Previous balance (for comparison) |
| `--reason` | No | Reason for adjustment |
| `-d, --date` | No | Transaction date |
| `-y, --yes` | No | Skip confirmation |

</details>

#### Account adjustments

<details>
<summary><code>pf journal add adjust</code> / <code>opening-balance</code> — Correct or initialise an account balance</summary>

<br>

```bash
pf journal add adjust -a anz_everyday --balance 1500.00 --reason "Reconciliation"
pf journal add opening-balance -a anz_everyday --balance 5000.00 --date 2023-01-01
```

Both accept: `-a` (account, required), `--balance` (required), `--reason` / `--notes`, `-d` (date), `-y` (skip confirmation).

</details>

#### View and manage manual transactions

```bash
pf journal list                        # List all manual transactions
pf journal list -a crypto              # Filter by account
pf journal holdings                    # Show investment holdings
pf journal holdings -a equities        # Filter by account
pf journal delete --id abc123          # Delete by ID (or prefix)
pf journal delete --index 3            # Delete by index
```

#### Year-end close

```bash
pf journal close-year                  # Close previous year
pf journal close-year --year 2025      # Close specific year
```

| Flag | Description |
|:-----|:------------|
| `--year` | Year to close (default: previous year) |
| `-d, --date` | Closing date (default: Jan 1 of following year) |
| `--force` | Force close even if already closed |
| `-y, --yes` | Skip confirmation |

<br>

---

### `pf report`

Generate financial statements from your journal entries.

#### Balance Sheet

What you own (assets), what you owe (liabilities), and your net worth (equity) as of a specific date.

```bash
pf report balance                      # As of today
pf report balance --as-of 2025-12-31   # As of a specific date
pf report balance --pdf                # Export to PDF
pf report balance --validate           # Validate journal first
pf report balance --audit              # Include audit trail
```

| Flag | Description |
|:-----|:------------|
| `--as-of DATE` | As-of date, YYYY-MM-DD (default: today) |
| `--validate` | Validate journal entries before generating |
| `--audit` | Include audit trail in output |
| `--pdf` | Export to PDF |

#### Income Statement

Income earned and expenses incurred over a period.

```bash
pf report income                       # Current month
pf report income --monthly 2025-12     # Specific month
pf report income --yearly 2025         # Full year
pf report income --start 2025-01-01 --end 2025-06-30
pf report income --pdf                 # Export to PDF
```

| Flag | Description |
|:-----|:------------|
| `--monthly YYYY-MM` | Specific month |
| `--yearly YYYY` | Full year |
| `--start DATE` | Start date (YYYY-MM-DD) |
| `--end DATE` | End date (YYYY-MM-DD) |
| `--include-gifts` | Include gifts in operating income |
| `--validate` | Validate journal entries first |
| `--audit` | Include audit trail |
| `--pdf` | Export to PDF |

#### Investment Report

Portfolio holdings, market values, unrealised gains/losses, and returns. Fetches live prices when available.

```bash
pf report investments                  # As of today
pf report investments --as-of 2025-12-31
pf report investments --pdf            # Export to PDF
```

| Flag | Description |
|:-----|:------------|
| `--as-of DATE` | As-of date, YYYY-MM-DD (default: today) |
| `--pdf` | Export to PDF |

#### List generated statements

```bash
pf report list
```

<br>

---

### `pf budget`

Plan monthly budgets and track actual spending. Uses zero-based budgeting — every dollar of income is assigned to a category until the unallocated amount is zero.

#### View budget vs actuals

```bash
pf budget                              # Current month
pf budget --monthly 2025-12            # Specific month
```

#### Create a budget

```bash
pf budget create                       # Interactive — prompts for each category
pf budget create --defaults            # Use defaults from budgets.yaml
pf budget create --template conservative
pf budget create --copy-from 2025-12   # Copy from previous month
pf budget create --monthly 2026-04     # Create for a specific month
```

| Flag | Description |
|:-----|:------------|
| `--monthly YYYY-MM` | Target month (default: current month) |
| `--template NAME` | Template: `conservative`, `balanced`, `generous` |
| `--copy-from YYYY-MM` | Copy allocations from an existing budget |
| `--defaults` | Use default values from `budgets.yaml` (non-interactive) |

#### Edit allocations

```bash
pf budget set dining 500              # Set dining to $500
pf budget set dining 10%              # Set dining to 10% of income
pf budget set groceries 400 --monthly 2025-12
```

#### Add or remove categories

```bash
pf budget add vacation --type savings --amount 200
pf budget add gifts --type expense --amount 100
pf budget remove vacation
```

| Flag | Required | Description |
|:-----|:---------|:------------|
| `--type` | Yes | `expense`, `income`, or `savings` |
| `--amount` | No | Fixed dollar amount |
| `--pct` | No | Percentage of income |
| `--monthly YYYY-MM` | No | Target month |

#### Other budget commands

```bash
pf budget list                         # List all budgets
pf budget delete                       # Delete current month's budget
pf budget delete --monthly 2025-12     # Delete specific month
pf budget finalize                     # Lock current month's budget
pf budget export --pdf                 # Export to PDF
pf budget explain                      # Learn about zero-based budgeting
pf budget explain savings              # How savings tracking works
```

<br>

---

### `pf web`

Start the web dashboard for browsing transactions, viewing reports, and managing budgets in a browser.

```bash
pf web                                 # Start at http://localhost:8000
pf web --port 3000                     # Different port
pf web --reload                        # Auto-reload for development
```

| Flag | Description |
|:-----|:------------|
| `--host ADDR` | Host to bind to (default: `127.0.0.1`) |
| `--port PORT` | Port (default: `8000`) |
| `--reload` | Enable auto-reload for development |

<br>

---

### `pf setup`

Install system dependencies and configure the project environment.

```bash
pf setup                               # Full setup
pf setup --check                       # Check without installing
```

<br>

---

## Configuration

All configuration lives in `src/config/`. These files tell the system about your accounts, categorisation rules, and budget defaults.

### `accounts.yaml` — Chart of Accounts

Defines every financial account: bank accounts, investment accounts, loans, and equity accounts. The **account key** (e.g. `anz_everyday`) is what you use in CLI commands.

```yaml
assets:
  anz_everyday:
    name: "ANZ Plus - Everyday"
    type: asset
    sub_type: bank_transaction
    bank_details:
      bsb: "062000"
      account_number: "123456789"

  equities:
    name: "Stake - Equities"
    type: asset
    sub_type: investment

liabilities:
  student_loan:
    name: "HECS-HELP"
    type: liability
    sub_type: student_loan
```

### `rules.yaml` — Categorisation Rules

Defines how transactions are automatically categorised during enrichment. First matching rule wins.

```yaml
- name: "Woolworths Groceries"
  match:
    description_contains: "woolworths"
    direction: "outflow"
  enrich:
    type: "expense"
    category: "groceries"
    counterparty: "merchants.woolworths"

- name: "Salary"
  match:
    description_contains: "salary"
    direction: "inflow"
  enrich:
    type: "income"
    category: "salary"
    counterparty: "employers.acme"
```

### `entities.yaml` — Merchants & Counterparties

Maps merchant names (as they appear on bank statements) to canonical entities. Used by enrichment rules.

### `budgets.yaml` — Budget Templates & Defaults

Default budget amounts by category and named templates (`conservative`, `balanced`, `generous`) for `pf budget create`.

### `securities.yaml` — Investment Securities

Securities you track: ticker symbols, full names, asset classes, and market codes.

<br>

---

## Data Files

All data is stored locally as JSON files in the `data/` directory. Nothing is sent to any server.

| File | Description |
|:-----|:------------|
| `data/raw/transactions_raw.json` | Transactions extracted from bank statement PDFs |
| `data/enriched/transactions_enriched.json` | Transactions with categories, types, and counterparties |
| `data/enriched/journal_transactions.json` | Double-entry journal entries |
| `data/enriched/manual_transactions.json` | Manually recorded transactions (investments, adjustments) |
| `data/enriched/holdings.json` | Current investment holdings and cost basis |
| `data/budgets/budget_YYYY_MM.json` | Monthly budget files |
| `data/statements/` | Generated financial statement JSON outputs |
| `statements/` | Input bank statement PDFs (naming: `YYYY-MM_account-key.pdf`) |
| `reports/` | Exported PDF reports |

<br>

---

## Project Structure

<details>
<summary>Expand directory tree</summary>

<br>

```
personal-finance/
├── src/
│   ├── config/              # YAML configuration
│   │   ├── accounts.yaml    #   Chart of accounts
│   │   ├── rules.yaml       #   Categorisation rules
│   │   ├── entities.yaml    #   Merchants and counterparties
│   │   ├── budgets.yaml     #   Budget templates and defaults
│   │   ├── securities.yaml  #   Investment security definitions
│   │   └── loader.py        #   Configuration loading logic
│   │
│   ├── finance/
│   │   ├── models/          # Data models (Pydantic)
│   │   ├── services/        # Business logic
│   │   ├── importers/       # Bank statement parsers (PDF, CSV)
│   │   └── exporters/       # Report generators (PDF, JSON, Excel)
│   │
│   ├── scripts/             # CLI entry points
│   │   ├── pf.py            #   Main CLI dispatcher
│   │   ├── importer.py      #   pf import
│   │   ├── enrich.py        #   pf enrich
│   │   ├── journal.py       #   pf journal
│   │   ├── reports.py       #   pf report
│   │   └── budget.py        #   pf budget
│   │
│   ├── web/                 # FastAPI web dashboard
│   ├── utils/               # Shared utilities
│   └── tests/               # Test suite
│
├── data/                    # Local data storage (not committed to git)
├── statements/              # Input: bank statement PDFs
├── reports/                 # Output: exported PDF reports
└── pyproject.toml           # Project metadata and dependencies
```

</details>

<br>

---

## Accounting Concepts

A quick reference for the accounting terms used throughout the tool.

| Term | Meaning |
|:-----|:--------|
| **Double-entry bookkeeping** | Every transaction is recorded twice: once as a debit and once as a credit. Spending $50 on groceries means $50 leaves your bank account (credit) and $50 goes to the grocery expense account (debit). This ensures everything always balances. |
| **Debit & Credit** | These don't mean "bad" and "good." A debit increases asset and expense accounts; a credit increases liability, equity, and income accounts. The system handles this automatically. |
| **Assets** | Things you own or are owed: bank balances, investments, superannuation. |
| **Liabilities** | Things you owe: student loans (HECS-HELP), credit card balances, personal loans. |
| **Equity** | Assets minus liabilities — your net worth. Made up of *capital* (money put in, like gifts) and *retained earnings* (cumulative income minus expenses). |
| **Balance Sheet** | A snapshot of your financial position at a point in time. Shows assets, liabilities, and equity. Fundamental equation: Assets = Liabilities + Equity. |
| **Income Statement** | A summary of income and expenses over a period (e.g. a month). Bottom line = net income. |
| **Cost Basis** | What you originally paid for an investment, including fees. 10 shares at $95 + $10 fee = $960 cost basis. |
| **Unrealised Gains/Losses** | The difference between current market value and cost basis. "Unrealised" means you haven't sold — the gain/loss exists on paper only. Becomes "realised" when you sell. |
| **Zero-Based Budgeting** | Every dollar of expected income is assigned a job. Allocate across expenses and savings until the unallocated amount is zero. Each month starts fresh. |
| **Journal Entry** | A single accounting record capturing both sides of a transaction (debit and credit). The collection of all entries is your general ledger. |

<br>

---

## Development

**Requirements:** Python 3.11+ · macOS (Linux untested)

```bash
# Run tests
python -m pytest src/tests/

# Lint and format
ruff check src
ruff format src

# Type checking
mypy src
```

<br>

---

<sub>MIT License</sub>
