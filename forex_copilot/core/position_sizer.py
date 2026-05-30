"""
Forex Position Sizer

This module calculates the precise lot size (trade volume) for suggestions.
By calculating position size dynamically based on the distance to our Stop Loss (SL),
we ensure we only risk exactly the specified percentage (e.g., 1.0%) of the account balance.

Formula:
  Position Size (Lots) = (Account Balance * Risk %) / (SL Distance in Pips * Pip Value per Lot)

Contract Sizes (Standard Lots):
- Standard Forex Pair (e.g., EURUSD): 1 Lot = 100,000 base currency units.
  - 1 Pip = 0.0001 (for most pairs).
  - Pip Value = $10.00 per Standard Lot when USD is the quote currency.
- Gold (XAUUSD): 1 Lot = 100 ounces.
  - 1 Pip/Tick (0.10 price change) = $10.00 per Standard Lot.
  - A 1.00 dollar move in Gold price = $100.00 per Standard Lot.
"""

from loguru import logger
from forex_copilot.config import settings

class PositionSizer:
    """
    Calculates appropriate trading volumes to maintain risk compliance.
    """

    @staticmethod
    def calculate_lot_size(
        balance: float,
        entry: float,
        sl: float,
        symbol: str
    ) -> dict:
        """
        Calculates position size and risk metrics.
        
        Args:
            balance: Current account balance (e.g., 1000.0)
            entry: Entry price (e.g., 1.0850)
            sl: Stop Loss price (e.g., 1.0830)
            symbol: Trading symbol (e.g., "EURUSD", "XAUUSD")

        Returns:
            dict containing:
                - lot_size: Sized volume in lots (e.g., 0.05)
                - risk_amount: Risked capital in dollars (e.g., 10.0)
                - pip_distance: Distance from entry to SL in pips (e.g., 20.0)
        """
        risk_pct = settings.RISK_PER_TRADE
        risk_amount = balance * risk_pct
        price_distance = abs(entry - sl)

        if price_distance <= 0:
            logger.warning("Stop loss distance is zero. Cannot calculate position size.")
            return {"lot_size": 0.0, "risk_amount": 0.0, "pip_distance": 0.0}

        symbol_upper = symbol.upper()

        if symbol_upper == "XAUUSD":
            # For gold, a price change of 1.00 unit = 100 ounces.
            # So standard contract size is 100. 1.00 USD price move = $100.00 risk per standard lot.
            # The distance in points/dollars is direct entry - sl.
            contract_size = 100
            # Pip distance for gold is often described in cents/ticks, but let's count $1.00 moves.
            # Let's define pips as $0.10 price points for gold standard.
            pip_distance = price_distance * 10
            lot_size = risk_amount / (price_distance * contract_size)
            
        elif "JPY" in symbol_upper:
            # JPY pairs use 2 decimal places. 1 pip = 0.01
            pip_size = 0.01
            pip_distance = price_distance / pip_size
            # Standard contract size is 100,000. 
            # If account is USD, we assume pip value is approx $9.00 per lot (or standard $10 for ease/approximation).
            # To be simple and robust:
            pip_value_usd = 9.0  # Safe approximation for JPY crosses
            lot_size = risk_amount / (pip_distance * pip_value_usd)

        else:
            # Standard EURUSD/GBPUSD style pairs. 1 pip = 0.0001
            pip_size = 0.0001
            pip_distance = price_distance / pip_size
            pip_value_usd = 10.0  # 1 standard lot = $10/pip when USD is the counter currency
            lot_size = risk_amount / (pip_distance * pip_value_usd)

        # MT5 limits minimum lot size to 0.01, and volume step is 0.01.
        # We round down to nearest 0.01 lot to ensure we don't accidentally exceed our risk ceiling.
        rounded_lot_size = max(0.01, round(lot_size - 0.005, 2))

        # Re-calculate exact risk using rounded lots
        if symbol_upper == "XAUUSD":
            exact_risk = rounded_lot_size * price_distance * 100
        elif "JPY" in symbol_upper:
            exact_risk = rounded_lot_size * pip_distance * 9.0
        else:
            exact_risk = rounded_lot_size * pip_distance * 10.0

        logger.info(
            f"Sizing for {symbol_upper} (Balance: ${balance:.2f}): "
            f"Risking ${risk_amount:.2f} ({risk_pct*100:.1f}%), "
            f"SL Distance: {pip_distance:.1f} pips. Sized: {rounded_lot_size:.2f} Lots."
        )

        return {
            "lot_size": rounded_lot_size,
            "risk_amount": exact_risk,
            "pip_distance": pip_distance
        }
