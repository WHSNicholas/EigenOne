# Personal Finance Project Specification

## Project Overview

A Python-based personal finance management system that tracks assets, liabilities, income, expenses, investments, and budgets. The system will eventually support web dashboards, PDF reports, and financial modeling.

---

## Phase Roadmap

### Phase 1: Core Engine (Excel → Python)
- Balance Sheet generation
- Income Statement generation
- Investment portfolio tracking
- Budget planning and tracking
- Bank statement import with ML categorization

### Phase 2: Reporting & Visualization
- Web dashboard (FastAPI + React/HTMX)
- PDF report generation
- Interactive charts

### Phase 3: Advanced Features
- Financial modeling (house purchase, retirement, etc.)
- Forecasting and projections
- Mobile app / PWA

---

## Project File Structure

```
personal_finance/
│
├── src/
│   └── finance/
│       ├── __init__.py
│       │
│       ├── models/                    # Pydantic domain models
│       │   ├── __init__.py
│       │   ├── account.py             # Account, AccountType
│       │   ├── transaction.py         # Transaction, TransactionType
│       │   ├── category.py            # Category hierarchy
│       │   ├── investment.py          # Holding, Trade, Asset types
│       │   ├── budget.py              # BudgetPlan, BudgetLine
│       │   └── statements.py          # BalanceSheet, IncomeStatement
│       │
│       ├── services/                  # Business logic layer
│       │   ├── __init__.py
│       │   ├── ledger.py              # Core transaction engine
│       │   ├── statement_generator.py # Generates financial statements
│       │   ├── investment_tracker.py  # Portfolio tracking & metrics
│       │   ├── budget_service.py      # Budget planning & variance
│       │   └── categorizer.py         # ML-based transaction categorization
│       │
│       ├── importers/                 # Data ingestion
│       │   ├── __init__.py
│       │   ├── base.py                # Abstract importer interface
│       │   ├── excel.py               # Your existing Excel import
│       │   ├── csv.py                 # Generic CSV (bank statements)
│       │   ├── commbank.py            # CommBank specific format
│       │   ├── up_bank.py             # Up Bank API (if applicable)
│       │   └── broker.py              # Brokerage statement import
│       │
│       ├── exporters/                 # Output generation
│       │   ├── __init__.py
│       │   ├── pdf.py                 # PDF report generation
│       │   ├── excel.py               # Excel export
│       │   └── json.py                # JSON/API export
│       │
│       ├── analysis/                  # Financial modeling
│       │   ├── __init__.py
│       │   ├── projections.py         # Cash flow projections
│       │   ├── mortgage.py            # House purchase modeling
│       │   └── scenarios.py           # What-if analysis
│       │
│       ├── storage/                   # Persistence layer
│       │   ├── __init__.py
│       │   ├── database.py            # SQLite/PostgreSQL connection
│       │   ├── repositories.py        # CRUD operations
│       │   └── migrations/            # Schema migrations
│       │       └── __init__.py
│       │
│       └── utils/                     # Shared utilities
│           ├── __init__.py
│           ├── dates.py               # Date/period helpers
│           ├── money.py               # Decimal handling, rounding
│           └── constants.py           # Enums, config values
│
├── web/                               # Phase 2: Web dashboard
│   ├── __init__.py
│   ├── app.py                         # FastAPI application
│   ├── routers/                       # API endpoints
│   │   ├── __init__.py
│   │   ├── statements.py
│   │   ├── investments.py
│   │   └── budgets.py
│   ├── templates/                     # Jinja2 templates (if using HTMX)
│   └── static/                        # CSS, JS assets
│
├── ml/                                # Machine learning models
│   ├── __init__.py
│   ├── categorizer/
│   │   ├── __init__.py
│   │   ├── model.py                   # Categorization model
│   │   ├── training.py                # Training pipeline
│   │   └── features.py                # Feature extraction
│   └── models/                        # Saved model files
│       └── .gitkeep
│
├── tests/
│   ├── __init__.py
│   ├── conftest.py                    # Pytest fixtures
│   ├── test_models/
│   ├── test_services/
│   ├── test_importers/
│   └── test_integration/
│
├── data/                              # Local data storage
│   ├── .gitkeep
│   ├── raw/                           # Original bank statements
│   ├── processed/                     # Cleaned data
│   └── exports/                       # Generated reports
│
├── notebooks/                         # Jupyter exploration
│   └── exploration.ipynb
│
├── config/
│   ├── settings.py                    # Application configuration
│   ├── accounts.yaml                  # Chart of accounts definition
│   └── categories.yaml                # Category definitions
│
├── scripts/
│   ├── init_db.py                     # Database initialization
│   ├── import_historical.py           # One-time historical import
│   └── train_categorizer.py           # Train ML model
│
├── pyproject.toml
├── README.md
├── .gitignore
└── .env.example
```

---

## Detailed File Specifications

### 1. Models Layer (`src/finance/models/`)

#### `account.py` - Account Definitions

```
Data Structures:
─────────────────
AccountType (Enum)
    - ASSET
    - LIABILITY
    - EQUITY
    - INCOME
    - EXPENSE

AccountSubType (Enum)
    - CASH
    - BANK_CHECKING
    - BANK_SAVINGS
    - INVESTMENT_BROKERAGE
    - INVESTMENT_CRYPTO
    - INVESTMENT_SUPER
    - DEBT_HECS
    - DEBT_PERSONAL
    - DEBT_CREDIT_CARD
    - EQUITY_CAPITAL
    - EQUITY_RETAINED_EARNINGS
    - INCOME_SALARY
    - INCOME_INVESTMENT
    - EXPENSE_FIXED
    - EXPENSE_VARIABLE

Account (Pydantic BaseModel)
    Fields:
        - id: str (UUID)
        - code: str (e.g., "1010" - hierarchical account code)
        - name: str (e.g., "CommBank Everyday")
        - account_type: AccountType
        - sub_type: AccountSubType
        - institution: str | None (e.g., "Commonwealth Bank")
        - is_active: bool
        - opening_balance: Decimal
        - opening_date: date
        - notes: str | None
    
    Properties:
        - is_debit_normal: bool (Assets/Expenses increase with debits)
        - statement_section: str (which statement this appears on)
```

#### `transaction.py` - Transaction Records

```
Data Structures:
─────────────────
TransactionType (Enum)
    - INCOME
    - EXPENSE
    - TRANSFER
    - INVESTMENT_BUY
    - INVESTMENT_SELL
    - INVESTMENT_DIVIDEND
    - ADJUSTMENT

TransactionStatus (Enum)
    - PENDING
    - CLEARED
    - RECONCILED

Transaction (Pydantic BaseModel)
    Fields:
        - id: str (UUID)
        - date: date
        - posted_date: date | None
        - description: str (original bank description)
        - memo: str | None (user notes)
        - amount: Decimal (always positive)
        - transaction_type: TransactionType
        - status: TransactionStatus
        - category_id: str | None
        - from_account_id: str | None
        - to_account_id: str | None
        - source_file: str | None (which import file)
        - source_row: int | None
        - is_recurring: bool
        - tags: list[str]
        - created_at: datetime
        - updated_at: datetime
    
    Validators:
        - validate_accounts(): ensure proper account assignment
        - validate_amount(): must be positive
    
    Properties:
        - is_expense: bool
        - is_income: bool
        - affects_cash: bool
```

#### `category.py` - Expense/Income Categories

```
Data Structures:
─────────────────
CategoryType (Enum)
    - INCOME
    - EXPENSE
    - TRANSFER
    - SAVINGS

Category (Pydantic BaseModel)
    Fields:
        - id: str
        - name: str (e.g., "Food & Drink")
        - code: str (e.g., "EXP-FOOD")
        - category_type: CategoryType
        - parent_id: str | None (for hierarchy)
        - icon: str | None (emoji or icon name)
        - color: str | None (hex color for UI)
        - is_essential: bool (needs vs wants)
        - budget_default: Decimal | None
        - keywords: list[str] (for ML matching)
    
    Properties:
        - full_path: str (e.g., "Expenses > Living > Food & Drink")
        - children: list[Category]

CategoryHierarchy (Pydantic BaseModel)
    - Your specific categories:
        INCOME:
            - Salary
            - Investment Income
            - Other Income
        
        EXPENSES:
            - Food & Drink (restaurants, takeaway, coffee)
            - Groceries (supermarket, butcher)
            - Transport (fuel, public transport, uber, rego, insurance)
            - Utilities (electricity, gas, water, internet, phone)
            - Health (gym, medical, pharmacy, insurance)
            - Dog (food, vet, supplies, insurance)
            - Girlfriend (gifts, dates, shared expenses)
            - Socials (events, drinks, activities with friends)
            - Shopping (clothes, electronics, household)
            - Holidays (flights, accommodation, activities)
            - Blessing Fund (giving, charity, family support)
        
        SAVINGS:
            - Emergency Fund
            - Investment Contribution
            - House Deposit
```

#### `investment.py` - Investment Portfolio

```
Data Structures:
─────────────────
AssetClass (Enum)
    - EQUITY_AU
    - EQUITY_US
    - EQUITY_INTL
    - ETF
    - CRYPTO
    - BOND
    - CASH
    - PROPERTY
    - SUPERANNUATION

Exchange (Enum)
    - ASX
    - NYSE
    - NASDAQ
    - CRYPTO

Security (Pydantic BaseModel)
    Fields:
        - id: str
        - ticker: str (e.g., "VAS.AX", "BTC")
        - name: str (e.g., "Vanguard Australian Shares ETF")
        - asset_class: AssetClass
        - exchange: Exchange | None
        - currency: str (AUD, USD)
        - is_active: bool

Holding (Pydantic BaseModel)
    Fields:
        - id: str
        - security_id: str
        - account_id: str (which brokerage account)
        - units: Decimal
        - average_cost: Decimal (per unit, in local currency)
        - total_cost_base: Decimal
        - total_fees_paid: Decimal
    
    Properties (computed with current price):
        - current_price: Decimal (fetched)
        - market_value: Decimal
        - unrealized_gain: Decimal
        - unrealized_gain_pct: Decimal
        - total_return: Decimal (including dividends)

Trade (Pydantic BaseModel)
    Fields:
        - id: str
        - security_id: str
        - account_id: str
        - trade_date: date
        - settlement_date: date
        - trade_type: Literal["BUY", "SELL"]
        - units: Decimal
        - price_per_unit: Decimal
        - gross_amount: Decimal
        - fees: Decimal
        - tax_amount: Decimal
        - net_amount: Decimal
        - notes: str | None

Dividend (Pydantic BaseModel)
    Fields:
        - id: str
        - security_id: str
        - ex_date: date
        - payment_date: date
        - amount_per_unit: Decimal
        - franking_pct: Decimal (Australian specific)
        - total_amount: Decimal
        - drp_units: Decimal | None (if dividend reinvestment)

PortfolioSnapshot (Pydantic BaseModel)
    "Point-in-time view of portfolio for a given month"
    Fields:
        - as_of_date: date
        - holdings: list[HoldingSnapshot]
        - total_market_value: Decimal
        - total_cost_base: Decimal
        - total_unrealized_gain: Decimal
        - period_contributions: Decimal (new capital in period)
        - period_withdrawals: Decimal
        - period_income: Decimal (dividends)
        - period_gain: Decimal (change in value - contributions + withdrawals)
        - period_return_pct: Decimal (time-weighted or money-weighted)
        - ytd_return_pct: Decimal
        - inception_return_pct: Decimal

HoldingSnapshot (Pydantic BaseModel)
    Fields:
        - security_id: str
        - units: Decimal
        - cost_base: Decimal
        - market_value: Decimal
        - weight_pct: Decimal (% of portfolio)
        - period_gain: Decimal
        - period_return_pct: Decimal
```

#### `budget.py` - Budget Planning & Tracking

```
Data Structures:
─────────────────
BudgetPeriod (Enum)
    - WEEKLY
    - FORTNIGHTLY
    - MONTHLY
    - QUARTERLY
    - YEARLY

BudgetPlan (Pydantic BaseModel)
    "A budget template for a period"
    Fields:
        - id: str
        - name: str (e.g., "2024 Monthly Budget")
        - period_type: BudgetPeriod
        - start_date: date
        - end_date: date | None
        - expected_income: Decimal
        - lines: list[BudgetLine]
        - is_active: bool
    
    Properties:
        - total_allocated: Decimal
        - unallocated: Decimal (income - allocated)
        - savings_rate: Decimal

BudgetLine (Pydantic BaseModel)
    Fields:
        - category_id: str
        - budgeted_amount: Decimal
        - is_fixed: bool (rent vs variable like food)
        - notes: str | None
        - priority: int (1-5, for when cutting back)

BudgetPeriodActual (Pydantic BaseModel)
    "Actual results for a specific period"
    Fields:
        - budget_plan_id: str
        - period_start: date
        - period_end: date
        - actual_income: Decimal
        - lines: list[BudgetLineActual]
    
    Properties:
        - total_spent: Decimal
        - total_saved: Decimal
        - income_variance: Decimal
        - savings_rate_actual: Decimal

BudgetLineActual (Pydantic BaseModel)
    Fields:
        - category_id: str
        - budgeted_amount: Decimal
        - actual_amount: Decimal
        - transaction_count: int
    
    Properties:
        - variance: Decimal (budgeted - actual)
        - variance_pct: Decimal
        - is_over_budget: bool
```

#### `statements.py` - Financial Statements

```
Data Structures:
─────────────────
BalanceSheet (Pydantic BaseModel)
    "Point-in-time financial position"
    Fields:
        - as_of_date: date
        - generated_at: datetime
        
        - assets: BalanceSheetSection
            - cash_and_bank: list[AccountBalance]
            - investments: list[AccountBalance]
            - other_assets: list[AccountBalance]
        
        - liabilities: BalanceSheetSection
            - hecs_debt: AccountBalance
            - personal_loans: list[AccountBalance]
            - credit_cards: list[AccountBalance]
            - other_liabilities: list[AccountBalance]
        
        - equity: BalanceSheetSection
            - opening_capital: Decimal
            - retained_earnings: Decimal
            - current_period_earnings: Decimal
    
    Properties:
        - total_assets: Decimal
        - total_liabilities: Decimal
        - net_worth: Decimal (total_assets - total_liabilities)
        - debt_to_asset_ratio: Decimal
        - liquid_assets: Decimal (cash + easily sellable investments)

AccountBalance (Pydantic BaseModel)
    Fields:
        - account_id: str
        - account_name: str
        - balance: Decimal
        - as_of_date: date

IncomeStatement (Pydantic BaseModel)
    "Performance over a period"
    Fields:
        - period_start: date
        - period_end: date
        - generated_at: datetime
        
        - income: IncomeSection
            - salary_gross: Decimal
            - salary_tax: Decimal
            - salary_super: Decimal
            - salary_net: Decimal
            - investment_income: Decimal
            - other_income: Decimal
        
        - expenses: ExpenseSection
            - by_category: dict[str, Decimal]  # category_id -> amount
            - fixed_total: Decimal
            - variable_total: Decimal
        
        - summary: StatementSummary
    
    Properties:
        - total_income: Decimal
        - total_expenses: Decimal
        - net_income: Decimal (income - expenses)
        - savings_rate: Decimal (net_income / total_income)
        - expense_breakdown_pct: dict[str, Decimal]

IncomeSection (Pydantic BaseModel)
    Fields:
        - gross_salary: Decimal
        - tax_withheld: Decimal
        - super_contribution: Decimal
        - net_salary: Decimal
        - investment_dividends: Decimal
        - investment_gains_realized: Decimal
        - interest_income: Decimal
        - other_income: Decimal
    
    Properties:
        - total_income: Decimal

ExpenseSection (Pydantic BaseModel)
    Fields:
        - categories: list[ExpenseCategoryTotal]
    
    Properties:
        - total: Decimal
        - essential_total: Decimal
        - discretionary_total: Decimal

ExpenseCategoryTotal (Pydantic BaseModel)
    Fields:
        - category_id: str
        - category_name: str
        - amount: Decimal
        - transaction_count: int
        - is_essential: bool
        - budget_amount: Decimal | None
        - variance: Decimal | None

CashFlowStatement (Pydantic BaseModel)
    "Cash movements for a period"
    Fields:
        - period_start: date
        - period_end: date
        
        - operating: CashFlowSection
            - income_received: Decimal
            - expenses_paid: Decimal
            - net_operating: Decimal
        
        - investing: CashFlowSection
            - investment_purchases: Decimal
            - investment_sales: Decimal
            - dividends_received: Decimal
            - net_investing: Decimal
        
        - financing: CashFlowSection
            - loan_repayments: Decimal
            - loan_drawdowns: Decimal
            - net_financing: Decimal
    
    Properties:
        - net_cash_change: Decimal
        - opening_cash: Decimal
        - closing_cash: Decimal
```

---

### 2. Services Layer (`src/finance/services/`)

#### `ledger.py` - Core Transaction Engine

```
Class: Ledger
─────────────
The central service that manages all transactions and account balances.

Methods:
    __init__(repository: TransactionRepository)
    
    # Transaction Management
    add_transaction(transaction: Transaction) -> Transaction
        "Add a new transaction, update account balances"
    
    bulk_import(transactions: list[Transaction]) -> ImportResult
        "Import multiple transactions, handle duplicates"
    
    update_transaction(id: str, updates: TransactionUpdate) -> Transaction
        "Modify existing transaction, recalculate balances"
    
    delete_transaction(id: str) -> None
        "Remove transaction, reverse balance impact"
    
    # Queries
    get_transactions(
        start_date: date | None,
        end_date: date | None,
        account_id: str | None,
        category_id: str | None,
        min_amount: Decimal | None,
        max_amount: Decimal | None,
        search_term: str | None
    ) -> list[Transaction]
        "Flexible transaction search"
    
    get_account_balance(account_id: str, as_of: date) -> Decimal
        "Calculate balance for account at point in time"
    
    get_account_transactions(account_id: str, period: DateRange) -> list[Transaction]
        "All transactions for an account in period"
    
    # Reconciliation
    reconcile_account(account_id: str, statement_balance: Decimal, as_of: date) -> ReconciliationResult
        "Compare calculated vs statement balance"
    
    find_duplicates(transaction: Transaction) -> list[Transaction]
        "Find potential duplicate transactions"
    
    # Categories
    recategorize(transaction_id: str, category_id: str) -> Transaction
        "Change category, useful for ML corrections"
    
    bulk_recategorize(transaction_ids: list[str], category_id: str) -> int
        "Batch category update"
```

#### `statement_generator.py` - Financial Statement Generation

```
Class: StatementGenerator
─────────────────────────
Generates financial statements from transaction data.

Methods:
    __init__(ledger: Ledger, account_repo: AccountRepository)
    
    # Balance Sheet
    generate_balance_sheet(as_of: date) -> BalanceSheet
        "Generate balance sheet as of specific date"
        Steps:
        1. Get all asset account balances
        2. Get all liability account balances
        3. Calculate retained earnings from cumulative income - expenses
        4. Validate assets = liabilities + equity
    
    # Income Statement
    generate_income_statement(start: date, end: date) -> IncomeStatement
        "Generate P&L for period"
        Steps:
        1. Sum all income transactions in period
        2. Sum all expense transactions by category
        3. Calculate net income
        4. Calculate ratios and metrics
    
    # Cash Flow
    generate_cash_flow(start: date, end: date) -> CashFlowStatement
        "Generate cash flow statement"
    
    # Comparisons
    compare_periods(
        current: DateRange,
        prior: DateRange
    ) -> PeriodComparison
        "Compare two periods (e.g., this month vs last month)"
    
    # Trends
    generate_monthly_trend(
        start: date,
        end: date,
        metrics: list[str]
    ) -> list[MonthlyMetrics]
        "Generate month-by-month trend data"
    
    # Formatting
    format_for_display(statement: BalanceSheet | IncomeStatement) -> FormattedStatement
        "Prepare statement for UI display"
    
    format_for_pdf(statement: BalanceSheet | IncomeStatement) -> PDFData
        "Prepare statement for PDF generation"
```

#### `investment_tracker.py` - Portfolio Management

```
Class: InvestmentTracker
────────────────────────
Tracks investment portfolio, calculates returns.

Methods:
    __init__(trade_repo: TradeRepository, price_service: PriceService)
    
    # Trade Management
    record_trade(trade: Trade) -> Trade
        "Record buy/sell, update holdings"
    
    record_dividend(dividend: Dividend) -> Dividend
        "Record dividend payment"
    
    # Holdings
    get_holdings(as_of: date | None = None) -> list[Holding]
        "Current or historical holdings"
    
    get_holding(security_id: str) -> Holding
        "Single holding details"
    
    # Valuation
    get_portfolio_value(as_of: date | None = None) -> PortfolioValuation
        "Total portfolio value with breakdown"
    
    refresh_prices() -> PriceRefreshResult
        "Fetch latest prices from APIs"
    
    # Performance
    calculate_returns(
        start: date,
        end: date,
        method: Literal["TWR", "MWR"] = "TWR"
    ) -> ReturnMetrics
        "Calculate time-weighted or money-weighted returns"
    
    get_period_summary(start: date, end: date) -> PeriodSummary
        "Summary for a period (matches your Excel columns)"
        Returns:
        - opening_balance
        - new_capital (contributions)
        - withdrawals
        - income (dividends)
        - gain/loss
        - closing_balance
        - return_pct
    
    # Analysis
    get_allocation() -> AllocationBreakdown
        "Asset class allocation percentages"
    
    get_concentration() -> list[ConcentrationRisk]
        "Holdings as % of portfolio, flag overweight"
    
    # History
    generate_monthly_snapshots(year: int) -> list[PortfolioSnapshot]
        "Month-end snapshots for a year"
    
    get_trade_history(
        security_id: str | None = None,
        start: date | None = None
    ) -> list[Trade]
        "Trade history with filters"
    
    # Tax
    calculate_cgt(financial_year: int) -> CGTReport
        "Capital gains tax calculation (Australian rules)"
```

#### `budget_service.py` - Budget Planning & Tracking

```
Class: BudgetService
────────────────────
Manages budget planning and variance tracking.

Methods:
    __init__(ledger: Ledger, budget_repo: BudgetRepository)
    
    # Planning
    create_budget(plan: BudgetPlan) -> BudgetPlan
        "Create new budget plan"
    
    update_budget(id: str, updates: BudgetPlanUpdate) -> BudgetPlan
        "Modify budget allocations"
    
    clone_budget(source_id: str, new_period: DateRange) -> BudgetPlan
        "Copy budget to new period"
    
    # Suggestions
    suggest_budget(based_on_months: int = 3) -> BudgetSuggestion
        "Suggest budget based on historical spending"
        Uses average of last N months per category
    
    # Tracking
    get_period_actual(
        budget_id: str,
        period_start: date,
        period_end: date
    ) -> BudgetPeriodActual
        "Calculate actual vs budget for period"
    
    get_current_period_status() -> BudgetStatus
        "Where are we this month? Quick overview"
    
    # Variance Analysis
    get_variance_report(
        budget_id: str,
        period: DateRange
    ) -> VarianceReport
        "Detailed budget vs actual comparison"
    
    get_category_trend(
        category_id: str,
        months: int = 12
    ) -> list[MonthlyAmount]
        "Spending trend for a category"
    
    # Alerts
    check_budget_alerts() -> list[BudgetAlert]
        "Categories approaching or over budget"
    
    get_projected_month_end(as_of: date) -> MonthProjection
        "Based on current pace, project month-end position"
    
    # Savings
    calculate_savings_rate(period: DateRange) -> SavingsMetrics
        "Actual savings rate for period"
    
    project_savings_goal(
        target: Decimal,
        monthly_contribution: Decimal
    ) -> SavingsProjection
        "When will I reach savings goal?"
```

#### `categorizer.py` - ML Transaction Categorization

```
Class: TransactionCategorizer
─────────────────────────────
ML-powered automatic transaction categorization.

Methods:
    __init__(model_path: Path | None = None)
    
    # Prediction
    predict(transaction: Transaction) -> CategoryPrediction
        "Predict category for single transaction"
        Returns:
        - category_id: str
        - confidence: float (0-1)
        - alternatives: list[tuple[str, float]]  # top 3
    
    predict_batch(transactions: list[Transaction]) -> list[CategoryPrediction]
        "Batch prediction for imports"
    
    # Training
    train(training_data: list[LabeledTransaction]) -> TrainingResult
        "Train/retrain model on labeled data"
    
    incremental_update(corrections: list[LabeledTransaction]) -> None
        "Update model with new corrections"
    
    # Feedback Loop
    record_correction(
        transaction_id: str,
        predicted: str,
        actual: str
    ) -> None
        "Record when user corrects a prediction"
    
    get_accuracy_metrics() -> AccuracyMetrics
        "How well is the model doing?"
    
    # Rules
    add_rule(pattern: str, category_id: str) -> Rule
        "Add explicit rule (e.g., 'WOOLWORTHS' -> Groceries)"
    
    get_rules() -> list[Rule]
        "List all manual rules"
    
    # Features
    extract_features(transaction: Transaction) -> dict[str, Any]
        "Extract ML features from transaction"
        Features:
        - description tokens (cleaned, lowercased)
        - amount range buckets
        - day of week
        - day of month
        - merchant name (extracted)
        - transaction type indicators

Feature Engineering Details:
    - Text features: TF-IDF on description
    - Amount: log-scaled, bucketed
    - Temporal: day of week, month, payday proximity
    - Merchant: regex extraction from description
    
Model Options:
    - Start simple: Scikit-learn (Naive Bayes, Random Forest)
    - Can upgrade to: sentence-transformers for better text understanding
```

---

### 3. Importers Layer (`src/finance/importers/`)

#### `base.py` - Importer Interface

```
Abstract Class: BaseImporter
────────────────────────────
Interface all importers must implement.

Abstract Methods:
    parse(file_path: Path) -> list[RawTransaction]
        "Parse file into raw transactions"
    
    validate(raw: RawTransaction) -> ValidationResult
        "Validate a raw transaction"
    
    transform(raw: RawTransaction) -> Transaction
        "Convert raw to domain Transaction"

Properties:
    - supported_extensions: list[str]
    - source_name: str
```

#### `csv.py` - Generic CSV Import

```
Class: CSVImporter(BaseImporter)
────────────────────────────────
Generic CSV importer with configurable column mapping.

Methods:
    __init__(column_mapping: ColumnMapping)
    
    detect_format(file_path: Path) -> ColumnMapping | None
        "Auto-detect column mapping from headers"
    
    parse(file_path: Path) -> list[RawTransaction]
    
    # Column mapping handles:
    - date column + format
    - description column
    - amount column (single or debit/credit split)
    - balance column (for validation)
    - reference/ID column
```

#### `commbank.py` - CommBank Specific

```
Class: CommBankImporter(CSVImporter)
────────────────────────────────────
Commonwealth Bank specific format handling.

Handles:
    - NetBank CSV export format
    - Transaction type parsing
    - Payee extraction from descriptions
    - BPAY reference parsing
```

---

### 4. Exporters Layer (`src/finance/exporters/`)

#### `pdf.py` - PDF Report Generation

```
Class: PDFExporter
──────────────────
Generates professional PDF reports.

Methods:
    __init__(template_dir: Path)
    
    generate_balance_sheet(
        statement: BalanceSheet,
        style: ReportStyle = "professional"
    ) -> bytes
        "Generate balance sheet PDF"
    
    generate_income_statement(
        statement: IncomeStatement,
        include_charts: bool = True
    ) -> bytes
        "Generate income statement PDF"
    
    generate_monthly_report(
        month: date,
        include_sections: list[str]
    ) -> bytes
        "Comprehensive monthly report"
        Sections:
        - Executive summary
        - Income statement
        - Balance sheet comparison
        - Budget variance
        - Investment performance
        - Cash flow
    
    generate_annual_report(year: int) -> bytes
        "Full year financial report"

Libraries to use:
    - reportlab or weasyprint for PDF generation
    - jinja2 for HTML templates (if using weasyprint)
    - matplotlib/plotly for charts embedded in PDF
```

---

### 5. Analysis Layer (`src/finance/analysis/`)

#### `mortgage.py` - House Purchase Modeling

```
Class: MortgageCalculator
─────────────────────────
Model house purchase scenarios.

Methods:
    calculate_borrowing_capacity(
        income: Decimal,
        expenses: Decimal,
        existing_debt: Decimal,
        interest_rate: Decimal
    ) -> BorrowingCapacity
        "How much can I borrow?"
    
    calculate_repayments(
        principal: Decimal,
        rate: Decimal,
        term_years: int,
        frequency: Literal["weekly", "fortnightly", "monthly"]
    ) -> RepaymentSchedule
    
    compare_scenarios(
        scenarios: list[MortgageScenario]
    ) -> ScenarioComparison
        "Compare different purchase/rate scenarios"
    
    calculate_stamp_duty(
        property_value: Decimal,
        state: str,
        first_home_buyer: bool
    ) -> Decimal
        "Australian stamp duty calculation"
    
    time_to_deposit(
        target: Decimal,
        current_savings: Decimal,
        monthly_savings: Decimal
    ) -> DepositProjection
        "When can I afford the deposit?"
```

#### `projections.py` - Financial Projections

```
Class: FinancialProjector
─────────────────────────
Project future financial position.

Methods:
    project_net_worth(
        years: int,
        assumptions: ProjectionAssumptions
    ) -> list[YearlyProjection]
        "Project net worth growth"
    
    project_fire_date(
        target_amount: Decimal,
        withdrawal_rate: Decimal
    ) -> FIREProjection
        "When can I retire?"
    
    sensitivity_analysis(
        base_projection: Projection,
        variables: list[str],
        ranges: list[tuple[Decimal, Decimal]]
    ) -> SensitivityResult
        "How do changes affect outcomes?"
```

---

### 6. Storage Layer (`src/finance/storage/`)

#### `database.py` - Database Connection

```
Functions:
──────────
get_engine(connection_string: str) -> Engine
    "Create SQLAlchemy engine"

get_session() -> Session
    "Get database session"

init_db() -> None
    "Initialize database schema"

Database choice:
    - SQLite for local/simple use
    - PostgreSQL for web deployment
```

#### `repositories.py` - Data Access

```
Classes:
────────
BaseRepository[T]
    Generic CRUD operations for any model.
    
    Methods:
        - get(id: str) -> T | None
        - get_all() -> list[T]
        - create(item: T) -> T
        - update(id: str, item: T) -> T
        - delete(id: str) -> bool
        - query(**filters) -> list[T]

TransactionRepository(BaseRepository[Transaction])
    Additional methods:
        - get_by_date_range(start: date, end: date) -> list[Transaction]
        - get_by_account(account_id: str) -> list[Transaction]
        - get_uncategorized() -> list[Transaction]
        - search(term: str) -> list[Transaction]

AccountRepository(BaseRepository[Account])
    Additional methods:
        - get_by_type(account_type: AccountType) -> list[Account]
        - get_active() -> list[Account]

TradeRepository(BaseRepository[Trade])
    Additional methods:
        - get_by_security(security_id: str) -> list[Trade]
        - get_by_date_range(start: date, end: date) -> list[Trade]

BudgetRepository(BaseRepository[BudgetPlan])
    Additional methods:
        - get_active_budget() -> BudgetPlan | None
        - get_for_period(start: date, end: date) -> list[BudgetPlan]
```

---

### 7. Configuration (`config/`)

#### `accounts.yaml` - Chart of Accounts

```yaml
accounts:
  assets:
    - code: "1000"
      name: "Cash & Bank"
      children:
        - code: "1010"
          name: "Wallet Cash"
          sub_type: CASH
        - code: "1020"
          name: "CommBank Everyday"
          sub_type: BANK_CHECKING
          institution: "Commonwealth Bank"
        - code: "1030"
          name: "Up Savings"
          sub_type: BANK_SAVINGS
          institution: "Up Bank"
    
    - code: "1100"
      name: "Investments"
      children:
        - code: "1110"
          name: "Stake Brokerage"
          sub_type: INVESTMENT_BROKERAGE
        - code: "1120"
          name: "Crypto Wallet"
          sub_type: INVESTMENT_CRYPTO
        - code: "1130"
          name: "Superannuation"
          sub_type: INVESTMENT_SUPER
  
  liabilities:
    - code: "2000"
      name: "Debts"
      children:
        - code: "2010"
          name: "HECS-HELP"
          sub_type: DEBT_HECS
        - code: "2020"
          name: "Personal Loan"
          sub_type: DEBT_PERSONAL
  
  equity:
    - code: "3000"
      name: "Capital"
      sub_type: EQUITY_CAPITAL
    - code: "3100"
      name: "Retained Earnings"
      sub_type: EQUITY_RETAINED_EARNINGS
```

#### `categories.yaml` - Expense Categories

```yaml
categories:
  income:
    - id: "INC-SALARY"
      name: "Salary"
      keywords: ["salary", "wages", "payroll"]
    
    - id: "INC-INVEST"
      name: "Investment Income"
      keywords: ["dividend", "distribution", "interest"]
  
  expenses:
    - id: "EXP-FOOD"
      name: "Food & Drink"
      is_essential: false
      keywords: ["restaurant", "cafe", "uber eats", "menulog", "bar"]
      children:
        - id: "EXP-FOOD-REST"
          name: "Restaurants"
        - id: "EXP-FOOD-COFFEE"
          name: "Coffee"
        - id: "EXP-FOOD-TAKEAWAY"
          name: "Takeaway"
    
    - id: "EXP-GROC"
      name: "Groceries"
      is_essential: true
      keywords: ["woolworths", "coles", "aldi", "iga"]
    
    - id: "EXP-TRANS"
      name: "Transport"
      is_essential: true
      keywords: ["fuel", "petrol", "uber", "opal", "rego"]
    
    - id: "EXP-UTIL"
      name: "Utilities"
      is_essential: true
      keywords: ["electricity", "gas", "water", "internet", "telstra"]
    
    - id: "EXP-HEALTH"
      name: "Health"
      is_essential: true
      keywords: ["pharmacy", "chemist", "doctor", "gym", "fitness"]
    
    - id: "EXP-DOG"
      name: "Dog"
      is_essential: true
      keywords: ["pet", "vet", "petbarn", "pet stock"]
    
    - id: "EXP-GF"
      name: "Girlfriend"
      is_essential: false
      keywords: []  # Manual categorization
    
    - id: "EXP-SOCIAL"
      name: "Socials"
      is_essential: false
      keywords: ["event", "ticket", "cinema"]
    
    - id: "EXP-SHOP"
      name: "Shopping"
      is_essential: false
      keywords: ["amazon", "ebay", "kmart", "target"]
    
    - id: "EXP-HOLIDAY"
      name: "Holidays"
      is_essential: false
      keywords: ["qantas", "airbnb", "booking.com", "hotel"]
    
    - id: "EXP-BLESS"
      name: "Blessing Fund"
      is_essential: false
      keywords: ["charity", "donation", "church"]
  
  savings:
    - id: "SAV-EMERG"
      name: "Emergency Fund"
    
    - id: "SAV-INVEST"
      name: "Investment Contribution"
    
    - id: "SAV-HOUSE"
      name: "House Deposit"
```

---

## Technology Stack Summary

| Component | Technology | Why |
|-----------|-----------|-----|
| Domain Models | Pydantic v2 | Validation, serialization, FastAPI-ready |
| Data Analysis | Pandas | Aggregations, time series, reporting |
| Database | SQLite → PostgreSQL | Start simple, scale later |
| ORM | SQLAlchemy 2.0 | Flexible, well-supported |
| ML Categorization | scikit-learn | Simple, sufficient for this use case |
| PDF Generation | WeasyPrint | HTML/CSS → PDF, flexible styling |
| Web Framework | FastAPI | Modern, async, automatic docs |
| Frontend (later) | HTMX + Tailwind or React | Progressive enhancement |
| Charts | Plotly | Interactive, works in web + PDF |
| Price Data | yfinance, CoinGecko API | Free, reliable |

---

## Recommended Implementation Order

### Phase 1A: Foundation (Week 1-2)
1. ✅ Project setup, pyproject.toml
2. ✅ Core models: Account, Transaction, Category
3. ✅ Storage layer: SQLite + repositories
4. ✅ Ledger service (basic CRUD)

### Phase 1B: Financial Statements (Week 3-4)
5. Balance Sheet generation
6. Income Statement generation
7. Excel importer (your existing data)
8. Basic CLI or notebook interface

### Phase 1C: Investments (Week 5-6)
9. Investment models: Security, Holding, Trade
10. Investment tracker service
11. Price fetching integration
12. Portfolio performance calculations

### Phase 1D: Budgeting (Week 7-8)
13. Budget models
14. Budget service
15. Bank statement importers
16. ML categorization (basic)

### Phase 2: Web Dashboard (Week 9-12)
17. FastAPI setup
18. API endpoints
19. Frontend (HTMX or React)
20. Charts and visualizations

### Phase 3: Advanced Features
21. PDF report generation
22. Financial modeling (mortgage calculator)
23. Projections and forecasting
24. Mobile optimization

---

## Key Design Decisions

1. **Use Decimal, not float** for all money values (precision matters)

2. **Double-entry bookkeeping** - Every transaction has a from and to account, maintains accounting equation

3. **Immutable transactions** - Don't modify, create reversals/adjustments instead

4. **Category hierarchy** - Parent/child categories for drill-down analysis

5. **Temporal queries** - Always support "as of date" for historical views

6. **Separation of concerns** - Models know nothing about storage, services orchestrate

7. **Event-driven updates** - When transaction added, fire events to update balances, budgets, etc.
