# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                            Finance - Services - Holdings                                             #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Investment holdings management service.

This module provides models and functions for tracking investment holdings,
including cost basis calculation for capital gains tax purposes.

Key Components
--------------
Holding
    A single investment position (symbol, units, cost basis).
AccountHoldings
    All holdings within a single investment account.

Cost Basis Methods
------------------
This module uses the **average cost method** for cost basis calculation:
- Total cost basis is the sum of all purchase costs (including fees)
- Average price per unit = total cost basis / total units
- When selling, cost basis sold = average price × units sold

Example
-------
    from finance.services.holdings import AccountHoldings, Holding

    # Create holdings for an account
    holdings = AccountHoldings(account_key="equities")

    # Add a purchase
    holdings.add_or_update_holding(
        symbol="VGS",
        units=Decimal("10"),
        cost=Decimal("1050.00"),
        fees=Decimal("9.50"),
        name="Vanguard MSCI Index International",
    )

    # Sell some units
    cost_sold, gain = holdings.reduce_holding("VGS", units=Decimal("5"), proceeds=Decimal("550.00"))
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from pydantic import BaseModel, Field, computed_field

from utils.constants import ZERO


# %% 3. Holding Model ----------------------------------------------------------------------------------------
class Holding(BaseModel):
    """
    A single investment holding.

    Represents units of an investment held in an account, tracking cost basis
    for capital gains tax calculations.

    Attributes
    ----------
    symbol : str
        Ticker symbol (e.g., VGS, AAPL, BTC).
    name : str
        Full name of the investment.
    asset_class : str
        Type of asset (etf, stock, crypto, managed_fund).
    market : str
        Market identifier (ASX, NYSE, CRYPTO).
    units : Decimal
        Number of units held.
    cost_basis : Decimal
        Total cost paid for these units (for CGT).
    fees_paid : Decimal
        Total fees paid across all purchases.
    first_purchase : date | None
        Date of first purchase.
    last_updated : datetime
        When this holding was last updated.
    """

    symbol: str
    name: str = ""
    asset_class: str = "etf"
    market: str = "ASX"
    units: Decimal = ZERO
    cost_basis: Decimal = ZERO
    fees_paid: Decimal = ZERO
    first_purchase: date | None = None
    last_updated: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @computed_field
    @property
    def average_price(self) -> Decimal:
        """Average price per unit (cost basis / units)."""
        if self.units == 0:
            return ZERO
        return (self.cost_basis / self.units).quantize(Decimal("0.0001"))

    @computed_field
    @property
    def total_value_at_cost(self) -> Decimal:
        """Total value at cost basis (same as cost_basis, for clarity)."""
        return self.cost_basis


# %% 4. Account Holdings Model -------------------------------------------------------------------------------
class AccountHoldings(BaseModel):
    """
    Holdings for a single investment account.

    Manages all holdings within an account, providing methods for
    adding purchases, recording sales, and tracking cost basis.

    Attributes
    ----------
    account_key : str
        Account identifier (e.g., equities, crypto).
    holdings : list[Holding]
        List of holdings in this account.
    cash_balance : Decimal
        Cash balance in the account (if applicable).
    last_updated : datetime
        When these holdings were last updated.
    """

    account_key: str
    holdings: list[Holding] = Field(default_factory=list)
    cash_balance: Decimal = ZERO
    last_updated: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def get_holding(self, symbol: str) -> Holding | None:
        """
        Get holding by symbol (case-insensitive).

        Parameters
        ----------
        symbol : str
            Ticker symbol to look up.

        Returns
        -------
        Holding | None
            The holding if found, None otherwise.
        """
        symbol_upper = symbol.upper()
        for h in self.holdings:
            if h.symbol.upper() == symbol_upper:
                return h
        return None

    def add_or_update_holding(
        self,
        symbol: str,
        units: Decimal,
        cost: Decimal,
        fees: Decimal,
        name: str = "",
        asset_class: str = "etf",
        market: str = "ASX",
        purchase_date: date | None = None,
    ) -> Holding:
        """
        Add units to an existing holding or create a new one.

        Parameters
        ----------
        symbol : str
            Ticker symbol.
        units : Decimal
            Number of units to add.
        cost : Decimal
            Total cost of units being added.
        fees : Decimal
            Transaction fees.
        name : str, optional
            Full name of the investment.
        asset_class : str, optional
            Type of asset.
        market : str, optional
            Market identifier.
        purchase_date : date, optional
            Date of purchase.

        Returns
        -------
        Holding
            The updated or newly created holding.
        """
        existing = self.get_holding(symbol)

        if existing:
            existing.units += units
            existing.cost_basis += cost
            existing.fees_paid += fees
            existing.last_updated = datetime.now(timezone.utc)
            return existing

        new_holding = Holding(
            symbol=symbol.upper(),
            name=name,
            asset_class=asset_class,
            market=market,
            units=units,
            cost_basis=cost,
            fees_paid=fees,
            first_purchase=purchase_date,
        )
        self.holdings.append(new_holding)
        self.last_updated = datetime.now(timezone.utc)
        return new_holding

    def reduce_holding(
        self,
        symbol: str,
        units: Decimal,
        proceeds: Decimal,
    ) -> tuple[Decimal, Decimal]:
        """
        Reduce units from a holding (sell).

        Uses average cost method for cost basis reduction.

        Parameters
        ----------
        symbol : str
            Ticker symbol to sell.
        units : Decimal
            Number of units to sell.
        proceeds : Decimal
            Net proceeds from sale (after fees).

        Returns
        -------
        tuple[Decimal, Decimal]
            (cost_basis_sold, capital_gain_or_loss)

        Raises
        ------
        ValueError
            If holding not found or insufficient units.
        """
        existing = self.get_holding(symbol)
        if not existing:
            raise ValueError(f"No holding found for symbol: {symbol}")

        if units > existing.units:
            raise ValueError(f"Cannot sell {units} units, only {existing.units} held")

        # Calculate cost basis of sold units (average cost method)
        cost_basis_sold = existing.average_price * units
        capital_gain = proceeds - cost_basis_sold

        # Reduce the holding
        existing.units -= units
        existing.cost_basis -= cost_basis_sold
        existing.last_updated = datetime.now(timezone.utc)

        # Remove holding if fully sold
        if existing.units == 0:
            self.holdings = [h for h in self.holdings if h.symbol.upper() != symbol.upper()]

        self.last_updated = datetime.now(timezone.utc)
        return cost_basis_sold, capital_gain

    def adjust_units(self, symbol: str, new_units: Decimal) -> Holding:
        """
        Adjust units for a holding (e.g., staking rewards). Cost basis unchanged.

        Parameters
        ----------
        symbol : str
            Ticker symbol to adjust.
        new_units : Decimal
            New absolute unit count.

        Returns
        -------
        Holding
            The updated holding.

        Raises
        ------
        ValueError
            If holding not found or new_units <= 0.
        """
        existing = self.get_holding(symbol)
        if not existing:
            raise ValueError(f"No holding found for symbol: {symbol}")
        if new_units <= 0:
            raise ValueError(f"New units must be positive, got: {new_units}")

        existing.units = new_units
        existing.last_updated = datetime.now(timezone.utc)
        self.last_updated = datetime.now(timezone.utc)
        return existing

    @property
    def total_cost_basis(self) -> Decimal:
        """Total cost basis across all holdings."""
        return sum((h.cost_basis for h in self.holdings), ZERO)

    @property
    def total_fees_paid(self) -> Decimal:
        """Total fees paid across all holdings."""
        return sum((h.fees_paid for h in self.holdings), ZERO)

    @property
    def symbols(self) -> list[str]:
        """List of all symbols held."""
        return [h.symbol for h in self.holdings]


# %% 5. Serialization Functions ------------------------------------------------------------------------------
def holding_to_dict(h: Holding) -> dict:
    """
    Convert Holding to JSON-serializable dict.

    Parameters
    ----------
    h : Holding
        The holding to serialize.

    Returns
    -------
    dict
        JSON-serializable representation.
    """
    return {
        "symbol": h.symbol,
        "name": h.name,
        "asset_class": h.asset_class,
        "market": h.market,
        "units": str(h.units),
        "cost_basis": str(h.cost_basis),
        "fees_paid": str(h.fees_paid),
        "average_price": str(h.average_price),
        "first_purchase": h.first_purchase.isoformat() if h.first_purchase else None,
        "last_updated": h.last_updated.isoformat(),
    }


def dict_to_holding(data: dict) -> Holding:
    """
    Convert dict to Holding.

    Parameters
    ----------
    data : dict
        Dictionary representation of a holding.

    Returns
    -------
    Holding
        The reconstructed holding object.
    """
    last_updated = datetime.now(timezone.utc)
    if data.get("last_updated"):
        try:
            last_updated = datetime.fromisoformat(data["last_updated"])
        except (ValueError, TypeError):
            pass

    first_purchase = None
    if data.get("first_purchase"):
        try:
            first_purchase = date.fromisoformat(data["first_purchase"])
        except (ValueError, TypeError):
            pass

    return Holding(
        symbol=data["symbol"],
        name=data.get("name", ""),
        asset_class=data.get("asset_class", "etf"),
        market=data.get("market", "ASX"),
        units=Decimal(str(data.get("units", 0))),
        cost_basis=Decimal(str(data.get("cost_basis", 0))),
        fees_paid=Decimal(str(data.get("fees_paid", 0))),
        first_purchase=first_purchase,
        last_updated=last_updated,
    )


def account_holdings_to_dict(ah: AccountHoldings) -> dict:
    """
    Convert AccountHoldings to JSON-serializable dict.

    Parameters
    ----------
    ah : AccountHoldings
        The account holdings to serialize.

    Returns
    -------
    dict
        JSON-serializable representation.
    """
    return {
        "account_key": ah.account_key,
        "holdings": [holding_to_dict(h) for h in ah.holdings],
        "cash_balance": str(ah.cash_balance),
        "last_updated": ah.last_updated.isoformat(),
    }


def dict_to_account_holdings(data: dict) -> AccountHoldings:
    """
    Convert dict to AccountHoldings.

    Parameters
    ----------
    data : dict
        Dictionary representation of account holdings.

    Returns
    -------
    AccountHoldings
        The reconstructed account holdings object.
    """
    last_updated = datetime.now(timezone.utc)
    if data.get("last_updated"):
        try:
            last_updated = datetime.fromisoformat(data["last_updated"])
        except (ValueError, TypeError):
            pass

    holdings = []
    for h_data in data.get("holdings", []):
        holdings.append(dict_to_holding(h_data))

    return AccountHoldings(
        account_key=data["account_key"],
        holdings=holdings,
        cash_balance=Decimal(str(data.get("cash_balance", 0))),
        last_updated=last_updated,
    )


# %% 6. Holdings Registry ------------------------------------------------------------------------------------
class HoldingsRegistry:
    """
    Registry for managing holdings across multiple accounts.

    Provides a centralized way to load, save, and access holdings
    for all investment accounts.

    Attributes
    ----------
    holdings_by_account : dict[str, AccountHoldings]
        Mapping from account key to account holdings.
    """

    def __init__(self):
        """Initialize empty registry."""
        self.holdings_by_account: dict[str, AccountHoldings] = {}

    def get_or_create(self, account_key: str) -> AccountHoldings:
        """
        Get holdings for an account, creating if not exists.

        Parameters
        ----------
        account_key : str
            Account identifier.

        Returns
        -------
        AccountHoldings
            Holdings for the account.
        """
        if account_key not in self.holdings_by_account:
            self.holdings_by_account[account_key] = AccountHoldings(account_key=account_key)
        return self.holdings_by_account[account_key]

    def get(self, account_key: str) -> AccountHoldings | None:
        """
        Get holdings for an account if exists.

        Parameters
        ----------
        account_key : str
            Account identifier.

        Returns
        -------
        AccountHoldings | None
            Holdings for the account, or None if not found.
        """
        return self.holdings_by_account.get(account_key)

    def to_dict(self) -> dict:
        """
        Convert entire registry to JSON-serializable dict.

        Returns
        -------
        dict
            Mapping from account key to account holdings dict.
        """
        return {
            key: account_holdings_to_dict(ah)
            for key, ah in self.holdings_by_account.items()
        }

    @classmethod
    def from_dict(cls, data: dict) -> "HoldingsRegistry":
        """
        Create registry from dict.

        Parameters
        ----------
        data : dict
            Dictionary mapping account keys to holdings data.

        Returns
        -------
        HoldingsRegistry
            Populated registry.
        """
        registry = cls()
        for key, ah_data in data.items():
            registry.holdings_by_account[key] = dict_to_account_holdings(ah_data)
        return registry

    @property
    def account_keys(self) -> list[str]:
        """List of all account keys with holdings."""
        return list(self.holdings_by_account.keys())

    @property
    def total_cost_basis(self) -> Decimal:
        """Total cost basis across all accounts."""
        return sum(
            (ah.total_cost_basis for ah in self.holdings_by_account.values()),
            ZERO
        )