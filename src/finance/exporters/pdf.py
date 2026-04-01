# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                              Finance - Exporters - PDF                                               #
# -------------------------------------------------------------------------------------------------------------------- #
"""
PDF report generation using WeasyPrint and Plotly charts.

This module generates polished PDF financial reports from statement data structures.
Reports include Balance Sheets and Income Statements with embedded charts and
professional styling using the Geist font.
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from __future__ import annotations

import base64
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from finance.services.reports import BalanceSheet, IncomeStatement, CategoryTotal
    from finance.models.budget import BudgetComparison

# %% 2. Constants --------------------------------------------------------------------------------------------
# Project paths
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
ICONS_DIR = PROJECT_ROOT / "data" / "icons"

# Color scheme: Dark teal & white
COLORS = {
    "primary": "#0d4f4f",       # Dark teal - headers, accents
    "primary_light": "#1a7a7a", # Lighter teal - hover states
    "primary_dark": "#083333",  # Darker teal - borders
    "secondary": "#2c3e50",     # Dark slate - text
    "success": "#27ae60",       # Green - positive values
    "danger": "#c0392b",        # Red - negative values
    "warning": "#f39c12",       # Orange - warnings
    "background": "#ffffff",    # White - main background
    "surface": "#f8f9fa",       # Light gray - card backgrounds
    "border": "#e9ecef",        # Gray - borders
    "text": "#2c3e50",          # Dark - primary text
    "text_muted": "#6c757d",    # Gray - secondary text
}

# Chart colors for categories
CHART_COLORS = [
    "#0d4f4f",  # Darkest teal
    "#147070",  # Dark teal
    "#1a8a8a",  # Medium-dark teal
    "#20a5a5",  # Medium teal
    "#26bfbf",  # Medium-light teal
    "#40d9d9",  # Light teal
    "#66e3e3",  # Lighter teal
    "#8ceded",  # Lightest teal
]

# Budget progress bar colors
BUDGET_COLORS = {
    "income_bg": "rgba(96, 165, 210, 0.15)",      # Soft blue translucent (budgeted)
    "income_fill": "rgba(70, 140, 195, 0.7)",     # Soft blue with transparency (actual)
    "expenses_bg": "rgba(220, 105, 95, 0.15)",    # Soft coral translucent (budgeted)
    "expenses_fill": "rgba(200, 90, 85, 0.7)",    # Soft coral with transparency (actual)
    "savings_bg": "rgba(65, 185, 130, 0.15)",     # Soft green translucent (budgeted)
    "savings_fill": "rgba(50, 165, 115, 0.7)",    # Soft green with transparency (actual)
}

from utils.constants import ZERO


# %% 3. Icon/Logo Loading ------------------------------------------------------------------------------------
def _load_svg_with_color(filename: str, fill_color: str) -> str | None:
    """Load an SVG file and replace fill colors with the specified color."""
    icon_path = ICONS_DIR / filename
    if not icon_path.exists():
        return None

    svg_content = icon_path.read_text(encoding="utf-8")

    # Replace common fill patterns with the desired color
    import re
    # Replace fill="..." attributes (but not fill="none")
    svg_content = re.sub(r'fill="(?!none)[^"]*"', f'fill="{fill_color}"', svg_content)
    # Replace fill:... in style attributes
    svg_content = re.sub(r'fill:\s*[^;"}]+', f'fill:{fill_color}', svg_content)
    # Replace stroke colors too for consistency
    svg_content = re.sub(r'stroke="(?!none)[^"]*"', f'stroke="{fill_color}"', svg_content)

    encoded = base64.b64encode(svg_content.encode("utf-8")).decode("utf-8")
    return f"data:image/svg+xml;base64,{encoded}"


def _load_png_with_color(filename: str, fill_color: str) -> str | None:
    """Load a PNG file and tint it with the specified color using Pillow."""
    icon_path = ICONS_DIR / filename
    if not icon_path.exists():
        return None

    try:
        from PIL import Image
    except ImportError:
        # Fall back to loading without color if Pillow not available
        content = icon_path.read_bytes()
        encoded = base64.b64encode(content).decode("utf-8")
        return f"data:image/png;base64,{encoded}"

    # Parse hex color
    hex_color = fill_color.lstrip('#')
    r, g, b = tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4))

    # Open image and convert to RGBA
    img = Image.open(icon_path).convert("RGBA")

    # Get pixel data
    pixels = img.load()
    width, height = img.size

    # Tint each pixel while preserving alpha
    for y in range(height):
        for x in range(width):
            _, _, _, a = pixels[x, y]
            if a > 0:  # Only tint non-transparent pixels
                pixels[x, y] = (r, g, b, a)

    # Save to bytes
    buffer = BytesIO()
    img.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{encoded}"


def _get_logo_html() -> str:
    """Get the logo HTML, falling back to text if logo not found."""
    icon_path = ICONS_DIR / "logo_nw.svg"
    if icon_path.exists():
        svg_content = icon_path.read_text(encoding="utf-8")
        encoded = base64.b64encode(svg_content.encode("utf-8")).decode("utf-8")
        logo_uri = f"data:image/svg+xml;base64,{encoded}"
        return f'<img src="{logo_uri}" class="logo-image" alt="Logo">'
    return '<div class="logo-placeholder">NW</div>'


def _get_icon_html(icon_name: str, color: str, fallback: str = "") -> str:
    """Get icon HTML for summary cards with specified color."""
    # Try SVG first, then PNG
    icon_map_svg = {
        "assets": "asset.svg",
        "liabilities": "liability.svg",
        "net_worth": "net_worth.svg",
        "income": "income.svg",
        "expenses": "expense.svg",
        "net_income": "net_income.svg",
    }
    icon_map_png = {
        "assets": "asset.png",
        "liabilities": "liability.png",
        "net_worth": "net_worth.png",
        "income": "income.png",
        "expenses": "expense.png",
        "net_income": "net_income.png",
    }

    # Try SVG first
    svg_filename = icon_map_svg.get(icon_name)
    if svg_filename and (ICONS_DIR / svg_filename).exists():
        icon_uri = _load_svg_with_color(svg_filename, color)
        if icon_uri:
            return f'<img src="{icon_uri}" class="summary-icon-img" alt="{icon_name}">'

    # Fall back to PNG
    png_filename = icon_map_png.get(icon_name)
    if png_filename and (ICONS_DIR / png_filename).exists():
        icon_uri = _load_png_with_color(png_filename, color)
        if icon_uri:
            return f'<img src="{icon_uri}" class="summary-icon-img" alt="{icon_name}">'

    return f'<span class="summary-icon-fallback">{fallback}</span>'


# %% 4. CSS Styles -------------------------------------------------------------------------------------------
CSS_STYLES = """
@import url('https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600;700&family=Geist+Mono:wght@400;500&family=Cormorant:wght@400;500;600;700&display=swap');

* {
    margin: 0;
    padding: 0;
    box-sizing: border-box;
}

html, body {
    height: 100%%;
}

body {
    font-family: 'Geist', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    font-size: 10pt;
    line-height: 1.4;
    color: %(text)s;
    background-color: %(background)s;
}

.page {
    width: 210mm;
    height: 297mm;
    padding: 12mm 15mm 25mm 15mm;
    margin: 0 auto;
    background: %(background)s;
    position: relative;
}

@page {
    size: A4;
    margin: 10mm;
}

@media print {
    .page {
        width: 100%%;
        height: 100%%;
        padding: 0;
        margin: 0;
    }
}

/* Main content wrapper */
.content {
}

/* Header */
.header {
    text-align: center;
    margin-bottom: 20px;
    padding-top: 28px;
    padding-bottom: 16px;
    position: relative;
}

.header-logo {
    position: absolute;
    top: calc(45%% - 3.5mm);
    transform: translateY(-50%%);
}

.header-logo-left {
    left: 0;
}

.header-logo-right {
    right: 0;
}

.logo-image {
    width: 123px;
    height: 123px;
    object-fit: contain;
}

.logo-placeholder {
    width: 123px;
    height: 123px;
    background: %(primary)s;
    border-radius: 16px;
    text-align: center;
    line-height: 123px;
    color: white;
    font-weight: 700;
    font-size: 32px;
}

.header-titles {
    display: inline-block;
}

.report-title {
    font-family: 'Cormorant', Georgia, serif;
    font-size: 40px;
    font-weight: 600;
    color: %(primary)s;
    margin: 0;
    letter-spacing: 4px;
    text-transform: uppercase;
}

.report-subtitle {
    font-size: 10px;
    color: %(text_muted)s;
    margin-top: 4px;
    font-weight: 500;
}

.report-date {
    font-size: 10px;
    color: %(text_muted)s;
    margin-top: 2px;
    font-weight: 400;
}

.report-author {
    font-size: 10px;
    color: %(text_muted)s;
    margin-top: 4px;
    font-weight: 500;
}

.header-divider {
    border: none;
    border-top: 1px solid %(border)s;
    margin: 20px 0 0 0;
}

/* Summary Cards - Compact */
.summary-grid {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 10px;
    margin: 28px 0 32px 0;
}

.summary-card {
    background: %(surface)s;
    border: 1px solid %(border)s;
    border-radius: 14px;
    padding: 12px 14px;
    text-align: center;
}

.summary-card.highlight {
    background: %(primary)s;
    color: white;
    border-color: %(primary)s;
}

.summary-card.highlight .summary-label {
    color: rgba(255, 255, 255, 0.85);
}

.summary-icon-img {
    width: 28px;
    height: 28px;
    object-fit: contain;
    margin-bottom: 6px;
}

.summary-icon-fallback {
    font-size: 16px;
    margin-bottom: 4px;
    opacity: 0.7;
    display: block;
}

.summary-label {
    font-size: 9px;
    color: %(text_muted)s;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    margin-bottom: 4px;
    font-weight: 500;
}

.summary-value {
    font-size: 18px;
    font-weight: 700;
    font-family: 'Geist Mono', Monaco, monospace;
}

.summary-card.highlight .summary-value {
    color: white;
}

.summary-subtext {
    font-size: 9px;
    color: %(text_muted)s;
    margin-top: 4px;
    font-weight: 500;
}

.summary-card.highlight .summary-subtext {
    color: rgba(255, 255, 255, 0.8);
}

/* Sections */
.section {
    margin-bottom: 16px;
}

.section-header {
    background: %(primary)s;
    color: white;
    padding: 8px 12px;
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    border-radius: 12px 12px 0 0;
    text-align: center;
}

.section-content {
    background: %(surface)s;
    border: 1px solid %(border)s;
    border-top: none;
    border-radius: 0 0 12px 12px;
    padding: 8px;
}

/* Tables - Compact */
table {
    width: 100%%;
    border-collapse: separate;
    border-spacing: 0;
    font-size: 9px;
}

thead tr {
    background: %(primary_light)s;
    border-radius: 8px;
}

th {
    text-align: left;
    padding: 6px 10px;
    background: transparent;
    color: white;
    font-weight: 600;
    text-transform: uppercase;
    font-size: 8px;
    letter-spacing: 0.5px;
    border: none;
}

th:first-child {
    border-radius: 8px 0 0 8px;
}

th:last-child {
    text-align: right;
    border-radius: 0 8px 8px 0;
}

td {
    padding: 6px 10px;
    border: none;
    border-bottom: 1px solid %(border)s;
    font-weight: 400;
}

td:last-child {
    text-align: right;
    font-family: 'Geist Mono', Monaco, monospace;
    font-size: 9px;
}

/* Remove bottom border from last row and row before totals/subtotals */
tr:last-child td,
.row-before-subtotal td,
.row-before-total td {
    border-bottom: none;
}

.row-indent td:first-child {
    padding-left: 22px;
    border-radius: 6px 0 0 6px;
}

.row-indent td:last-child {
    border-radius: 0 6px 6px 0;
}

.row-group-header {
    font-weight: 600;
    color: %(primary)s;
    font-size: 9px;
}

.row-group-header td {
    background: rgba(13, 79, 79, 0.08);
    border-bottom: none;
}

.row-group-header td:only-child {
    border-radius: 6px;
}

.row-group-header td:first-child:not(:only-child) {
    border-radius: 6px 0 0 6px;
}

.row-group-header td:last-child:not(:only-child) {
    border-radius: 0 6px 6px 0;
}

.row-subtotal {
    font-weight: 600;
    background: rgba(13, 79, 79, 0.08);
    font-size: 9px;
}

.row-subtotal td {
    border-bottom: none;
}

.row-subtotal td:first-child {
    border-radius: 6px 0 0 6px;
}

.row-subtotal td:last-child {
    border-radius: 0 6px 6px 0;
}

.row-total {
    font-weight: 700;
    font-size: 9px;
    background: %(primary_light)s;
    color: white;
    border-radius: 8px;
}

.row-total td {
    background: transparent;
    border-bottom: none;
    padding: 6px 10px;
}

.row-total td:first-child {
    border-radius: 8px 0 0 8px;
}

.row-total td:last-child {
    border-radius: 0 8px 8px 0;
}

/* Blank rows for vertical alignment */
.row-blank td {
    border-bottom: none;
    padding: 6px 10px;
}

/* Money formatting */
.money {
    font-family: 'Geist Mono', Monaco, monospace;
    text-align: right;
}

.money-positive {
    color: %(success)s;
}

.money-negative {
    color: %(danger)s;
}

/* Category-specific remaining column colors */
.remaining-income-positive {
    color: #1d5f8f !important;  /* Medium blue - under budget */
}
.remaining-income-negative {
    color: #5a9fd4 !important;  /* Light blue - over budget */
}
.remaining-expenses-positive {
    color: #993d35 !important;  /* Medium red - under budget */
}
.remaining-expenses-negative {
    color: #d87a72 !important;  /* Light coral - over budget */
}
.remaining-savings-positive {
    color: #1f7a3a !important;  /* Medium green - under budget */
}
.remaining-savings-negative {
    color: #5aae6a !important;  /* Light green - over budget */
}

/* Charts */
.chart-container {
    width: 50%%;
    margin: 10px auto;
}

.chart-title {
    font-size: 11px;
    font-weight: 600;
    color: white;
    background: %(primary)s;
    padding: 8px 12px;
    border-radius: 8px;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    text-align: center;
    margin-bottom: 6px;
}

.chart-image {
    display: block;
    width: 100%%;
    height: auto;
    border-radius: 12px;
}

/* Footer - Fixed to bottom */
.footer {
    position: absolute;
    bottom: 0.0mm;
    left: 15mm;
    right: 15mm;
    padding-top: 10px;
    border-top: 1px solid %(border)s;
    font-size: 8px;
    color: %(text_muted)s;
    text-align: center;
}

/* Net income styling */
.net-income-positive {
    color: %(success)s;
}

.net-income-negative {
    color: %(danger)s;
}

/* Holding details */
.holding-row {
    font-size: 8px;
    color: %(text_muted)s;
}

.holding-row td {
    padding: 4px 10px 4px 34px;
    font-weight: 400;
}

/* Page break control */
.page-break {
    page-break-before: always;
}

.avoid-break {
    page-break-inside: avoid;
}

/* Budget progress bars */
.progress-cell {
    padding: 6px 8px;
    vertical-align: middle;
}

.progress-bar {
    display: inline-block;
    height: 12px;
    width: 50px;
    border-radius: 6px;
    background: rgba(128, 128, 128, 0.2);
    position: relative;
    overflow: hidden;
    vertical-align: middle;
    margin-top: 0px;
}

.progress-bar-fill {
    height: 100%%;
    border-radius: 6px;
    position: absolute;
    left: 0;
    top: 0;
}

.progress-bar-income {
    background: rgba(96, 165, 210, 0.15);
}
.progress-bar-income .progress-bar-fill {
    background: rgba(70, 140, 195, 0.7);
}

.progress-bar-expenses {
    background: rgba(220, 105, 95, 0.15);
}
.progress-bar-expenses .progress-bar-fill {
    background: rgba(200, 90, 85, 0.7);
}

.progress-bar-savings {
    background: rgba(65, 185, 130, 0.15);
}
.progress-bar-savings .progress-bar-fill {
    background: rgba(50, 165, 115, 0.7);
}

/* Budget table specific styles */
.budget-table {
    table-layout: fixed;
    width: 100%%;
    border-collapse: collapse;
}
/* Column 1 (Category): left-aligned */
.budget-table th:first-child,
.budget-table td:first-child {
    text-align: left;
    white-space: normal;
    word-wrap: break-word;
    overflow-wrap: break-word;
}
/* Columns 2-3 (Budget, Actual): right-aligned, decimal-aligned */
.budget-table th:nth-child(2),
.budget-table th:nth-child(3),
.budget-table td:nth-child(2),
.budget-table td:nth-child(3) {
    text-align: right;
    font-variant-numeric: tabular-nums;
}
/* Column 4 (Progress): centered, shifted right */
.budget-table th:nth-child(4),
.budget-table td:nth-child(4) {
    text-align: center;
    padding-left: 16px;
}
/* Column 5 (Remaining): right-aligned, decimal-aligned */
.budget-table th:last-child,
.budget-table td:last-child {
    text-align: right;
    font-variant-numeric: tabular-nums;
}
.budget-table td {
    vertical-align: middle;
    white-space: nowrap;
    height: 32px;
    padding: 4px 8px;
}

/* Two column layout */
.two-column {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 16px;
    align-items: stretch;
}

.two-column > * {
    display: flex;
    flex-direction: column;
}

.two-column .section {
    flex: 1;
    display: flex;
    flex-direction: column;
}

.two-column .section-content {
    flex: 1;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
}

.two-column .right-column {
    display: flex;
    flex-direction: column;
}

.two-column .right-column .section-last {
    flex: 1;
}

.section-total {
    display: flex;
    justify-content: space-between;
    background: %(primary_light)s;
    color: white;
    font-weight: 600;
    font-size: 8px;
    letter-spacing: 0.5px;
    padding: 6px 10px;
    border-radius: 8px;
    margin-top: 6px;
}

.section-total span:first-child {
    text-transform: uppercase;
}

.section-total span:last-child {
    font-family: 'Geist Mono', Monaco, monospace;
}

/* Balance sheet table consistent row height */
.two-column table td {
    height: 32px;
    padding: 4px 8px;
}
""" % COLORS


# %% 5. HTML Templates ---------------------------------------------------------------------------------------
BALANCE_SHEET_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Balance Sheet - {as_of_date}</title>
    <style>{css}</style>
</head>
<body>
    <div class="page">
        <div class="content">
            <header class="header">
                <div class="header-titles">
                    <h1 class="report-title">Balance Sheet</h1>
                    <p class="report-subtitle">Statement of Financial Position for {as_of_date_formatted}</p>
                    <p class="report-author">James Smith</p>
                </div>
                <hr class="header-divider">
            </header>

            <div class="summary-grid">
                <div class="summary-card">
                    {icon_assets}
                    <div class="summary-label">Total Assets</div>
                    <div class="summary-value">{total_assets}</div>
                    <div class="summary-subtext">{assets_subtext}</div>
                </div>
                <div class="summary-card">
                    {icon_liabilities}
                    <div class="summary-label">Total Liabilities</div>
                    <div class="summary-value">{total_liabilities}</div>
                    <div class="summary-subtext">{liabilities_subtext}</div>
                </div>
                <div class="summary-card highlight">
                    {icon_net_worth}
                    <div class="summary-label">Net Worth</div>
                    <div class="summary-value">{net_worth}</div>
                    <div class="summary-subtext">{net_worth_subtext}</div>
                </div>
            </div>

            <div class="two-column">
                <div class="section avoid-break">
                    <div class="section-header">Assets</div>
                    <div class="section-content">
                        <table>
                            <thead>
                                <tr>
                                    <th>Account</th>
                                    <th>Balance</th>
                                </tr>
                            </thead>
                            <tbody>
                                {assets_rows}
                            </tbody>
                        </table>
                        <div class="section-total">
                            <span>Total Assets</span>
                            <span>{total_assets}</span>
                        </div>
                    </div>
                </div>

                <div class="right-column">
                    <div class="section avoid-break">
                        <div class="section-header">Liabilities</div>
                        <div class="section-content">
                            <table>
                                <thead>
                                    <tr>
                                        <th>Account</th>
                                        <th>Balance</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {liabilities_rows}
                                </tbody>
                            </table>
                            <div class="section-total">
                                <span>Total Liabilities</span>
                                <span>{total_liabilities}</span>
                            </div>
                        </div>
                    </div>

                    <div class="section avoid-break section-last">
                        <div class="section-header">Equity</div>
                        <div class="section-content">
                            <table>
                                <thead>
                                    <tr>
                                        <th>Account</th>
                                        <th>Balance</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {equity_rows}
                                </tbody>
                            </table>
                            <div class="section-total">
                                <span>Total Equity</span>
                                <span>{total_equity}</span>
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <footer class="footer">
            Personal Finance Report &bull; {as_of_date_formatted} &bull; {entry_count} journal entries &bull; Generated {generated_at}
        </footer>
    </div>
</body>
</html>
"""

INCOME_STATEMENT_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Income Statement - {period}</title>
    <style>{css}</style>
</head>
<body>
    <div class="page">
        <div class="content">
            <header class="header">
                <div class="header-titles">
                    <h1 class="report-title">Income Statement</h1>
                    <p class="report-subtitle">Statement of Financial Performance for {period_formatted}</p>
                    <p class="report-author">James Smith</p>
                </div>
                <hr class="header-divider">
            </header>

            <div class="summary-grid">
                <div class="summary-card">
                    {icon_income}
                    <div class="summary-label">Total Income</div>
                    <div class="summary-value">{total_income}</div>
                    <div class="summary-subtext">{income_subtext}</div>
                </div>
                <div class="summary-card">
                    {icon_expenses}
                    <div class="summary-label">Total Expenses</div>
                    <div class="summary-value">{total_expenses}</div>
                    <div class="summary-subtext">{expenses_subtext}</div>
                </div>
                <div class="summary-card highlight">
                    {icon_net_income}
                    <div class="summary-label">Net Income</div>
                    <div class="summary-value {net_income_class}">{net_income}</div>
                    <div class="summary-subtext">{savings_rate_text}</div>
                </div>
            </div>

            {chart_section}

            <div class="two-column">
                <div class="section avoid-break">
                    <div class="section-header">Income</div>
                    <div class="section-content">
                        <table>
                            <thead>
                                <tr>
                                    <th>Category</th>
                                    <th>Amount</th>
                                </tr>
                            </thead>
                            <tbody>
                                {income_rows}
                            </tbody>
                        </table>
                        <div class="section-total">
                            <span>Total Income</span>
                            <span>{total_income}</span>
                        </div>
                    </div>
                </div>

                <div class="section avoid-break">
                    <div class="section-header">Expenses</div>
                    <div class="section-content">
                        <table>
                            <thead>
                                <tr>
                                    <th>Category</th>
                                    <th>Amount</th>
                                </tr>
                            </thead>
                            <tbody>
                                {expense_rows}
                            </tbody>
                        </table>
                        <div class="section-total">
                            <span>Total Expenses</span>
                            <span>{total_expenses}</span>
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <footer class="footer">
            Personal Finance Report &bull; {period_formatted} &bull; {entry_count} journal entries{gifts_note} &bull; Generated {generated_at}
        </footer>
    </div>
</body>
</html>
"""

BUDGET_COMPARISON_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Budget Report - {period}</title>
    <style>{css}</style>
</head>
<body>
    <div class="page">
        <div class="content">
            <header class="header">
                <div class="header-titles">
                    <h1 class="report-title">Budget Report</h1>
                    <p class="report-subtitle">Budget vs Actual for {period_formatted}</p>
                    <p class="report-author">James Smith</p>
                </div>
                <hr class="header-divider">
            </header>

            <div class="summary-grid">
                <div class="summary-card">
                    {icon_income}
                    <div class="summary-label">Income</div>
                    <div class="summary-value">{total_income_actual}</div>
                    <div class="summary-subtext">Budget: {total_income_budgeted}</div>
                </div>
                <div class="summary-card">
                    {icon_expenses}
                    <div class="summary-label">Expenses</div>
                    <div class="summary-value">{total_expenses_actual}</div>
                    <div class="summary-subtext">Budget: {total_expenses_budgeted}</div>
                </div>
                <div class="summary-card highlight">
                    {icon_net_income}
                    <div class="summary-label">Savings</div>
                    <div class="summary-value">{total_savings_actual}</div>
                    <div class="summary-subtext">Budget: {total_savings_budgeted}</div>
                </div>
            </div>

            <div class="two-column">
                <div>
                    <div class="section avoid-break">
                        <div class="section-header">Income</div>
                        <div class="section-content">
                            <table class="budget-table">
                                <colgroup>
                                    <col style="width: 22%;">
                                    <col style="width: 18%;">
                                    <col style="width: 18%;">
                                    <col style="width: 20%;">
                                    <col style="width: 22%;">
                                </colgroup>
                                <thead>
                                    <tr>
                                        <th>Category</th>
                                        <th>Budget</th>
                                        <th>Actual</th>
                                        <th>Progress</th>
                                        <th>Remaining</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {income_rows}
                                </tbody>
                            </table>
                            <div class="section-total">
                                <span>Total Income</span>
                                <span>{total_income_actual}</span>
                            </div>
                        </div>
                    </div>

                    {savings_section_left}
                </div>

                <div class="section avoid-break">
                    <div class="section-header">Expenses</div>
                    <div class="section-content">
                        <table class="budget-table">
                            <colgroup>
                                <col style="width: 22%;">
                                <col style="width: 18%;">
                                <col style="width: 18%;">
                                <col style="width: 20%;">
                                <col style="width: 22%;">
                            </colgroup>
                            <thead>
                                <tr>
                                    <th>Category</th>
                                    <th>Budget</th>
                                    <th>Actual</th>
                                    <th>Progress</th>
                                    <th>Remaining</th>
                                </tr>
                            </thead>
                            <tbody>
                                {expense_rows}
                            </tbody>
                        </table>
                        <div class="section-total">
                            <span>Total Expenses</span>
                            <span>{total_expenses_actual}</span>
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <footer class="footer">
            Personal Finance Report &bull; {period_formatted} &bull; {days_elapsed}/{days_in_month} days &bull; Generated {generated_at}
        </footer>
    </div>
</body>
</html>
"""

INVESTMENT_REPORT_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Investment Report - {as_of_date}</title>
    <style>{css}</style>
</head>
<body>
    <div class="page">
        <div class="content">
            <header class="header">
                <div class="header-titles">
                    <h1 class="report-title">Investment Report</h1>
                    <p class="report-subtitle">Portfolio Summary as of {as_of_date_formatted}</p>
                    <p class="report-author">James Smith</p>
                </div>
                <hr class="header-divider">
            </header>

            <div class="summary-grid">
                <div class="summary-card">
                    {icon_invested}
                    <div class="summary-label">Total Invested</div>
                    <div class="summary-value">{total_cost_basis}</div>
                    <div class="summary-subtext">{positions_subtext}</div>
                </div>
                <div class="summary-card">
                    {icon_market}
                    <div class="summary-label">Market Value</div>
                    <div class="summary-value">{total_market_value}</div>
                    <div class="summary-subtext">{accounts_subtext}</div>
                </div>
                <div class="summary-card highlight">
                    {icon_pnl}
                    <div class="summary-label">Unrealised P&amp;L</div>
                    <div class="summary-value">{total_pnl}</div>
                    <div class="summary-subtext">{return_subtext}</div>
                </div>
            </div>

            {chart_section}

            <div class="section avoid-break">
                <div class="section-header">Portfolio Holdings</div>
                <div class="section-content">
                    <table>
                        <thead>
                            <tr>
                                <th>Symbol</th>
                                <th style="text-align: right;">Units</th>
                                <th style="text-align: right;">Avg Cost</th>
                                <th style="text-align: right;">Price</th>
                                <th style="text-align: right;">Cost Basis</th>
                                <th style="text-align: right;">Value</th>
                                <th style="text-align: right;">P&amp;L</th>
                                <th style="text-align: right;">Return</th>
                            </tr>
                        </thead>
                        <tbody>
                            {grouped_holdings_rows}
                        </tbody>
                    </table>
                </div>
            </div>
        </div>

        <footer class="footer">
            Personal Finance Report &bull; {as_of_date_formatted} &bull; {total_positions} positions &bull; Generated {generated_at}
        </footer>
    </div>
</body>
</html>
"""


# %% 6. Chart Generation -------------------------------------------------------------------------------------
def generate_expense_bar_chart(
    expenses_by_category: list,
    total_expenses: Decimal,
    width: int = 1050,
    height: int = 400,
) -> str | None:
    """
    Generate a horizontal bar chart showing expense breakdown by category.
    """
    try:
        import plotly.graph_objects as go
    except ImportError:
        return None

    if not expenses_by_category or total_expenses <= 0:
        return None

    # Extract and sort data
    data = []
    for cat in expenses_by_category:
        total = cat.total if hasattr(cat, "total") else cat.get("total", 0)
        if isinstance(total, str):
            total = Decimal(total)
        if total > 0:
            category = cat.category if hasattr(cat, "category") else cat.get("category", "Other")
            data.append((category, float(total)))

    if not data:
        return None

    # Sort by value descending and take top 8
    data.sort(key=lambda x: x[1], reverse=True)
    data = data[:8]

    # Reverse for horizontal bar chart (top item at top)
    data.reverse()

    labels = [_format_category_name(cat) + "   " for cat, _ in data]
    values = [val for _, val in data]
    percentages = [(val / float(total_expenses)) * 100 for val in values]

    # Create horizontal bar chart
    # Reverse colors so darkest at top (largest expense), lightest at bottom (smallest)
    num_bars = len(labels)
    colors = CHART_COLORS[:num_bars][::-1]

    fig = go.Figure(data=[go.Bar(
        y=labels,
        x=values,
        orientation='h',
        marker=dict(
            color=colors,
            cornerradius=16,
        ),
        text=[f"${v:,.0f} ({p:.0f}%)".replace(",", "\u2009") if p >= 3 else f"{p:.0f}%" for v, p in zip(values, percentages)],
        textposition="inside",
        textfont=dict(size=16, color="white", family="Geist Mono, Monaco, monospace"),
        insidetextanchor="end",
    )])

    fig.update_layout(
        showlegend=False,
        margin=dict(l=120, r=10, t=10, b=10),
        width=width,
        height=height,
        font=dict(family="Geist, sans-serif", size=14),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(
            showgrid=False,
            showticklabels=False,
            zeroline=False,
        ),
        yaxis=dict(
            showgrid=False,
            tickfont=dict(size=16, family="Geist, sans-serif"),
        ),
        bargap=0.25,
    )

    return _fig_to_base64(fig, scale=6)


def _fig_to_base64(fig, scale: int = 2) -> str | None:
    """Convert a Plotly figure to a base64-encoded PNG string."""
    try:
        img_bytes = fig.to_image(format="png", scale=scale)
        return base64.b64encode(img_bytes).decode("utf-8")
    except Exception:
        return None


def generate_budget_progress_chart(
    income_comparisons: list,
    expense_comparisons: list,
    savings_comparisons: list,
    width: int = 1050,
    height: int | None = None,
) -> str | None:
    """
    Generate a horizontal bar chart showing budget vs actual progress for each category.

    Creates overlaid bars where translucent bars represent budgeted amounts
    and solid bars represent actual amounts (progress bar style).

    Categories are grouped by type:
    - Blue for income categories
    - Red for expense categories
    - Green for savings categories
    """
    try:
        import plotly.graph_objects as go
    except ImportError:
        return None

    # Build data from individual categories (bottom to top: savings, expenses, income)
    categories = []
    budgeted = []
    actual = []
    bg_colors = []
    fill_colors = []

    # Add savings categories (at bottom)
    for comp in reversed(savings_comparisons):
        cat_name = comp.category.replace("_", " ").title()
        categories.append(cat_name)
        budgeted.append(float(comp.budgeted) if comp.budgeted else 0)
        actual.append(float(comp.actual) if comp.actual else 0)
        bg_colors.append(BUDGET_COLORS["savings_bg"])
        fill_colors.append(BUDGET_COLORS["savings_fill"])

    # Add expense categories (in middle)
    for comp in reversed(expense_comparisons):
        cat_name = comp.category.replace("_", " ").title()
        categories.append(cat_name)
        budgeted.append(float(comp.budgeted) if comp.budgeted else 0)
        actual.append(float(comp.actual) if comp.actual else 0)
        bg_colors.append(BUDGET_COLORS["expenses_bg"])
        fill_colors.append(BUDGET_COLORS["expenses_fill"])

    # Add income categories (at top)
    for comp in reversed(income_comparisons):
        cat_name = comp.category.replace("_", " ").title()
        categories.append(cat_name)
        budgeted.append(float(comp.budgeted) if comp.budgeted else 0)
        actual.append(float(comp.actual) if comp.actual else 0)
        bg_colors.append(BUDGET_COLORS["income_bg"])
        fill_colors.append(BUDGET_COLORS["income_fill"])

    if not categories:
        return None

    # Create labels showing "Actual / Budget"
    labels = []
    for act, bud in zip(actual, budgeted):
        act_str = f"${act:,.0f}".replace(",", "\u2009")
        bud_str = f"${bud:,.0f}".replace(",", "\u2009")
        labels.append(f"{act_str} / {bud_str}")

    # Calculate height based on number of categories (40px per bar + padding)
    if height is None:
        height = max(200, len(categories) * 45 + 40)

    fig = go.Figure()

    # Background bars (budgeted - translucent)
    fig.add_trace(go.Bar(
        y=categories,
        x=budgeted,
        orientation='h',
        marker=dict(
            color=bg_colors,
            cornerradius=16,
        ),
        name="Budgeted",
        showlegend=False,
    ))

    # Foreground bars (actual - solid, overlaid)
    fig.add_trace(go.Bar(
        y=categories,
        x=actual,
        orientation='h',
        marker=dict(
            color=fill_colors,
            cornerradius=16,
        ),
        name="Actual",
        showlegend=False,
        text=labels,
        textposition="inside",
        textfont=dict(size=14, color="white", family="Geist Mono, Monaco, monospace"),
        insidetextanchor="end",
    ))

    fig.update_layout(
        barmode='overlay',
        showlegend=False,
        margin=dict(l=120, r=20, t=10, b=10),
        width=width,
        height=height,
        font=dict(family="Geist, sans-serif", size=12),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(
            showgrid=False,
            showticklabels=False,
            zeroline=False,
        ),
        yaxis=dict(
            showgrid=False,
            tickfont=dict(size=14, family="Geist, sans-serif"),
        ),
        bargap=0.3,
    )

    return _fig_to_base64(fig, scale=6)


def generate_allocation_pie_chart(
    allocation: list[dict],
    width: int = 420,
    height: int = 280,
) -> str | None:
    """
    Generate a donut/pie chart showing portfolio allocation by asset class.
    Returns base64 PNG string or None.
    """
    try:
        import plotly.graph_objects as go
    except ImportError:
        return None

    if not allocation:
        return None

    # Filter out zero-value allocations
    data = [
        (a["asset_class"].replace("_", " ").title(), float(a["cost_basis"]))
        for a in allocation
        if float(a["cost_basis"]) > 0
    ]

    if not data:
        return None

    labels = [label for label, _ in data]
    values = [val for _, val in data]
    num_slices = len(labels)
    colors = CHART_COLORS[:num_slices]

    fig = go.Figure(data=[go.Pie(
        labels=labels,
        values=values,
        hole=0.45,
        marker=dict(colors=colors),
        textinfo="label+percent",
        textposition="outside",
        textfont=dict(size=14, family="Geist, sans-serif"),
        outsidetextfont=dict(size=12, family="Geist, sans-serif"),
        insidetextfont=dict(size=12, family="Geist Mono, Monaco, monospace", color="white"),
        pull=[0.02] * num_slices,
    )])

    fig.update_layout(
        showlegend=False,
        margin=dict(l=40, r=40, t=20, b=20),
        width=width,
        height=height,
        font=dict(family="Geist, sans-serif", size=12),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )

    return _fig_to_base64(fig, scale=6)


# %% 7. Helper Functions -------------------------------------------------------------------------------------
def _format_money(amount: Decimal | str | float | int | None) -> str:
    """Format amount as currency string."""
    if amount is None:
        return "$0.00"
    if isinstance(amount, str):
        amount = Decimal(amount)
    elif isinstance(amount, (float, int)):
        amount = Decimal(str(amount))
    return f"${amount:,.2f}"


def _format_category_name(category: str) -> str:
    """Format category key as readable name."""
    return category.replace("_", " ").title()


def _ordinal(n: int) -> str:
    """Return ordinal string for a number (1st, 2nd, 3rd, etc.)."""
    if 11 <= (n % 100) <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _format_date_long(d: date) -> str:
    """Format date as '1st December 2025'."""
    return f"{_ordinal(d.day)} {d.strftime('%B %Y')}"


def _format_date_short(d: date) -> str:
    """Format date as '01-12-2025'."""
    return d.strftime("%d-%m-%Y")


def _is_full_month(start_date: date, end_date: date) -> bool:
    """Check if the date range covers a working-day month."""
    from utils.dates import is_working_month
    return is_working_month(start_date, end_date)


def _format_period(start_date: date, end_date: date) -> str:
    """Format period, using just month name for full months."""
    if _is_full_month(start_date, end_date):
        return end_date.strftime("%B %Y")
    return f"{_format_date_long(start_date)} to {_format_date_long(end_date)}"


# %% 8. PDFExporter Class ------------------------------------------------------------------------------------
class PDFExporter:
    """Generate PDF financial reports from statement data."""

    def __init__(self, output_dir: Path | str | None = None):
        self.output_dir = Path(output_dir) if output_dir else Path.cwd()
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def generate_balance_sheet(self, balance_sheet: BalanceSheet, include_holdings: bool = False) -> bytes:
        """Generate Balance Sheet PDF (single page)."""
        # Build rows
        assets_rows = self._build_balance_sheet_asset_rows(balance_sheet, include_holdings)
        liabilities_rows = self._build_balance_sheet_liability_rows(balance_sheet)
        equity_rows = self._build_balance_sheet_equity_rows(balance_sheet)

        # Calculate totals
        total_assets = balance_sheet.total_assets
        total_liabilities = balance_sheet.total_liabilities
        total_equity = balance_sheet.total_equity
        net_worth = total_assets - total_liabilities

        # Secondary statistics - count accounts in each section
        def count_section_accounts(section) -> int:
            count = len(section.accounts)
            for group in section.groups:
                count += len(group.accounts)
            return count

        num_assets = count_section_accounts(balance_sheet.assets)
        num_liabilities = count_section_accounts(balance_sheet.liabilities)
        assets_subtext = f"{num_assets} account{'s' if num_assets != 1 else ''}"
        liabilities_subtext = f"{num_liabilities} account{'s' if num_liabilities != 1 else ''}"
        if total_assets > 0:
            debt_ratio = (total_liabilities / total_assets) * 100
            net_worth_subtext = f"Debt Ratio: {debt_ratio:.1f}%"
        else:
            net_worth_subtext = ""

        # Format HTML
        html = BALANCE_SHEET_TEMPLATE.format(
            css=CSS_STYLES,
            logo_html=_get_logo_html(),
            as_of_date=balance_sheet.as_of_date.isoformat(),
            as_of_date_formatted=_format_date_long(balance_sheet.as_of_date),
            generated_at=_format_date_short(datetime.now().date()),
            total_assets=_format_money(total_assets),
            total_liabilities=_format_money(total_liabilities),
            total_equity=_format_money(total_equity),
            net_worth=_format_money(net_worth),
            assets_subtext=assets_subtext,
            liabilities_subtext=liabilities_subtext,
            net_worth_subtext=net_worth_subtext,
            icon_assets=_get_icon_html("assets", COLORS["primary"], "◈"),
            icon_liabilities=_get_icon_html("liabilities", COLORS["primary"], "◇"),
            icon_net_worth=_get_icon_html("net_worth", "#ffffff", "◉"),
            assets_rows=assets_rows,
            liabilities_rows=liabilities_rows,
            equity_rows=equity_rows,
            entry_count=balance_sheet.journal_entry_count,
        )

        return self._html_to_pdf(html)

    def generate_income_statement(self, income_statement: IncomeStatement, include_chart: bool = True) -> bytes:
        """Generate Income Statement PDF (single page)."""
        # Build rows
        income_rows = self._build_category_rows(income_statement.income_by_category)
        expense_rows = self._build_category_rows(income_statement.expenses_by_category)

        # Calculate totals
        total_income = income_statement.total_income
        total_expenses = income_statement.total_expenses
        net_income = income_statement.net_income

        # Net income styling
        net_income_class = "net-income-positive" if net_income >= 0 else "net-income-negative"

        # Secondary statistics
        num_income_cats = len(income_statement.income_by_category)
        num_expense_cats = len(income_statement.expenses_by_category)
        income_subtext = f"{num_income_cats} categor{'ies' if num_income_cats != 1 else 'y'}"
        expenses_subtext = f"{num_expense_cats} categor{'ies' if num_expense_cats != 1 else 'y'}"

        # Savings rate text
        if total_income > 0:
            savings_rate = (net_income / total_income) * 100
            savings_rate_text = f"Savings Rate: {savings_rate:.1f}%"
        else:
            savings_rate_text = ""

        # Generate chart
        chart_section = ""
        if include_chart:
            bar_chart = generate_expense_bar_chart(
                income_statement.expenses_by_category,
                total_expenses,
            )
            if bar_chart:
                chart_section = f"""
                <div class="chart-container">
                    <div class="chart-title">Expense Breakdown</div>
                    <img class="chart-image" src="data:image/png;base64,{bar_chart}" alt="Expense Breakdown">
                </div>
                """

        # Gifts note
        gifts_note = ""
        if hasattr(income_statement, "gifts_excluded") and income_statement.gifts_excluded > 0:
            gifts_note = f" &bull; Gifts excluded: {_format_money(income_statement.gifts_excluded)}"

        # Period formatting
        period = f"{income_statement.start_date.isoformat()} to {income_statement.end_date.isoformat()}"
        period_formatted = _format_period(income_statement.start_date, income_statement.end_date)

        # Format HTML
        html = INCOME_STATEMENT_TEMPLATE.format(
            css=CSS_STYLES,
            logo_html=_get_logo_html(),
            period=period,
            period_formatted=period_formatted,
            generated_at=_format_date_short(datetime.now().date()),
            total_income=_format_money(total_income),
            total_expenses=_format_money(total_expenses),
            net_income=_format_money(net_income),
            net_income_class=net_income_class,
            income_subtext=income_subtext,
            expenses_subtext=expenses_subtext,
            savings_rate_text=savings_rate_text,
            icon_income=_get_icon_html("income", COLORS["primary"], "▲"),
            icon_expenses=_get_icon_html("expenses", COLORS["primary"], "▼"),
            icon_net_income=_get_icon_html("net_income", "#ffffff", "●"),
            chart_section=chart_section,
            income_rows=income_rows,
            expense_rows=expense_rows,
            entry_count=income_statement.journal_entry_count,
            gifts_note=gifts_note,
        )

        return self._html_to_pdf(html)

    def generate_budget_comparison(self, comparison) -> bytes:
        """Generate Budget Comparison PDF (single page)."""
        budget = comparison.budget

        # Build rows with category-specific progress bar colors
        income_rows = self._build_budget_comparison_rows(comparison.income_comparisons, category_type="income")
        expense_rows = self._build_budget_comparison_rows(comparison.expense_comparisons, category_type="expenses")
        savings_rows = self._build_budget_comparison_rows(comparison.savings_comparisons, category_type="savings")

        # Build savings section HTML for left column (only if there are savings comparisons)
        savings_section_left = ""
        if comparison.savings_comparisons:
            savings_section_left = f"""
                    <div class="section avoid-break" style="margin-top: 16px;">
                        <div class="section-header">Savings</div>
                        <div class="section-content">
                            <table class="budget-table">
                                <colgroup>
                                    <col style="width: 22%;">
                                    <col style="width: 18%;">
                                    <col style="width: 18%;">
                                    <col style="width: 20%;">
                                    <col style="width: 22%;">
                                </colgroup>
                                <thead>
                                    <tr>
                                        <th>Category</th>
                                        <th>Budget</th>
                                        <th>Actual</th>
                                        <th>Progress</th>
                                        <th>Remaining</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {savings_rows}
                                </tbody>
                            </table>
                            <div class="section-total">
                                <span>Total Savings</span>
                                <span>{_format_money(comparison.total_savings_actual)}</span>
                            </div>
                        </div>
                    </div>
            """

        # Period formatting
        period = f"{budget.year}-{budget.month:02d}"
        period_formatted = _format_period(comparison.period_start, comparison.period_end)

        # Format HTML
        html = BUDGET_COMPARISON_TEMPLATE.format(
            css=CSS_STYLES,
            period=period,
            period_formatted=period_formatted,
            generated_at=_format_date_short(datetime.now().date()),
            total_income_budgeted=_format_money(comparison.total_income_budgeted),
            total_income_actual=_format_money(comparison.total_income_actual),
            total_expenses_budgeted=_format_money(comparison.total_expenses_budgeted),
            total_expenses_actual=_format_money(comparison.total_expenses_actual),
            total_savings_budgeted=_format_money(comparison.total_savings_budgeted),
            total_savings_actual=_format_money(comparison.total_savings_actual),
            savings_section_left=savings_section_left,
            icon_income=_get_icon_html("income", COLORS["primary"], "▲"),
            icon_expenses=_get_icon_html("expenses", COLORS["primary"], "▼"),
            icon_net_income=_get_icon_html("net_income", "#ffffff", "●"),
            income_rows=income_rows,
            expense_rows=expense_rows,
            days_elapsed=comparison.days_elapsed,
            days_in_month=comparison.days_in_month,
        )

        return self._html_to_pdf(html)

    def generate_investment_report(
        self,
        report_data: dict,
        as_of_date: date,
        include_chart: bool = True,
    ) -> bytes:
        """Generate Investment Report PDF."""
        total_cost = report_data["total_cost_basis"]
        total_market = report_data["total_market_value"]
        total_pnl = report_data["total_unrealized_gain"]
        total_positions = report_data["total_positions"]
        num_accounts = len(report_data["accounts"])

        # Return percentage
        if total_cost > ZERO:
            return_pct = float(total_pnl / total_cost * 100)
            return_subtext = f"Return: {return_pct:+.1f}%"
        else:
            return_subtext = ""

        positions_subtext = f"{total_positions} position{'s' if total_positions != 1 else ''}"
        accounts_subtext = f"{num_accounts} account{'s' if num_accounts != 1 else ''}"

        # P&L formatting with sign
        if total_pnl >= ZERO:
            total_pnl_str = f"+{_format_money(total_pnl)}"
        else:
            total_pnl_str = f"-{_format_money(abs(total_pnl))}"

        # Generate allocation chart
        chart_section = ""
        if include_chart and report_data["allocation"]:
            pie_chart = generate_allocation_pie_chart(report_data["allocation"])
            if pie_chart:
                chart_section = f"""
                <div class="chart-container">
                    <div class="chart-title">Portfolio Allocation</div>
                    <img class="chart-image" src="data:image/png;base64,{pie_chart}" alt="Portfolio Allocation">
                </div>
                """

        # Flatten all holdings across all accounts and group by asset_class
        from collections import defaultdict
        groups: dict[str, list[dict]] = defaultdict(list)

        for account in report_data["accounts"]:
            for h in account["holdings"]:
                groups[h["asset_class"]].append(h)

        # Sort groups by total cost basis descending
        def _group_cost(asset_class: str) -> Decimal:
            return sum(Decimal(h["cost_basis_raw"]) for h in groups[asset_class])

        sorted_classes = sorted(groups.keys(), key=_group_cost, reverse=True)

        # Build grouped rows
        mono = "font-family: 'Geist Mono', Monaco, monospace;"
        right_mono = f'style="text-align: right; {mono}"'
        grouped_rows: list[str] = []

        for asset_class in sorted_classes:
            holdings_list = groups[asset_class]
            # Sort holdings within group by cost basis descending
            holdings_list.sort(key=lambda h: Decimal(h["cost_basis_raw"]), reverse=True)

            # Group totals
            grp_cost = sum(Decimal(h["cost_basis_raw"]) for h in holdings_list)
            grp_market = sum(Decimal(h["market_value_raw"]) for h in holdings_list)
            grp_pnl = grp_market - grp_cost
            grp_return = float(grp_pnl / grp_cost * 100) if grp_cost > ZERO else 0.0

            # Group header row with totals
            label = asset_class.replace("_", " ").title()
            if grp_pnl >= ZERO:
                grp_pnl_str = f"+{_format_money(grp_pnl)}"
            else:
                grp_pnl_str = f"-{_format_money(abs(grp_pnl))}"

            grouped_rows.append(
                f'<tr class="row-group-header">'
                f"<td>{label}</td>"
                f'<td {right_mono}></td>'
                f'<td {right_mono}></td>'
                f'<td {right_mono}></td>'
                f'<td {right_mono}>{_format_money(grp_cost)}</td>'
                f'<td {right_mono}>{_format_money(grp_market)}</td>'
                f'<td {right_mono}>{grp_pnl_str}</td>'
                f'<td {right_mono}>{grp_return:+.1f}%</td>'
                f"</tr>"
            )

            # Individual holding rows
            for h in holdings_list:
                symbol = h["symbol"]
                units = Decimal(h["units_raw"])
                cost_basis_raw = Decimal(h["cost_basis_raw"])
                market_value_raw = Decimal(h["market_value_raw"])
                unrealized_gain = h["unrealized_gain"]
                return_pct_raw = h["return_pct_raw"]

                avg_cost = (cost_basis_raw / units).quantize(Decimal("0.01")) if units > ZERO else ZERO
                current_price_str = _format_money(Decimal(h["current_price_raw"])) if h.get("current_price_raw") else "N/A"

                if unrealized_gain > ZERO:
                    pnl_class = "money-positive"
                    pnl_str = f"+{_format_money(unrealized_gain)}"
                elif unrealized_gain < ZERO:
                    pnl_class = "money-negative"
                    pnl_str = f"-{_format_money(abs(unrealized_gain))}"
                else:
                    pnl_class = ""
                    pnl_str = _format_money(ZERO)

                return_str = f"{return_pct_raw:+.1f}%"

                grouped_rows.append(
                    f"<tr>"
                    f"<td>{symbol}</td>"
                    f'<td {right_mono}>{units:,.4f}</td>'
                    f'<td {right_mono}>{_format_money(avg_cost)}</td>'
                    f'<td {right_mono}>{current_price_str}</td>'
                    f'<td {right_mono}>{_format_money(cost_basis_raw)}</td>'
                    f'<td {right_mono}>{_format_money(market_value_raw)}</td>'
                    f'<td {right_mono} class="{pnl_class}">{pnl_str}</td>'
                    f'<td {right_mono} class="{pnl_class}">{return_str}</td>'
                    f"</tr>"
                )

        # Grand total row
        if total_pnl >= ZERO:
            grand_pnl_str = f"+{_format_money(total_pnl)}"
        else:
            grand_pnl_str = f"-{_format_money(abs(total_pnl))}"

        grand_return = float(total_pnl / total_cost * 100) if total_cost > ZERO else 0.0

        grouped_rows.append(
            f'<tr class="row-total">'
            f"<td>GRAND TOTAL</td>"
            f'<td {right_mono}></td>'
            f'<td {right_mono}></td>'
            f'<td {right_mono}></td>'
            f'<td {right_mono}>{_format_money(total_cost)}</td>'
            f'<td {right_mono}>{_format_money(total_market)}</td>'
            f'<td {right_mono}>{grand_pnl_str}</td>'
            f'<td {right_mono}>{grand_return:+.1f}%</td>'
            f"</tr>"
        )

        # Format HTML
        html = INVESTMENT_REPORT_TEMPLATE.format(
            css=CSS_STYLES,
            as_of_date=as_of_date.isoformat(),
            as_of_date_formatted=_format_date_long(as_of_date),
            generated_at=_format_date_short(datetime.now().date()),
            total_cost_basis=_format_money(total_cost),
            total_market_value=_format_money(total_market),
            total_pnl=total_pnl_str,
            positions_subtext=positions_subtext,
            accounts_subtext=accounts_subtext,
            return_subtext=return_subtext,
            icon_invested=_get_icon_html("assets", COLORS["primary"], "◈"),
            icon_market=_get_icon_html("net_worth", COLORS["primary"], "◉"),
            icon_pnl=_get_icon_html("income", "#ffffff", "▲"),
            chart_section=chart_section,
            grouped_holdings_rows="\n".join(grouped_rows),
            total_positions=total_positions,
        )

        return self._html_to_pdf(html)

    def save(self, pdf_bytes: bytes, filename: str) -> Path:
        """Save PDF bytes to file."""
        output_path = self.output_dir / filename
        output_path.write_bytes(pdf_bytes)
        return output_path

    # --------------------------------------------------------------------------------------------------------
    # Private Methods
    # --------------------------------------------------------------------------------------------------------

    def _html_to_pdf(self, html: str) -> bytes:
        """Convert HTML string to PDF bytes using WeasyPrint."""
        try:
            from weasyprint import HTML
        except ImportError as e:
            raise ImportError(
                "WeasyPrint is required for PDF generation. "
                "Install with: pip install 'personal-finance[reports]'"
            ) from e

        pdf_buffer = BytesIO()
        HTML(string=html).write_pdf(pdf_buffer)
        return pdf_buffer.getvalue()

    def _build_balance_sheet_asset_rows(self, balance_sheet: BalanceSheet, include_holdings: bool) -> str:
        """Build HTML table rows for assets section."""
        rows = []

        if hasattr(balance_sheet.assets, "groups") and balance_sheet.assets.groups:
            groups = list(balance_sheet.assets.groups)
            for g_idx, group in enumerate(groups):
                # Group header with name on left and subtotal on right
                subtotal = _format_money(group.subtotal)
                rows.append(f'<tr class="row-group-header"><td>{group.name}</td><td>{subtotal}</td></tr>')

                # Account rows
                accounts = list(group.accounts)
                for i, acc in enumerate(accounts):
                    acc_name = acc.account_name
                    balance = _format_money(acc.balance)
                    rows.append(f'<tr class="row-indent"><td>{acc_name}</td><td>{balance}</td></tr>')

                    # Holdings
                    if include_holdings and hasattr(acc, "holdings") and acc.holdings:
                        for h in acc.holdings:
                            h_desc = f"{h.symbol}"
                            if hasattr(h, "units") and h.units > 0:
                                h_desc += f" ({h.units:,.2f})"
                            h_value = _format_money(h.cost_basis)
                            rows.append(f'<tr class="holding-row"><td>{h_desc}</td><td>{h_value}</td></tr>')

        elif hasattr(balance_sheet.assets, "accounts") and balance_sheet.assets.accounts:
            accounts = list(balance_sheet.assets.accounts)
            for i, acc in enumerate(accounts):
                acc_name = acc.account_name
                balance = _format_money(acc.balance)
                rows.append(f'<tr><td>{acc_name}</td><td>{balance}</td></tr>')

        return "\n".join(rows)

    def _build_balance_sheet_liability_rows(self, balance_sheet: BalanceSheet) -> str:
        """Build HTML table rows for liabilities section."""
        rows = []

        if hasattr(balance_sheet.liabilities, "accounts") and balance_sheet.liabilities.accounts:
            for acc in balance_sheet.liabilities.accounts:
                acc_name = acc.account_name
                balance = _format_money(acc.balance)
                rows.append(f'<tr><td>{acc_name}</td><td>{balance}</td></tr>')
        else:
            rows.append('<tr><td colspan="2" style="color: #6c757d; font-style: italic; font-size: 8px;">None</td></tr>')

        return "\n".join(rows)

    def _build_balance_sheet_equity_rows(self, balance_sheet: BalanceSheet) -> str:
        """Build HTML table rows for equity section."""
        rows = []

        if hasattr(balance_sheet.equity, "accounts") and balance_sheet.equity.accounts:
            for acc in balance_sheet.equity.accounts:
                acc_name = acc.account_name
                balance = _format_money(acc.balance)
                rows.append(f'<tr><td>{acc_name}</td><td>{balance}</td></tr>')
        else:
            rows.append('<tr><td colspan="2" style="color: #6c757d; font-style: italic; font-size: 8px;">None</td></tr>')

        return "\n".join(rows)

    def _build_category_rows(
        self,
        categories: list,
    ) -> str:
        """Build HTML table rows for income/expense categories."""
        rows = []

        if categories:
            # Filter to only categories with positive totals
            valid_cats = []
            for cat in categories:
                cat_total = cat.total if hasattr(cat, "total") else Decimal(str(cat.get("total", 0)))
                if cat_total > 0:
                    valid_cats.append(cat)

            for cat in valid_cats:
                cat_name = cat.category if hasattr(cat, "category") else cat.get("category", "Unknown")
                cat_total = cat.total if hasattr(cat, "total") else Decimal(str(cat.get("total", 0)))
                name = _format_category_name(cat_name)
                amount = _format_money(cat_total)
                rows.append(f'<tr><td>{name}</td><td>{amount}</td></tr>')

            if not valid_cats:
                rows.append('<tr><td colspan="2" style="color: #6c757d; font-style: italic; font-size: 8px;">None</td></tr>')
        else:
            rows.append('<tr><td colspan="2" style="color: #6c757d; font-style: italic; font-size: 8px;">None</td></tr>')

        return "\n".join(rows)

    def _build_budget_comparison_rows(
        self,
        comparisons: list,
        category_type: str = "expenses",  # "income", "expenses", or "savings"
    ) -> str:
        """Build HTML table rows for budget comparison with inline progress bars."""
        rows = []

        if not comparisons:
            rows.append('<tr><td colspan="5" style="color: #6c757d; font-style: italic; font-size: 8px;">None</td></tr>')
            return "\n".join(rows)

        for comp in comparisons:
            cat_name = _format_category_name(comp.category)

            budgeted = _format_money(comp.budgeted)
            actual = _format_money(comp.actual)

            # Calculate progress percentage (capped at 100% for visual)
            if comp.budgeted > ZERO:
                progress_pct = min(100, float(comp.actual / comp.budgeted) * 100)
            else:
                progress_pct = 100 if comp.actual > ZERO else 0

            # Generate progress bar HTML
            progress_bar = (
                f'<td class="progress-cell">'
                f'<div class="progress-bar progress-bar-{category_type}">'
                f'<div class="progress-bar-fill" style="width: {progress_pct:.0f}%;"></div>'
                f'</div></td>'
            )

            # Variance formatting with category-specific colors
            variance = comp.variance
            if variance > ZERO:
                var_class = f"remaining-{category_type}-positive"
                var_str = _format_money(variance)
            elif variance < ZERO:
                var_class = f"remaining-{category_type}-negative"
                var_str = f"-{_format_money(abs(variance))}"
            else:
                var_class = ""
                var_str = _format_money(ZERO)

            rows.append(
                f'<tr><td>{cat_name}</td><td>{budgeted}</td><td>{actual}</td>'
                f'{progress_bar}<td class="{var_class}">{var_str}</td></tr>'
            )

        return "\n".join(rows)


# %% 9. Convenience Functions --------------------------------------------------------------------------------
def export_balance_sheet_pdf(
    balance_sheet: BalanceSheet,
    output_path: Path | str,
    include_holdings: bool = False,
) -> Path:
    """Export Balance Sheet to PDF file."""
    output_path = Path(output_path)
    exporter = PDFExporter(output_dir=output_path.parent)
    pdf_bytes = exporter.generate_balance_sheet(balance_sheet, include_holdings)
    return exporter.save(pdf_bytes, output_path.name)


def export_income_statement_pdf(
    income_statement: IncomeStatement,
    output_path: Path | str,
    include_chart: bool = True,
) -> Path:
    """Export Income Statement to PDF file."""
    output_path = Path(output_path)
    exporter = PDFExporter(output_dir=output_path.parent)
    pdf_bytes = exporter.generate_income_statement(income_statement, include_chart)
    return exporter.save(pdf_bytes, output_path.name)


def export_budget_comparison_pdf(
    comparison: BudgetComparison,
    output_path: Path | str,
) -> Path:
    """Export Budget Comparison to PDF file."""
    output_path = Path(output_path)
    exporter = PDFExporter(output_dir=output_path.parent)
    pdf_bytes = exporter.generate_budget_comparison(comparison)
    return exporter.save(pdf_bytes, output_path.name)


def export_investment_report_pdf(
    report_data: dict,
    as_of_date: date,
    output_path: Path | str,
    include_chart: bool = True,
) -> Path:
    """Export Investment Report to PDF file."""
    output_path = Path(output_path)
    exporter = PDFExporter(output_dir=output_path.parent)
    pdf_bytes = exporter.generate_investment_report(report_data, as_of_date, include_chart)
    return exporter.save(pdf_bytes, output_path.name)
