#!/usr/bin/env python3
# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                                    CLI Entry Point                                                   #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Unified command-line interface for personal finance management.

This script provides a single entry point for all finance operations:
importing bank statements, enriching transactions, generating journal entries,
and producing financial statements.

Usage
-----
    pf import                           Import bank statements from PDFs
    pf enrich                           Enrich transactions with categories
    pf journal                          Generate journal entries
    pf report balance                   Generate Balance Sheet
    pf report income                    Generate Income Statement
    pf status                           Show pipeline status

Data Pipeline
-------------
    1. pf import     PDF Statement  →  TransactionRaw
    2. pf enrich     TransactionRaw →  Transaction
    3. pf journal    Transaction    →  Journal Entry
    4. pf report     Journal Entry  →  Financial Statements

Installation
------------
    # Add to your shell profile (.bashrc, .zshrc, etc.):
    alias pf='python /path/to/personal-finance/src/scripts/pf.py'

    # Or create a symlink:
    ln -s /path/to/personal-finance/src/scripts/pf.py /usr/local/bin/pf
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

# Path configuration
SCRIPT_PATH = Path(__file__).resolve()
SCRIPTS_DIR = SCRIPT_PATH.parent
PROJECT_ROOT = SCRIPT_PATH.parents[2]
SRC_DIR = PROJECT_ROOT / "src"
sys.path.insert(0, str(SRC_DIR))

from utils.ui import Console, fmt_count, fmt_money, fmt_pct

# %% 2. Constants --------------------------------------------------------------------------------------------
DATA_DIR = PROJECT_ROOT / "data"
CONFIG_DIR = SRC_DIR / "config"

RAW_FILE = DATA_DIR / "raw" / "transactions_raw.json"
ENRICHED_FILE = DATA_DIR / "enriched" / "transactions_enriched.json"
JOURNAL_FILE = DATA_DIR / "enriched" / "journal_transactions.json"
MANUAL_FILE = DATA_DIR / "enriched" / "manual_transactions.json"
HOLDINGS_FILE = DATA_DIR / "enriched" / "holdings.json"
STATEMENTS_DIR = DATA_DIR / "statements"

# Console instance
console = Console()


# %% 3. Status Command ---------------------------------------------------------------------------------------
def get_file_info(path: Path) -> tuple[int | None, datetime | None]:
    """Get record count and modification time for a data file."""
    if not path.exists():
        return None, None

    mtime = datetime.fromtimestamp(path.stat().st_mtime)

    try:
        with open(path, "r") as f:
            data = json.load(f)

        if isinstance(data, list):
            count = len(data)
        elif isinstance(data, dict):
            # Handle various JSON structures
            if "transactions" in data:
                count = len(data["transactions"])
            elif "journal_transactions" in data:
                count = len(data["journal_transactions"])
            else:
                count = len(data)
        else:
            count = 1

        return count, mtime
    except (json.JSONDecodeError, KeyError):
        return None, mtime


def cmd_status() -> None:
    """Show pipeline status and data summary."""
    console.header("Personal Finance", "Pipeline Status")

    # Data Files
    console.tree_start("Data Files")
    console.blank()

    files = [
        ("Raw transactions:", RAW_FILE),
        ("Enriched transactions:", ENRICHED_FILE),
        ("Journal entries:", JOURNAL_FILE),
        ("Manual transactions:", MANUAL_FILE),
        ("Holdings:", HOLDINGS_FILE),
    ]

    for label, path in files:
        count, mtime = get_file_info(path)
        if count is not None:
            mtime_str = mtime.strftime("%Y-%m-%d") if mtime else "—"
            console.tree_item(f"{label:<25} {fmt_count(count):>8} records  (updated: {mtime_str})")
        else:
            console.tree_item(f"{label:<25} {'—':>8}          (not found)")

    console.tree_end()

    # Enrichment Status
    if ENRICHED_FILE.exists():
        console.tree_start("Enrichment Status")
        console.blank()

        try:
            with open(ENRICHED_FILE, "r") as f:
                enriched = json.load(f)

            total = len(enriched)
            matched = 0      # Auto-matched by rules
            reviewed = 0     # Unmatched but manually reviewed
            pending = 0      # Unmatched and not reviewed

            catchall_rules = {"Unknown Expense", "Unknown Income", None}

            for txn in enriched:
                enr = txn.get("enrichment", {})
                rule = enr.get("applied_rule")
                is_manual = enr.get("is_reviewed") and enr.get("source") == "manual"
                is_catchall = rule in catchall_rules

                if not is_catchall:
                    # Matched by a real rule
                    matched += 1
                elif is_manual:
                    # Unmatched but manually reviewed
                    reviewed += 1
                else:
                    # Unmatched and needs review
                    pending += 1

            match_rate = (matched / total) * 100 if total > 0 else 0
            auto_matched_rate = match_rate

            # Also count reviewed as "resolved" for display purposes
            resolved = matched + reviewed
            resolved_rate = (resolved / total) * 100 if total > 0 else 0

            console.tree_item(f"Auto-matched by rules: {fmt_count(matched):>8} ({fmt_pct(auto_matched_rate)})")
            console.tree_item(f"Manually categorized:  {fmt_count(reviewed):>8}")
            console.tree_item(f"Pending review:        {fmt_count(pending):>8}")
            if pending == 0:
                console.tree_item(f"✓ All transactions categorized")

        except (json.JSONDecodeError, KeyError):
            console.tree_item("⚠ Error reading enrichment data")

        console.tree_end()

    # Account Balances (from raw transactions)
    if RAW_FILE.exists():
        console.tree_start("Account Balances (from raw data)")
        console.blank()

        try:
            with open(RAW_FILE, "r") as f:
                raw_txns = json.load(f)

            balances: dict[str, Decimal] = {}
            account_names: dict[str, str] = {}

            for txn in raw_txns:
                account_id = txn.get("account_id", "unknown")
                account_name = txn.get("account_name", account_id[:8])
                amount = Decimal(str(txn.get("amount", 0)))
                direction = txn.get("direction", "outflow")

                if account_id not in balances:
                    balances[account_id] = Decimal("0")
                    account_names[account_id] = account_name

                if direction == "inflow":
                    balances[account_id] += amount
                else:
                    balances[account_id] -= amount

            total = Decimal("0")
            for account_id, balance in balances.items():
                name = account_names[account_id]
                console.tree_item(f"{name:<30} {fmt_money(balance):>15}")
                total += balance

            console.tree_item("─" * 45)
            console.tree_item(f"{'Total':<30} {fmt_money(total):>15}")

        except (json.JSONDecodeError, KeyError):
            console.tree_item("⚠ Error reading raw transactions")

        console.tree_end()

    # Next Steps
    console.tree_start("Next Steps")
    console.blank()

    if not RAW_FILE.exists():
        console.tree_item("○ Import bank statements → pf import")
    elif not ENRICHED_FILE.exists():
        console.tree_item("○ Enrich transactions → pf enrich")
    elif not JOURNAL_FILE.exists():
        console.tree_item("○ Generate journal entries → pf journal")
    else:
        # Check for pending enrichments
        pending_count = 0
        try:
            with open(ENRICHED_FILE, "r") as f:
                enriched = json.load(f)

            catchall_rules = {"Unknown Expense", "Unknown Income", None}
            for txn in enriched:
                enr = txn.get("enrichment", {})
                rule = enr.get("applied_rule")
                is_manual = enr.get("is_reviewed") and enr.get("source") == "manual"
                if rule in catchall_rules and not is_manual:
                    pending_count += 1

        except (json.JSONDecodeError, KeyError):
            pass

        if pending_count > 0:
            console.tree_item(f"○ {pending_count} transactions need review → pf enrich --manual")

        # Check for recent statements
        has_recent_balance = False
        has_recent_income = False
        today = datetime.now().date()

        if STATEMENTS_DIR.exists():
            for stmt_file in STATEMENTS_DIR.glob("balance_sheet_*.json"):
                # Check if generated within last 7 days
                mtime = datetime.fromtimestamp(stmt_file.stat().st_mtime).date()
                if (today - mtime).days <= 7:
                    has_recent_balance = True
                    break

            for stmt_file in STATEMENTS_DIR.glob("income_statement_*.json"):
                mtime = datetime.fromtimestamp(stmt_file.stat().st_mtime).date()
                if (today - mtime).days <= 7:
                    has_recent_income = True
                    break

        # Show status and available actions
        if pending_count == 0:
            console.tree_item("✓ All transactions categorized")

        if has_recent_balance:
            console.tree_item("✓ Balance Sheet generated recently")
        else:
            console.tree_item("○ Generate Balance Sheet → pf report balance")

        if has_recent_income:
            console.tree_item("✓ Income Statement generated recently")
        else:
            console.tree_item("○ Generate Income Statement → pf report income")

        # Show list command if statements exist
        if STATEMENTS_DIR.exists() and list(STATEMENTS_DIR.glob("*.json")):
            console.tree_item("ℹ View all statements → pf report list")

    console.tree_end()


# %% 4. Setup Command ----------------------------------------------------------------------------------------
def cmd_setup(args: list[str]) -> None:
    """Set up system dependencies for PDF generation and other features."""
    import shutil

    parser = argparse.ArgumentParser(description="Set up system dependencies")
    parser.add_argument("--check", action="store_true", help="Check dependencies without installing")
    parsed = parser.parse_args(args)

    console.header("Personal Finance", "Setup")

    is_macos = sys.platform == "darwin"
    all_ok = True

    # Detect Homebrew prefix dynamically (works for both Intel and Apple Silicon Macs)
    homebrew_prefix = "/usr/local"  # Default for Intel
    if is_macos:
        try:
            result = subprocess.run(["brew", "--prefix"], capture_output=True, text=True)
            if result.returncode == 0:
                homebrew_prefix = result.stdout.strip()
        except FileNotFoundError:
            pass

    # 1. Check Homebrew (macOS only)
    if is_macos:
        console.tree_start("Homebrew")
        brew_path = shutil.which("brew")
        if brew_path:
            console.tree_item("✓ Homebrew installed")
            console.tree_item(f"  Prefix: {homebrew_prefix}")
        else:
            console.tree_item("✗ Homebrew not installed")
            console.tree_item("  Install: /bin/bash -c \"$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)\"")
            all_ok = False
        console.tree_end()

    # 2. Check/Install WeasyPrint dependencies
    if is_macos:
        console.tree_start("PDF Dependencies")
        deps = ["pango", "cairo", "gdk-pixbuf", "libffi", "gobject-introspection"]
        missing = []

        for dep in deps:
            result = subprocess.run(["brew", "list", dep], capture_output=True)
            if result.returncode == 0:
                console.tree_item(f"✓ {dep}")
            else:
                console.tree_item(f"✗ {dep}")
                missing.append(dep)

        if missing and not parsed.check:
            console.blank()
            console.tree_item(f"Installing: {', '.join(missing)}")
            subprocess.run(["brew", "install"] + missing)
            console.tree_item("✓ Dependencies installed")
        elif missing:
            console.tree_item(f"  Install: brew install {' '.join(missing)}")
            all_ok = False

        console.tree_end()

    # 3. Check/Install direnv
    console.tree_start("direnv (project-local environment)")
    direnv_path = shutil.which("direnv")

    if direnv_path:
        console.tree_item("✓ direnv installed")
    else:
        console.tree_item("✗ direnv not installed")
        if not parsed.check and is_macos:
            subprocess.run(["brew", "install", "direnv"])
            direnv_path = shutil.which("direnv")
            console.tree_item("✓ direnv installed")
        else:
            console.tree_item("  Install: brew install direnv")
            all_ok = False

    # Detect user's shell for hook configuration
    user_shell = subprocess.os.environ.get("SHELL", "/bin/zsh")
    shell_name = Path(user_shell).name  # "zsh", "bash", etc.

    # Check direnv hook in shell
    if shell_name == "bash":
        shell_rc = Path.home() / ".bashrc"
    else:
        shell_rc = Path.home() / ".zshrc"

    # Fall back if preferred doesn't exist but other does
    if not shell_rc.exists():
        alt_rc = Path.home() / (".bashrc" if shell_name != "bash" else ".zshrc")
        if alt_rc.exists():
            shell_rc = alt_rc

    hook_configured = False
    if shell_rc.exists():
        content = shell_rc.read_text()
        hook_configured = "direnv hook" in content

    if hook_configured:
        console.tree_item("✓ direnv hook configured")
    else:
        console.tree_item("✗ direnv hook not configured")
        if not parsed.check:
            # Add the hook (idempotent - we already checked it doesn't exist)
            with open(shell_rc, "a") as f:
                f.write(f'\n# direnv - project-specific environment variables\n')
                f.write(f'eval "$(direnv hook {shell_name})"\n')
            console.tree_item(f"✓ Added direnv hook to {shell_rc.name}")
            console.tree_item(f"  Run: source ~/{shell_rc.name}")
        else:
            console.tree_item(f"  Add to ~/{shell_rc.name}: eval \"$(direnv hook {shell_name})\"")
            all_ok = False

    # Check .envrc exists and is allowed
    envrc_path = PROJECT_ROOT / ".envrc"
    if envrc_path.exists():
        console.tree_item("✓ .envrc exists")

        if direnv_path and not parsed.check:
            # Allow the .envrc
            result = subprocess.run(
                ["direnv", "allow"],
                cwd=PROJECT_ROOT,
                capture_output=True
            )
            if result.returncode == 0:
                console.tree_item("✓ .envrc allowed")
    else:
        console.tree_item("✗ .envrc missing")
        if not parsed.check:
            # Create .envrc with dynamic homebrew path
            envrc_content = f'''# Project-specific environment (loaded by direnv)

# WeasyPrint library path for PDF generation
export DYLD_LIBRARY_PATH="{homebrew_prefix}/lib:$DYLD_LIBRARY_PATH"

# Activate virtual environment
source .venv/bin/activate 2>/dev/null || true
'''
            envrc_path.write_text(envrc_content)
            console.tree_item("✓ .envrc created")

            if direnv_path:
                subprocess.run(["direnv", "allow"], cwd=PROJECT_ROOT, capture_output=True)
                console.tree_item("✓ .envrc allowed")

    console.tree_end()

    # 4. Verify WeasyPrint works
    console.tree_start("Verification")

    # Set library path for this test using dynamic homebrew prefix
    test_env = dict(subprocess.os.environ)
    test_env["DYLD_LIBRARY_PATH"] = f"{homebrew_prefix}/lib:{test_env.get('DYLD_LIBRARY_PATH', '')}"

    result = subprocess.run(
        [sys.executable, "-c", "from weasyprint import HTML; print('OK')"],
        capture_output=True,
        text=True,
        env=test_env
    )

    if result.returncode == 0 and "OK" in result.stdout:
        console.tree_item("✓ WeasyPrint working")
    else:
        console.tree_item("✗ WeasyPrint not working")
        if result.stderr:
            # Show stderr for diagnostics
            for line in result.stderr.strip().split('\n')[:3]:  # Limit to 3 lines
                console.tree_item(f"  {line}")
        all_ok = False

    console.tree_end()

    # Summary
    console.blank()
    if all_ok:
        console.text("✓ Setup complete!")
        console.blank()
        console.text("If you just ran setup, reload your shell:")
        console.text(f"  source ~/{shell_rc.name}")
        console.blank()
        console.text("Then test PDF generation:")
        console.text("  pf report balance --pdf")
    elif parsed.check:
        console.text("Some dependencies are missing. Run 'pf setup' to install.")
    else:
        console.text("Setup incomplete. Check errors above.")


# %% 5. Web Command -----------------------------------------------------------------------------------------
def cmd_web(args: list[str]) -> None:
    """Start the web dashboard."""
    import argparse

    parser = argparse.ArgumentParser(description="Start the web dashboard")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind to (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port to bind to (default: 8000)")
    parser.add_argument("--reload", action="store_true", help="Enable auto-reload for development")

    parsed = parser.parse_args(args)

    console.header("Personal Finance", "Web Dashboard")
    console.tree_start("Starting server")
    console.tree_item(f"Host: {parsed.host}")
    console.tree_item(f"Port: {parsed.port}")
    console.tree_item(f"URL: http://{parsed.host}:{parsed.port}")
    console.tree_end()
    console.blank()

    try:
        import uvicorn
        uvicorn.run(
            "web.app:app",
            host=parsed.host,
            port=parsed.port,
            reload=parsed.reload,
        )
    except ImportError:
        console.error("uvicorn not installed")
        console.text("Install with: pip install 'personal-finance[web]'")
        sys.exit(1)


# %% 6. Help Command -----------------------------------------------------------------------------------------
def cmd_help() -> None:
    """Show detailed help for all commands."""
    console.header("Personal Finance", "Command Reference")

    commands = [
        ("setup", "Set up system dependencies", [
            ("pf setup", "Install dependencies and configure environment"),
            ("pf setup --check", "Check dependencies without installing"),
        ]),
        ("import", "Import bank statements from PDF files", [
            ("pf import", "Import new statements"),
            ("pf import --reprocess", "Re-import all statements"),
            ("pf import --summary", "Show import summary"),
            ("pf import --balances", "Show account balances"),
        ]),
        ("enrich", "Enrich transactions with categories", [
            ("pf enrich", "Run full enrichment (auto + manual offer)"),
            ("pf enrich --auto", "Auto rules only"),
            ("pf enrich --manual", "Manual review queue"),
            ("pf enrich --stats", "Show statistics"),
            ("pf enrich --unmatched", "List unmatched transactions"),
        ]),
        ("journal", "Generate journal entries", [
            ("pf journal", "Generate from all sources"),
            ("pf journal --bank-only", "Bank transactions only"),
            ("pf journal add buy ...", "Add investment purchase"),
            ("pf journal add sell ...", "Add investment sale"),
            ("pf journal add dividend ...", "Add dividend"),
            ("pf journal add capital ...", "Add capital contribution (DR asset, CR Capital)"),
            ("pf journal add loan-payment ...", "Add loan payment"),
            ("pf journal list", "List manual transactions"),
            ("pf journal holdings", "Show investment holdings"),
            ("pf journal close-year", "Close year (transfer RE to capital)"),
            ("pf journal close-year --year 2024", "Close specific year"),
        ]),
        ("report", "Generate financial statements", [
            ("pf report balance", "Balance Sheet (today)"),
            ("pf report balance --as-of 2024-12-31", "Balance Sheet at date"),
            ("pf report income", "Income Statement (current month)"),
            ("pf report income --monthly 2024-01", "Income Statement for month"),
            ("pf report income --yearly 2024", "Income Statement for year"),
            ("pf report list", "List generated statements"),
        ]),
        ("budget", "Manage monthly budgets", [
            ("pf budget", "View current month budget vs actuals"),
            ("pf budget --monthly 2026-01", "View specific month"),
            ("pf budget create", "Create budget interactively"),
            ("pf budget create --defaults", "Create from budgets.yaml"),
            ("pf budget create --template conservative", "Create with template"),
            ("pf budget create --copy-from 2025-12", "Copy from previous month"),
            ("pf budget set dining 500", "Set fixed amount"),
            ("pf budget set dining 10%", "Set percentage of income"),
            ("pf budget list", "List all budgets"),
            ("pf budget finalize", "Finalize and lock month"),
            ("pf budget delete", "Delete a budget"),
            ("pf budget explain", "Learn about zero-based budgeting"),
            ("pf budget explain savings", "Learn how savings are tracked"),
            ("pf budget export --pdf", "Export budget report as PDF"),
        ]),
        ("web", "Start web dashboard", [
            ("pf web", "Start server on localhost:8000"),
            ("pf web --port 3000", "Use different port"),
            ("pf web --host 0.0.0.0", "Allow external connections"),
            ("pf web --reload", "Enable auto-reload for development"),
        ]),
        ("status", "Show pipeline status", [
            ("pf status", "Show data files and pipeline status"),
        ]),
    ]

    for cmd_name, description, examples in commands:
        console.tree_start(f"{cmd_name} - {description}")
        console.blank()
        for cmd, desc in examples:
            console.tree_item(f"{cmd:<45} {desc}")
        console.tree_end()

    console.hint("Use 'pf <command> --help' for detailed options.")


# %% 7. Dispatcher -------------------------------------------------------------------------------------------
def run_script(script_name: str, args: list[str]) -> int:
    """Run a script from the scripts directory."""
    script_path = SCRIPTS_DIR / script_name

    if not script_path.exists():
        console.error(f"Script not found: {script_path}")
        return 1

    cmd = [sys.executable, str(script_path)] + args
    result = subprocess.run(cmd)
    return result.returncode


# %% 8. Main -------------------------------------------------------------------------------------------------
def parse_arguments() -> tuple[str, list[str]]:
    """Parse top-level command and remaining arguments."""
    if len(sys.argv) < 2:
        return "status", []

    command = sys.argv[1].lower()
    remaining = sys.argv[2:]

    return command, remaining


def main() -> None:
    """Main entry point."""
    command, remaining = parse_arguments()

    # Handle help flags at top level
    if command in ("-h", "--help", "help"):
        if not remaining:
            cmd_help()
            return
        # Pass help to subcommand
        command = remaining[0]
        remaining = ["--help"]

    # Route to appropriate script
    script_map = {
        "import": "importer.py",
        "enrich": "enrich.py",
        "journal": "journal.py",
        "report": "reports.py",
        "budget": "budget.py",
    }

    if command == "status":
        cmd_status()
    elif command == "setup":
        cmd_setup(remaining)
    elif command == "web":
        cmd_web(remaining)
    elif command in script_map:
        sys.exit(run_script(script_map[command], remaining))
    else:
        console.error(f"Unknown command: {command}")
        console.blank()
        console.text("Available commands:")
        console.text("  setup     Set up system dependencies")
        console.text("  import    Import bank statements")
        console.text("  enrich    Enrich transactions")
        console.text("  journal   Generate journal entries")
        console.text("  report    Generate financial statements")
        console.text("  budget    Manage monthly budgets")
        console.text("  web       Start web dashboard")
        console.text("  status    Show pipeline status")
        console.text("  help      Show detailed help")
        sys.exit(1)


if __name__ == "__main__":
    main()