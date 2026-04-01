# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                            Finance - Services - Price Provider                                       #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Price provider service for fetching current and historical security prices.

This module provides an abstraction layer for fetching market prices for
securities (stocks, ETFs, crypto) from various data sources.

Key Components
--------------
PriceProvider
    Abstract base class defining the price provider interface.
YahooFinancePriceProvider
    Implementation using yfinance library for stocks, ETFs, and crypto.

Symbol Mapping
--------------
The provider automatically maps internal symbols to Yahoo Finance symbols:
- ASX securities: VGS → VGS.AX
- Crypto: BTC → BTC-AUD
- US stocks (NYSE/NASDAQ): AAPL → AAPL (unchanged)

Custom mappings can be defined in securities.yaml.

Caching
-------
Prices are cached with a 15-minute TTL for current prices to avoid
excessive API calls.

Example
-------
    from finance.services.price_provider import YahooFinancePriceProvider

    provider = YahooFinancePriceProvider()

    # Get single price
    price = provider.get_price("VGS", "ASX", date.today())

    # Get multiple prices
    prices = provider.get_prices([("VGS", "ASX"), ("AAPL", "NYSE")], date.today())
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from __future__ import annotations

import logging
import warnings
from abc import ABC, abstractmethod

# Suppress pandas dependency version warnings
warnings.filterwarnings("ignore", message="Pandas requires version")
warnings.filterwarnings("ignore", category=UserWarning, module="pandas")
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from utils.constants import ZERO

# %% 2. Constants --------------------------------------------------------------------------------------------
CACHE_TTL_MINUTES = 15

# Known crypto symbols for auto-detection
CRYPTO_SYMBOLS = {
    "BTC", "ETH", "SOL", "ADA", "DOT", "LINK", "XRP", "DOGE",
    "AVAX", "MATIC", "ATOM", "UNI", "LTC", "BCH", "XLM",
}

# Market suffix mapping for Yahoo Finance
MARKET_SUFFIX_MAP = {
    "ASX": ".AX",
    "LSE": ".L",
    "TSX": ".TO",
    "HKG": ".HK",
    "JPX": ".T",
    "NYSE": "",
    "NASDAQ": "",
    "CRYPTO": "-AUD",
}

logger = logging.getLogger(__name__)


# %% 3. Data Classes -----------------------------------------------------------------------------------------
@dataclass
class CachedPrice:
    """A cached price entry with timestamp."""
    price: Decimal
    fetched_at: datetime

    def is_expired(self, ttl_minutes: int = CACHE_TTL_MINUTES) -> bool:
        """Check if the cached price has expired."""
        expiry = self.fetched_at + timedelta(minutes=ttl_minutes)
        return datetime.now(timezone.utc) > expiry


@dataclass
class PriceResult:
    """Result from a price fetch operation."""
    symbol: str
    market: str
    price: Decimal | None
    currency: str = "AUD"
    as_of_date: date | None = None
    fetched_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    source: str = ""
    error: str | None = None

    @property
    def is_valid(self) -> bool:
        """Check if the price result is valid."""
        return self.price is not None and self.error is None


# %% 4. Security Config --------------------------------------------------------------------------------------
@dataclass
class SecurityConfig:
    """Configuration for a security from securities.yaml."""
    symbol: str
    yahoo_symbol: str | None = None
    name: str = ""
    market: str = ""
    asset_class: str = ""


def load_securities_config(config_path: Path | None = None) -> dict[str, SecurityConfig]:
    """
    Load security configurations from YAML file.

    Parameters
    ----------
    config_path : Path | None
        Path to securities.yaml. If None, uses default location.

    Returns
    -------
    dict[str, SecurityConfig]
        Mapping from symbol to security configuration.
    """
    if config_path is None:
        # Default path relative to this file
        config_path = Path(__file__).parents[2] / "config" / "securities.yaml"

    if not config_path.exists():
        return {}

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        if not data or "securities" not in data:
            return {}

        configs = {}
        for symbol, config in data.get("securities", {}).items():
            if isinstance(config, dict):
                configs[symbol.upper()] = SecurityConfig(
                    symbol=symbol.upper(),
                    yahoo_symbol=config.get("yahoo_symbol"),
                    name=config.get("name", ""),
                    market=config.get("market", ""),
                    asset_class=config.get("asset_class", ""),
                )
        return configs

    except Exception as e:
        logger.warning(f"Failed to load securities config: {e}")
        return {}


# %% 5. Abstract Price Provider ------------------------------------------------------------------------------
class PriceProvider(ABC):
    """
    Abstract base class for price providers.

    Defines the interface for fetching security prices from various
    data sources.
    """

    @abstractmethod
    def get_price(self, symbol: str, market: str, as_of_date: date) -> Decimal | None:
        """
        Fetch price for a single symbol.

        Parameters
        ----------
        symbol : str
            Ticker symbol (e.g., VGS, AAPL, BTC).
        market : str
            Market identifier (ASX, NYSE, CRYPTO).
        as_of_date : date
            Date for which to fetch the price.

        Returns
        -------
        Decimal | None
            Price if available, None otherwise.
        """
        pass

    @abstractmethod
    def get_prices(
        self,
        symbols: list[tuple[str, str]],
        as_of_date: date,
    ) -> dict[str, Decimal]:
        """
        Batch fetch prices for multiple symbols.

        Parameters
        ----------
        symbols : list[tuple[str, str]]
            List of (symbol, market) tuples.
        as_of_date : date
            Date for which to fetch prices.

        Returns
        -------
        dict[str, Decimal]
            Mapping from symbol to price. Missing symbols are omitted.
        """
        pass

    @abstractmethod
    def get_price_result(
        self,
        symbol: str,
        market: str,
        as_of_date: date,
    ) -> PriceResult:
        """
        Fetch price with full result metadata.

        Parameters
        ----------
        symbol : str
            Ticker symbol.
        market : str
            Market identifier.
        as_of_date : date
            Date for which to fetch the price.

        Returns
        -------
        PriceResult
            Full price result with metadata and error info.
        """
        pass


# %% 6. Yahoo Finance Price Provider -------------------------------------------------------------------------
class YahooFinancePriceProvider(PriceProvider):
    """
    Price provider implementation using Yahoo Finance (yfinance).

    Features:
    - Automatic symbol mapping based on market
    - 15-minute TTL cache for current prices
    - Fallback to None if price unavailable

    Parameters
    ----------
    config_path : Path | None
        Path to securities.yaml for custom symbol mappings.
    cache_ttl_minutes : int
        Cache TTL in minutes (default: 15).
    """

    def __init__(
        self,
        config_path: Path | None = None,
        cache_ttl_minutes: int = CACHE_TTL_MINUTES,
    ):
        self.config_path = config_path
        self.cache_ttl_minutes = cache_ttl_minutes
        self._cache: dict[str, CachedPrice] = {}
        self._securities_config = load_securities_config(config_path)
        self._yfinance_available: bool | None = None

    def _check_yfinance_available(self) -> bool:
        """Check if yfinance is installed and available."""
        if self._yfinance_available is None:
            try:
                import yfinance  # noqa: F401
                self._yfinance_available = True
            except ImportError:
                self._yfinance_available = False
                logger.warning(
                    "yfinance not installed. Install with: pip install 'personal-finance[prices]'"
                )
        return self._yfinance_available

    def _get_yahoo_symbol(self, symbol: str, market: str) -> str:
        """
        Map internal symbol to Yahoo Finance symbol.

        Priority:
        1. Check securities.yaml for explicit override
        2. Auto-detect based on market
        3. Check if symbol is a known crypto

        Parameters
        ----------
        symbol : str
            Internal ticker symbol.
        market : str
            Market identifier.

        Returns
        -------
        str
            Yahoo Finance symbol.
        """
        symbol_upper = symbol.upper()

        # 1. Check config override
        if symbol_upper in self._securities_config:
            config = self._securities_config[symbol_upper]
            if config.yahoo_symbol:
                return config.yahoo_symbol

        # 2. Check if it's a known crypto symbol
        if symbol_upper in CRYPTO_SYMBOLS or market.upper() == "CRYPTO":
            return f"{symbol_upper}-AUD"

        # 3. Auto-detect based on market
        market_upper = market.upper()
        suffix = MARKET_SUFFIX_MAP.get(market_upper, "")
        return f"{symbol_upper}{suffix}"

    def _get_cache_key(self, symbol: str, market: str, as_of_date: date) -> str:
        """Generate cache key for a price lookup."""
        return f"{symbol.upper()}:{market.upper()}:{as_of_date.isoformat()}"

    def _get_cached_price(self, cache_key: str) -> Decimal | None:
        """Get price from cache if not expired."""
        if cache_key in self._cache:
            cached = self._cache[cache_key]
            if not cached.is_expired(self.cache_ttl_minutes):
                return cached.price
            else:
                # Remove expired entry
                del self._cache[cache_key]
        return None

    def _cache_price(self, cache_key: str, price: Decimal) -> None:
        """Store price in cache."""
        self._cache[cache_key] = CachedPrice(
            price=price,
            fetched_at=datetime.now(timezone.utc),
        )

    def _fetch_price_from_yfinance(
        self,
        yahoo_symbol: str,
        as_of_date: date,
    ) -> tuple[Decimal | None, str | None]:
        """
        Fetch price from Yahoo Finance.

        Returns
        -------
        tuple[Decimal | None, str | None]
            (price, error_message)
        """
        if not self._check_yfinance_available():
            return None, "yfinance not installed"

        try:
            import yfinance as yf

            ticker = yf.Ticker(yahoo_symbol)

            # For current date, use fast_info if available
            today = date.today()
            if as_of_date >= today:
                try:
                    # Try to get current price from fast_info
                    fast_info = ticker.fast_info
                    if hasattr(fast_info, "last_price") and fast_info.last_price:
                        return Decimal(str(fast_info.last_price)), None
                except Exception:
                    pass

            # Fallback to historical data
            # Get a few days of history to handle weekends/holidays
            start_date = as_of_date - timedelta(days=7)
            end_date = as_of_date + timedelta(days=1)

            hist = ticker.history(start=start_date, end=end_date)

            if hist.empty:
                return None, f"No price data for {yahoo_symbol}"

            # Get the closest price to the requested date
            # Filter to dates <= as_of_date
            hist.index = hist.index.tz_localize(None)  # Remove timezone for comparison
            as_of_datetime = datetime.combine(as_of_date, datetime.max.time())
            valid_dates = hist[hist.index <= as_of_datetime]

            if valid_dates.empty:
                return None, f"No price data before {as_of_date} for {yahoo_symbol}"

            # Get the most recent closing price
            close_price = valid_dates["Close"].iloc[-1]
            return Decimal(str(round(close_price, 4))), None

        except Exception as e:
            logger.warning(f"Failed to fetch price for {yahoo_symbol}: {e}")
            return None, str(e)

    def get_price(self, symbol: str, market: str, as_of_date: date) -> Decimal | None:
        """
        Fetch price for a single symbol.

        Parameters
        ----------
        symbol : str
            Ticker symbol (e.g., VGS, AAPL, BTC).
        market : str
            Market identifier (ASX, NYSE, CRYPTO).
        as_of_date : date
            Date for which to fetch the price.

        Returns
        -------
        Decimal | None
            Price if available, None otherwise.
        """
        result = self.get_price_result(symbol, market, as_of_date)
        return result.price

    def get_prices(
        self,
        symbols: list[tuple[str, str]],
        as_of_date: date,
    ) -> dict[str, Decimal]:
        """
        Batch fetch prices for multiple symbols.

        Parameters
        ----------
        symbols : list[tuple[str, str]]
            List of (symbol, market) tuples.
        as_of_date : date
            Date for which to fetch prices.

        Returns
        -------
        dict[str, Decimal]
            Mapping from symbol to price. Missing symbols are omitted.
        """
        results = {}
        for symbol, market in symbols:
            price = self.get_price(symbol, market, as_of_date)
            if price is not None:
                results[symbol.upper()] = price
        return results

    def get_price_result(
        self,
        symbol: str,
        market: str,
        as_of_date: date,
    ) -> PriceResult:
        """
        Fetch price with full result metadata.

        Parameters
        ----------
        symbol : str
            Ticker symbol.
        market : str
            Market identifier.
        as_of_date : date
            Date for which to fetch the price.

        Returns
        -------
        PriceResult
            Full price result with metadata and error info.
        """
        symbol_upper = symbol.upper()
        market_upper = market.upper()
        cache_key = self._get_cache_key(symbol_upper, market_upper, as_of_date)

        # Check cache first
        cached_price = self._get_cached_price(cache_key)
        if cached_price is not None:
            return PriceResult(
                symbol=symbol_upper,
                market=market_upper,
                price=cached_price,
                as_of_date=as_of_date,
                source="cache",
            )

        # Fetch from Yahoo Finance
        yahoo_symbol = self._get_yahoo_symbol(symbol_upper, market_upper)
        price, error = self._fetch_price_from_yfinance(yahoo_symbol, as_of_date)

        if price is not None:
            self._cache_price(cache_key, price)

        return PriceResult(
            symbol=symbol_upper,
            market=market_upper,
            price=price,
            as_of_date=as_of_date,
            source=f"yfinance:{yahoo_symbol}",
            error=error,
        )

    def clear_cache(self) -> None:
        """Clear the price cache."""
        self._cache.clear()

    def refresh_config(self) -> None:
        """Reload securities configuration from file."""
        self._securities_config = load_securities_config(self.config_path)


# %% 7. Factory Function -------------------------------------------------------------------------------------
def create_price_provider(
    provider_type: str = "yahoo",
    config_path: Path | None = None,
) -> PriceProvider:
    """
    Factory function to create a price provider.

    Parameters
    ----------
    provider_type : str
        Type of provider ("yahoo" for now).
    config_path : Path | None
        Path to securities configuration file.

    Returns
    -------
    PriceProvider
        Configured price provider instance.

    Raises
    ------
    ValueError
        If provider_type is not recognized.
    """
    if provider_type == "yahoo":
        return YahooFinancePriceProvider(config_path=config_path)
    else:
        raise ValueError(f"Unknown provider type: {provider_type}")
