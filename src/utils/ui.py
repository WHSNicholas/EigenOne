# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                                    Utilities - UI                                                    #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Terminal UI utilities for consistent display across all scripts.

This module provides standardised formatting functions, box drawing helpers, progress indicators,
and status messages for a cohesive command-line experience.

Components
----------
Box Drawing
    Header boxes, section boxes, and dividers for visual structure.
Status Indicators
    Consistent icons for success, warning, error, info, and pending states.
Progress Output
    Step indicators, progress bars, and summary tables.
Prompts
    Interactive input helpers with consistent styling.

Example
-------
    from utils.ui import Console

    console = Console()
    console.header("Import Bank Statements")
    console.section("Loading Configuration")
    console.success("Loaded 3 accounts")
    console.divider()
"""

from decimal import Decimal
from pathlib import Path
from typing import Any


# ================================================================================================================== #
#                                                     CONSTANTS                                                       #
# ================================================================================================================== #

# Box drawing characters (double-line)
BOX_H = "═"
BOX_V = "║"
BOX_TL = "╔"
BOX_TR = "╗"
BOX_BL = "╚"
BOX_BR = "╝"
BOX_VL = "╠"
BOX_VR = "╣"
BOX_T = "╦"
BOX_B = "╩"
BOX_CROSS = "╬"

# Box drawing characters (single-line)
LINE_H = "─"
LINE_V = "│"
LINE_TL = "┌"
LINE_TR = "┐"
LINE_BL = "└"
LINE_BR = "┘"

# Status icons
ICON_OK = "✓"
ICON_WARN = "⚠"
ICON_ERROR = "✗"
ICON_INFO = "ℹ"
ICON_PENDING = "○"
ICON_ARROW = "→"
ICON_BULLET = "•"
ICON_HINT = "💡"

# Back sentinel
BACK = "__BACK__"

# Default widths
DEFAULT_WIDTH = 72
INDENT = "  "


# ================================================================================================================== #
#                                                   CONSOLE CLASS                                                     #
# ================================================================================================================== #

class Console:
    """
    Terminal output helper for consistent CLI formatting.

    Provides methods for headers, sections, status messages, tables, and
    interactive prompts with consistent visual styling.

    Attributes
    ----------
    width : int
        Default width for boxes and dividers (default: 72).
    quiet : bool
        If True, suppress non-essential output.
    verbose : bool
        If True, show additional detail.

    Example
    -------
        console = Console(width=80)
        console.header("My Script")
        console.section("Processing")
        console.success("Done!")
    """

    def __init__(self, width: int = DEFAULT_WIDTH, quiet: bool = False, verbose: bool = False):
        """
        Initialize console with formatting options.

        Parameters
        ----------
        width : int
            Default width for boxes and dividers.
        quiet : bool
            Suppress non-essential output.
        verbose : bool
            Show additional detail.
        """
        self.width = width
        self.quiet = quiet
        self.verbose = verbose

    # ============================================================================================================== #
    #                                                    HEADERS                                                      #
    # ============================================================================================================== #

    def header(self, title: str, subtitle: str | None = None) -> None:
        """
        Print a double-line header box.

        Parameters
        ----------
        title : str
            Main title text (centered).
        subtitle : str, optional
            Subtitle text (centered below title).
        """
        inner_width = self.width - 2
        print()
        print(f"{BOX_TL}{BOX_H * inner_width}{BOX_TR}")
        print(f"{BOX_V}{title.center(inner_width)}{BOX_V}")
        if subtitle:
            print(f"{BOX_V}{subtitle.center(inner_width)}{BOX_V}")
        print(f"{BOX_BL}{BOX_H * inner_width}{BOX_BR}")
        print()

    def subheader(self, title: str) -> None:
        """
        Print a section subheader with horizontal rules.

        Parameters
        ----------
        title : str
            Subheader text.
        """
        inner_width = self.width - 2
        print()
        print(f"{BOX_VL}{BOX_H * inner_width}{BOX_VR}")
        print(f"{INDENT}{title}")
        print(f"{BOX_VL}{BOX_H * inner_width}{BOX_VR}")

    def section(self, title: str) -> None:
        """
        Print a section header with tree-style box.

        Parameters
        ----------
        title : str
            Section title.
        """
        print(f"\n{LINE_TL}{LINE_H} {title}")

    def section_end(self) -> None:
        """Print section closing bracket."""
        print(f"{LINE_BL}{LINE_H}")

    def section_item(self, text: str, last: bool = False) -> None:
        """
        Print an item within a section.

        Parameters
        ----------
        text : str
            Item text.
        last : bool
            If True, use corner bracket instead of tee.
        """
        prefix = LINE_BL if last else LINE_V
        print(f"{prefix}{INDENT}{text}")

    # ============================================================================================================== #
    #                                                STATUS MESSAGES                                                  #
    # ============================================================================================================== #

    def success(self, message: str, indent: int = 1) -> None:
        """Print a success message with checkmark icon."""
        prefix = INDENT * indent
        print(f"{prefix}{ICON_OK} {message}")

    def warning(self, message: str, indent: int = 1) -> None:
        """Print a warning message with warning icon."""
        prefix = INDENT * indent
        print(f"{prefix}{ICON_WARN} {message}")

    def error(self, message: str, indent: int = 1) -> None:
        """Print an error message with error icon."""
        prefix = INDENT * indent
        print(f"{prefix}{ICON_ERROR} {message}")

    def info(self, message: str, indent: int = 1) -> None:
        """Print an info message with info icon."""
        prefix = INDENT * indent
        print(f"{prefix}{ICON_INFO} {message}")

    def pending(self, message: str, indent: int = 1) -> None:
        """Print a pending/skipped message with circle icon."""
        prefix = INDENT * indent
        print(f"{prefix}{ICON_PENDING} {message}")

    def hint(self, message: str) -> None:
        """Print a hint/tip message with lightbulb icon."""
        print(f"\n{ICON_HINT} {message}")

    def next_step(self, command: str, description: str = "") -> None:
        """Print a next step suggestion with arrow icon."""
        if description:
            print(f"{INDENT}{ICON_ARROW} {description}: {command}")
        else:
            print(f"{INDENT}{ICON_ARROW} Next: {command}")

    def bullet(self, message: str, indent: int = 2) -> None:
        """Print a bullet point item."""
        prefix = INDENT * indent
        print(f"{prefix}{ICON_BULLET} {message}")

    def text(self, message: str, indent: int = 1) -> None:
        """Print plain indented text."""
        prefix = INDENT * indent
        print(f"{prefix}{message}")

    def blank(self) -> None:
        """Print a blank line."""
        print()

    # ============================================================================================================== #
    #                                                   TREE OUTPUT                                                   #
    # ============================================================================================================== #

    def tree_start(self, title: str) -> None:
        """Start a tree-style output block."""
        print(f"{LINE_TL}{LINE_H} {title}")

    def tree_item(self, text: str, indent: int = 0) -> None:
        """Print a tree item with vertical connector."""
        prefix = LINE_V + (INDENT * (indent + 1))
        print(f"{prefix}{text}")

    def tree_branch(self, title: str, indent: int = 0) -> None:
        """Print a tree branch header."""
        prefix = LINE_V + (INDENT * indent)
        print(f"{prefix}{LINE_TL}{LINE_H} {title}")

    def tree_branch_item(self, text: str, indent: int = 1) -> None:
        """Print an item within a tree branch."""
        prefix = LINE_V + (INDENT * indent) + LINE_V + INDENT
        print(f"{prefix}{text}")

    def tree_branch_end(self, indent: int = 0) -> None:
        """Close a tree branch."""
        prefix = LINE_V + (INDENT * indent)
        print(f"{prefix}{LINE_BL}{LINE_H}")

    def tree_end(self) -> None:
        """Close a tree-style output block."""
        print(f"{LINE_BL}{LINE_H}")

    # ============================================================================================================== #
    #                                                     TABLES                                                      #
    # ============================================================================================================== #

    def summary_box(self, title: str, items: list[tuple[str, str]], min_width: int | None = None) -> None:
        """
        Print a summary box with label-value pairs.

        Parameters
        ----------
        title : str
            Box title.
        items : list[tuple[str, str]]
            List of (label, value) tuples.
        min_width : int, optional
            Minimum box width. Auto-calculated if not provided.
        """
        if not items:
            return

        # Calculate required width based on content
        max_label_len = max(len(str(label)) for label, _ in items)
        max_value_len = max(len(str(value)) for _, value in items)
        title_len = len(title)

        # Content width: padding + label + gap + value + padding
        content_width = 2 + max_label_len + 4 + max_value_len + 2

        # Use the larger of: title width, content width, min_width, or default
        inner_width = max(
            title_len + 4,
            content_width,
            (min_width - 2) if min_width else 0,
            self.width - 2
        )

        print()
        print(f"{BOX_TL}{BOX_H * inner_width}{BOX_TR}")
        print(f"{BOX_V}{title.center(inner_width)}{BOX_V}")
        print(f"{BOX_VL}{BOX_H * inner_width}{BOX_VR}")

        for label, value in items:
            label_str = str(label)
            value_str = str(value)
            # Calculate gap between label and value
            gap = inner_width - 4 - len(label_str) - len(value_str)
            content = f"  {label_str}{' ' * gap}{value_str}  "
            print(f"{BOX_V}{content}{BOX_V}")

        print(f"{BOX_BL}{BOX_H * inner_width}{BOX_BR}")

    def key_value_table(self, items: list[tuple[str, str]], indent: int = 1) -> None:
        """
        Print a simple key-value table without box borders.

        Parameters
        ----------
        items : list[tuple[str, str]]
            List of (label, value) tuples.
        indent : int
            Indentation level.
        """
        if not items:
            return

        max_label = max(len(str(label)) for label, _ in items)
        prefix = INDENT * indent

        for label, value in items:
            print(f"{prefix}{str(label):<{max_label}}  {value}")

    def stat(self, label: str, value: Any, indent: int = 1, label_width: int = 30) -> None:
        """
        Print a statistic line with label and value.

        Parameters
        ----------
        label : str
            Statistic label.
        value : Any
            Statistic value (will be converted to string).
        indent : int
            Indentation level.
        label_width : int
            Width for label column.
        """
        prefix = INDENT * indent
        print(f"{prefix}{label:<{label_width}} {value}")

    def stat_line(self, label: str, value: Any, icon: str = "", label_width: int = 28, value_width: int = 12) -> None:
        """
        Print a formatted statistic line with optional icon.

        Parameters
        ----------
        label : str
            Statistic label.
        value : Any
            Statistic value.
        icon : str
            Optional icon prefix.
        label_width : int
            Width for label column.
        value_width : int
            Width for value column.
        """
        icon_str = f"{icon} " if icon else "  "
        print(f"{icon_str}{label:<{label_width}} {str(value):>{value_width}}")

    def divider(self, char: str = LINE_H, indent: int = 1, width: int | None = None) -> None:
        """Print a horizontal divider line."""
        prefix = INDENT * indent
        line_width = (width or self.width) - len(prefix) - 2
        print(f"{prefix}{char * line_width}")

    def table_row(self, columns: list[str], widths: list[int], indent: int = 2) -> None:
        """
        Print a table row with specified column widths.

        Parameters
        ----------
        columns : list[str]
            Column values.
        widths : list[int]
            Width for each column.
        indent : int
            Indentation level.
        """
        prefix = INDENT * indent
        cells = [f"{col:<{w}}" if i == 0 else f"{col:>{w}}" for i, (col, w) in enumerate(zip(columns, widths))]
        print(f"{prefix}{' '.join(cells)}")

    # ============================================================================================================== #
    #                                                    PROMPTS                                                      #
    # ============================================================================================================== #

    def prompt_text(self, label: str, default: str = "", allow_back: bool = False) -> str:
        """
        Prompt for text input.

        Parameters
        ----------
        label : str
            Prompt label.
        default : str
            Default value shown in brackets.
        allow_back : bool
            If True, typing 'back' returns BACK sentinel.

        Returns
        -------
        str
            User input, default if empty, or BACK sentinel.
        """
        back_hint = " (or 'back')" if allow_back else ""
        suffix = f" [{default}]" if default else ""
        response = input(f"{INDENT}{label}{suffix}{back_hint}: ").strip()
        if allow_back and response.lower() in ("b", "back"):
            return BACK
        return response if response else default

    def prompt_choice(self, label: str, choices: list[str], allow_empty: bool = True,
                       allow_back: bool = False) -> str | None:
        """
        Prompt for selection from a list.

        Parameters
        ----------
        label : str
            Prompt label.
        choices : list[str]
            Available choices.
        allow_empty : bool
            Allow skipping with empty input.
        allow_back : bool
            If True, show back option and return BACK sentinel when selected.

        Returns
        -------
        str | None
            Selected choice, None if skipped, or BACK sentinel.
        """
        print(f"\n{INDENT}{label}")
        for i, choice in enumerate(choices, 1):
            print(f"{INDENT}{INDENT}{i:>2}. {choice}")
        if allow_back:
            print(f"{INDENT}{INDENT} b. back")

        while True:
            response = input(f"{INDENT}Enter number (1-{len(choices)}): ").strip()

            if allow_back and response.lower() in ("b", "back"):
                return BACK

            if not response and allow_empty:
                return None

            try:
                idx = int(response)
                if 1 <= idx <= len(choices):
                    return choices[idx - 1]
            except ValueError:
                if response in choices:
                    return response

            print(f"{INDENT}{ICON_WARN} Invalid choice. Enter 1-{len(choices)}.")

    def prompt_yes_no(self, label: str, default: bool = True) -> bool:
        """
        Prompt for yes/no confirmation.

        Parameters
        ----------
        label : str
            Prompt label.
        default : bool
            Default value if user presses Enter.

        Returns
        -------
        bool
            True for yes, False for no.
        """
        suffix = " [Y/n]" if default else " [y/N]"
        response = input(f"{label}{suffix}: ").strip().lower()

        if not response:
            return default

        return response in ("y", "yes", "1", "true")

    def prompt_continue(self, message: str = "Continue?", default: bool = True) -> bool:
        """Prompt to continue with default yes."""
        return self.prompt_yes_no(f"\n{INDENT}{message}", default=default)

    def prompt_action(self, message: str = "Next?", allow_back: bool = False) -> str:
        """
        Prompt for next action: continue, back, or stop.

        Parameters
        ----------
        message : str
            Prompt message.
        allow_back : bool
            If True, show and accept back option.

        Returns
        -------
        str
            "continue", "back", or "stop".
        """
        options = "[Enter] next"
        if allow_back:
            options += "  [b] back"
        options += "  [q] quit"
        response = input(f"\n{INDENT}{message} ({options}): ").strip().lower()
        if response in ("b", "back") and allow_back:
            return "back"
        if response in ("q", "quit", "n", "no"):
            return "stop"
        return "continue"


# ================================================================================================================== #
#                                                 FORMATTING HELPERS                                                  #
# ================================================================================================================== #

def fmt_money(amount: Decimal | str | float | None, width: int = 14, signed: bool = False) -> str:
    """
    Format a money amount with consistent width and alignment.

    Parameters
    ----------
    amount : Decimal | str | float | None
        The amount to format.
    width : int
        Total width including dollar sign.
    signed : bool
        If True, include +/- sign.

    Returns
    -------
    str
        Formatted string like "$   1,234.56" or "+$  1,234.56".
    """
    if amount is None:
        return " " * width

    if isinstance(amount, str):
        amount = Decimal(amount)
    elif isinstance(amount, float):
        amount = Decimal(str(amount))

    if signed:
        sign = "+" if amount >= 0 else ""
        return f"{sign}${amount:>{width - 2},.2f}"
    return f"${amount:>{width - 1},.2f}"


def fmt_count(count: int, width: int = 8) -> str:
    """
    Format a count with consistent width and thousand separators.

    Parameters
    ----------
    count : int
        The count to format.
    width : int
        Total width.

    Returns
    -------
    str
        Right-aligned string like "   1,234".
    """
    return f"{count:>{width},}"


def fmt_label(label: str, width: int = 28) -> str:
    """
    Format a label with consistent width, left-aligned.

    Parameters
    ----------
    label : str
        The label text.
    width : int
        Total width.

    Returns
    -------
    str
        Left-aligned padded string.
    """
    return f"{label:<{width}}"


def fmt_pct(value: float, width: int = 8) -> str:
    """
    Format a percentage with consistent width.

    Parameters
    ----------
    value : float
        Percentage value (0-100 scale).
    width : int
        Total width including percent sign.

    Returns
    -------
    str
        Right-aligned string like "  45.6%".
    """
    return f"{value:>{width - 1}.1f}%"


def fmt_date(d) -> str:
    """Format a date as YYYY-MM-DD string."""
    if d is None:
        return "—"
    if hasattr(d, "isoformat"):
        return d.isoformat()
    return str(d)


def truncate(text: str, max_length: int, suffix: str = "...") -> str:
    """
    Truncate text to maximum length with suffix.

    Parameters
    ----------
    text : str
        Text to truncate.
    max_length : int
        Maximum total length including suffix.
    suffix : str
        Suffix to append if truncated.

    Returns
    -------
    str
        Truncated text or original if shorter.
    """
    if len(text) <= max_length:
        return text
    return text[: max_length - len(suffix)] + suffix


def truncate_path(path: str | Path, max_length: int = 50) -> str:
    """
    Truncate a file path, preserving the filename.

    Parameters
    ----------
    path : str | Path
        File path to truncate.
    max_length : int
        Maximum total length.

    Returns
    -------
    str
        Truncated path like "...cts/Personal-Finance/data/file.json".
    """
    path_str = str(path)
    if len(path_str) <= max_length:
        return path_str

    # Try to preserve filename
    parts = path_str.split("/")
    filename = parts[-1]

    if len(filename) >= max_length - 4:
        return "..." + filename[-(max_length - 3):]

    # Build path from end until we hit limit
    result_parts = [filename]
    remaining = max_length - len(filename) - 4  # 4 for ".../"

    for part in reversed(parts[:-1]):
        if len(part) + 1 <= remaining:  # +1 for separator
            result_parts.insert(0, part)
            remaining -= len(part) + 1
        else:
            break

    return ".../" + "/".join(result_parts)


def truncate_middle(text: str, max_length: int, sep: str = "...") -> str:
    """
    Truncate text in the middle, preserving start and end.

    Parameters
    ----------
    text : str
        Text to truncate.
    max_length : int
        Maximum total length.
    sep : str
        Separator to insert in middle.

    Returns
    -------
    str
        Truncated text like "Start...end".
    """
    if len(text) <= max_length:
        return text

    available = max_length - len(sep)
    start_len = available // 2
    end_len = available - start_len

    return text[:start_len] + sep + text[-end_len:]


# ================================================================================================================== #
#                                                  PROGRESS HELPERS                                                   #
# ================================================================================================================== #

def progress_bar(current: int, total: int, width: int = 20) -> str:
    """
    Generate a text progress bar.

    Parameters
    ----------
    current : int
        Current progress value.
    total : int
        Total/maximum value.
    width : int
        Width of the bar in characters.

    Returns
    -------
    str
        Progress bar like "████████░░░░░░░░░░░░ 40%".
    """
    if total == 0:
        pct = 0
    else:
        pct = current / total

    filled = int(width * pct)
    bar = "█" * filled + "░" * (width - filled)
    return f"{bar} {pct * 100:>3.0f}%"


# ================================================================================================================== #
#                                                   LINE ITEM HELPERS                                                 #
# ================================================================================================================== #

def print_line_item(name: str, amount: Decimal, indent: int = 4, width: int = 50) -> None:
    """
    Print a financial line item with dotted leader.

    Parameters
    ----------
    name : str
        Item name/label.
    amount : Decimal
        Amount to display.
    indent : int
        Number of spaces to indent.
    width : int
        Total width for alignment.
    """
    amount_str = f"${amount:,.2f}"
    padding = width - len(name) - len(amount_str) - indent
    print(f"{' ' * indent}{name}{'.' * max(padding, 2)}{amount_str}")


def print_total_line(name: str, amount: Decimal, indent: int = 2, width: int = 50) -> None:
    """
    Print a total line with equals leader.

    Parameters
    ----------
    name : str
        Total label.
    amount : Decimal
        Amount to display.
    indent : int
        Number of spaces to indent.
    width : int
        Total width for alignment.
    """
    amount_str = f"${amount:,.2f}"
    padding = width - len(name) - len(amount_str) - indent
    print(f"{' ' * indent}{name}{'=' * max(padding, 2)}{amount_str}")


def print_subtotal_line(name: str, amount: Decimal, indent: int = 4, width: int = 50) -> None:
    """
    Print a subtotal line with dash leader.

    Parameters
    ----------
    name : str
        Subtotal label.
    amount : Decimal
        Amount to display.
    indent : int
        Number of spaces to indent.
    width : int
        Total width for alignment.
    """
    amount_str = f"${amount:,.2f}"
    padding = width - len(name) - len(amount_str) - indent
    print(f"{' ' * indent}{name}{'-' * max(padding, 2)}{amount_str}")