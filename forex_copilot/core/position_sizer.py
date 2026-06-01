"""
Forex Position Sizer

This module calculates the precise lot size (trade volume) for suggestions.
By calculating position size dynamically based on the distance to our Stop Loss (SL),
we ensure we only risk exactly the specified percentage (e.g., 1.0%) of the account balance.

Formula:
  lots = (account_balance * risk_per_trade) / (pip_distance * pip_value_per_pip_per_lot)
"""

import math
from loguru import logger
from forex_copilot.config import settings


class PositionSizer:
    """
    Calculates appropriate trading volumes to maintain risk compliance.
    """

    @staticmethod
    def calculate_lot_size(
        symbol: str,
        entry: float,
        sl: float,
        account_balance: float,
        mt5_data
    ) -> tuple[float, float]:
        """
        Calculates position size and re-calculates exact dollar risk.

        Args:
            symbol: Trading symbol (e.g., "EURUSD", "XAUUSD")
            entry: Entry price (e.g., 1.0850)
            sl: Stop Loss price (e.g., 1.0830)
            account_balance: Account balance in base currency
            mt5_data: MT5 data reader client (MT5Data instance)

        Returns:
            (lot_size, actual_risk_usd): Sized lots (float) and exact dollar risk (float)
        """
        price_distance = abs(entry - sl)
        if price_distance <= 0:
            logger.warning("Stop loss distance is zero. Cannot calculate position size.")
            return 0.0, 0.0

        symbol_upper = symbol.upper()

        # 1. Determine pip size
        if "JPY" in symbol_upper:
            pip_size = 0.01
        elif "XAU" in symbol_upper:
            pip_size = 0.1
        else:
            pip_size = 0.0001

        # 2. Get structural details from MT5 symbol info
        symbol_info = mt5_data.get_symbol_info(symbol_upper)
        if symbol_info:
            contract_size = symbol_info["contract_size"]
            pip_value = symbol_info["pip_value"]
            min_lot = symbol_info["min_lot"]
            lot_step = symbol_info["lot_step"]
        else:
            # Safe fallbacks if MT5 is offline/mocked
            logger.warning(f"Could not retrieve symbol info for {symbol_upper} from MT5. Using default fallbacks.")
            min_lot = 0.01
            lot_step = 0.01
            if "XAU" in symbol_upper:
                contract_size = 100.0
                pip_value = 10.0  # $10.00 per standard lot per $0.10 price move
            elif "JPY" in symbol_upper:
                contract_size = 100000.0
                pip_value = 9.0  # Approx pip value USD for JPY crosses
            else:
                contract_size = 100000.0
                pip_value = 10.0  # $10.00 per standard lot per 0.0001 move

        # 3. Calculate raw lot sizing
        risk_amount = account_balance * settings.RISK_PER_TRADE
        pip_distance = price_distance / pip_size
        
        # Avoid division by zero
        if pip_distance <= 0 or pip_value <= 0:
            return 0.0, 0.0

        raw_lots = risk_amount / (pip_distance * pip_value)

        # 4. Round DOWN to broker lot step to avoid exceeding risk limits
        # E.g. if raw_lots = 0.057 and step = 0.01, rounded_lots = 0.05
        precision = int(abs(math.log10(lot_step))) if lot_step > 0 else 2
        factor = 1.0 / lot_step
        rounded_lots = math.floor(raw_lots * factor) / factor
        rounded_lots = round(rounded_lots, precision)

        # 5. Check if under minimum lot threshold
        if rounded_lots < min_lot:
            logger.warning(
                f"Position size calculation: lots ({raw_lots:.4f}) is below broker min_lot ({min_lot}). "
                "stop too wide, trade should be skipped."
            )
            return 0.0, 0.0

        # 6. Calculate actual dollar risk representing this exact rounded lot size
        actual_risk = rounded_lots * pip_distance * pip_value

        logger.info(
            f"Position Sizer: Sized {symbol_upper} Setup. "
            f"Raw: {raw_lots:.3f} lots | Rounded: {rounded_lots:.2f} lots | "
            f"Target Risk: ${risk_amount:.2f} | Actual Risk: ${actual_risk:.2f}"
        )

        return rounded_lots, actual_risk
