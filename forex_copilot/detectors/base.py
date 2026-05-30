"""
Base Detector Framework & Validation Rules

This module defines the structural components for market setup detection:
1. `Setup`: Dataclass containing the parameters of a proposed trade.
2. `SetupDetector`: Abstract class representing a technical analysis scanner.
3. `SetupValidator`: Standard verification function filtering out invalid setups.

Why we validate setups:
To prevent programmatic errors or low-probability trades from being suggested.
For example, if a stop loss is set closer than 2 times the bid-ask spread, the trade is
highly likely to trigger a stop-out immediately due to normal spread widening.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional
import pandas as pd
from loguru import logger
from forex_copilot.config import settings


@dataclass
class Setup:
    """
    Standard trade setup suggestion parameter card.
    """
    symbol: str
    side: str  # Must be 'buy' or 'sell'
    entry: float
    stop_loss: float
    take_profit: float
    timeframe: str
    detector_name: str
    raw_score: float  # 0 to 100
    features: dict = field(default_factory=dict)
    reasoning: str = ""


class SetupDetector(ABC):
    """
    Base strategy class that technical analysis detectors inherit from.
    """

    def __init__(self, name: str, timeframes: list[str]):
        self.name = name
        self.timeframes = timeframes

    @abstractmethod
    def scan(self, symbol: str, candles_by_tf: dict[str, pd.DataFrame]) -> Optional[Setup]:
        """
        Scans a dictionary of dataframes keyed by timeframe (e.g. {"M15": df, "H1": df})
        for potential trade setups.

        Returns a Setup object if a valid trade is detected, otherwise returns None.
        """
        pass


def get_pip_size(symbol: str) -> float:
    """
    Returns the price size of a single pip for a given symbol.
    """
    symbol_upper = symbol.upper()
    if "JPY" in symbol_upper:
        return 0.01
    elif "XAU" in symbol_upper:
        return 0.1
    else:
        return 0.0001


def SetupValidator(setup: Setup, spread_pips: float) -> tuple[bool, str]:
    """
    Validates a trade setup against baseline risk and sanity checks.

    Returns:
        (bool, reason): True if valid, False with explanation if invalid.
    """
    symbol = setup.symbol.upper()
    side = setup.side.lower()
    entry = setup.entry
    sl = setup.stop_loss
    tp = setup.take_profit

    # 1. Parameter direction check
    if side == "buy":
        if sl >= entry:
            return False, "Sanity Failure: Stop Loss must be BELOW entry price for a BUY setup."
        if tp <= entry:
            return False, "Sanity Failure: Take Profit must be ABOVE entry price for a BUY setup."
    elif side == "sell":
        if sl <= entry:
            return False, "Sanity Failure: Stop Loss must be ABOVE entry price for a SELL setup."
        if tp >= entry:
            return False, "Sanity Failure: Take Profit must be BELOW entry price for a SELL setup."
    else:
        return False, f"Sanity Failure: Side must be 'buy' or 'sell', got '{setup.side}'."

    # 2. Risk-to-Reward Ratio Check
    stop_distance = abs(entry - sl)
    profit_distance = abs(tp - entry)

    if stop_distance <= 0:
        return False, "Sanity Failure: Stop distance cannot be zero."

    rr_ratio = profit_distance / stop_distance
    if rr_ratio < settings.MIN_RR_RATIO:
        return False, f"Risk-to-Reward ratio ({rr_ratio:.2f}) is below minimum limit ({settings.MIN_RR_RATIO:.2f})."

    # 3. Spread Margin Check (SL must be >= 2x spread away from entry)
    pip_size = get_pip_size(symbol)
    spread_price_units = spread_pips * pip_size

    if stop_distance < 2.0 * spread_price_units:
        return False, (
            f"Stop loss distance ({stop_distance / pip_size:.1f} pips) is too tight. "
            f"Must be at least 2x the spread ({2.0 * spread_pips:.1f} pips) to prevent premature spread stop-outs."
        )

    return True, "Setup complies with basic validation rules."
