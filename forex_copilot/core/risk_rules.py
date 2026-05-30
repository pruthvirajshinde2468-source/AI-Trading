"""
Risk Rules Evaluator

This module is the core risk management unit of the co-pilot.
It evaluates proposed suggestions against strict drawdown metrics, allowed symbols,
daily suggestion caps, and maximum risk allocations per trade.

Why the 0.5% buffer:
To protect account equity from slippage, sudden spread widening, or latency during news events,
we enforce a 0.5% safety buffer. If the daily loss limit is 4.0%, we halt suggestion delivery
at 3.5% loss.
"""

from loguru import logger
from datetime import datetime, timezone
from forex_copilot.config import settings
from forex_copilot.core.mt5_data import MT5Data
from forex_copilot.journal.trade_journal import TradeJournal

try:
    import MetaTrader5 as mt5
except ImportError:
    mt5 = None


class RiskRules:
    """
    Enforces risk circuit breakers and suggestion limits.
    """

    def __init__(self, mt5_data: MT5Data, journal: TradeJournal):
        self.mt5_data = mt5_data
        self.journal = journal

        # Try to initialize starting equities if MT5 is already online
        if self.mt5_data.is_connected():
            acc_info = self.mt5_data.get_account_info()
            if acc_info:
                self._ensure_equities_initialized(acc_info["equity"])

    def get_broker_date_str(self) -> str:
        """
        Determines the current date according to the broker's server time.
        Falls back to UTC if disconnected.
        """
        if mt5 and self.mt5_data.is_connected():
            # Query tick from an allowed pair to extract broker server timestamp
            for symbol in settings.ALLOWED_PAIRS:
                try:
                    tick = mt5.symbol_info_tick(symbol)
                    if tick:
                        # Tick time is standard naive timestamp representing broker time
                        broker_dt = datetime.fromtimestamp(tick.time)
                        return broker_dt.strftime("%Y-%m-%d")
                except Exception:
                    continue
                    
        # Fallback to UTC
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def _ensure_equities_initialized(self, current_equity: float):
        """
        Ensures account starting equity and daily starting equity are recorded.
        """
        # Save initial account baseline (never overwritten once set)
        if self.journal.get_account_start_equity() is None:
            self.journal.set_account_start_equity(current_equity)

        # Save start-of-day equity for current broker date
        broker_date = self.get_broker_date_str()
        if self.journal.get_daily_start_equity(broker_date) is None:
            self.journal.set_daily_start_equity(broker_date, current_equity)

    def get_daily_pnl_pct(self) -> float:
        """
        Calculates daily PnL percentage based on broker starting equity vs current equity.
        Returns 0.0 on connection failure.
        """
        if not self.mt5_data.is_connected():
            logger.warning("get_daily_pnl_pct called but MT5 is offline. Returning 0.0")
            return 0.0

        acc_info = self.mt5_data.get_account_info()
        if not acc_info:
            return 0.0

        current_equity = acc_info["equity"]
        self._ensure_equities_initialized(current_equity)

        broker_date = self.get_broker_date_str()
        daily_start = self.journal.get_daily_start_equity(broker_date)
        
        if not daily_start or daily_start == 0.0:
            return 0.0

        return (current_equity - daily_start) / daily_start

    def get_total_pnl_pct(self) -> float:
        """
        Calculates overall PnL percentage since initial co-pilot startup.
        Returns 0.0 on connection failure.
        """
        if not self.mt5_data.is_connected():
            logger.warning("get_total_pnl_pct called but MT5 is offline. Returning 0.0")
            return 0.0

        acc_info = self.mt5_data.get_account_info()
        if not acc_info:
            return 0.0

        current_equity = acc_info["equity"]
        self._ensure_equities_initialized(current_equity)

        account_start = self.journal.get_account_start_equity()
        if not account_start or account_start == 0.0:
            return 0.0

        return (current_equity - account_start) / account_start

    def get_remaining_daily_budget(self) -> float:
        """
        Calculates the remaining dollar budget that can be risked on new setups today
        before hitting the daily drawdown circuit breaker (with safety buffer).
        """
        if not self.mt5_data.is_connected():
            return 0.0

        acc_info = self.mt5_data.get_account_info()
        if not acc_info:
            return 0.0

        current_equity = acc_info["equity"]
        self._ensure_equities_initialized(current_equity)

        broker_date = self.get_broker_date_str()
        daily_start = self.journal.get_daily_start_equity(broker_date)
        if not daily_start:
            return 0.0

        # Max loss percentage including safety buffer (e.g. 4.0% - 0.5% = 3.5%)
        max_allowed_drawdown_pct = settings.MAX_DAILY_LOSS - 0.005
        
        # Bottom equity floor permitted for today
        equity_floor = daily_start * (1.0 - max_allowed_drawdown_pct)
        
        # Remaining budget is distance between current equity and floor
        budget = current_equity - equity_floor
        return max(0.0, budget)

    def can_suggest_trade(self, symbol: str, risk_amount: float) -> tuple[bool, str]:
        """
        Evaluates safety and limit compliance for a proposed trade suggestion.

        Returns:
            (allowed: bool, reason: str)
        """
        # 1. Allowed symbols check
        symbol_upper = symbol.upper()
        if symbol_upper not in settings.ALLOWED_PAIRS:
            return False, f"Symbol {symbol_upper} is not in settings.ALLOWED_PAIRS: {settings.ALLOWED_PAIRS}"

        # If disconnected from MT5, block new trade suggestions to prevent unmonitored risk
        if not self.mt5_data.is_connected():
            return False, "MT5 terminal is disconnected. Cannot evaluate live account risk rules."

        acc_info = self.mt5_data.get_account_info()
        if not acc_info:
            return False, "Failed to retrieve account statistics from MT5."

        current_equity = acc_info["equity"]
        self._ensure_equities_initialized(current_equity)

        # 2. Daily Loss Limit Check (with 0.5% safety buffer)
        daily_pnl = self.get_daily_pnl_pct()
        daily_limit_pct = settings.MAX_DAILY_LOSS - 0.005
        if daily_pnl <= -daily_limit_pct:
            return False, (
                f"Daily drawdown circuit breaker: Current Daily Loss is {daily_pnl * 100:.2f}% "
                f"which breaches the allowed threshold of -{daily_limit_pct * 100:.1f}% (4.0% Limit - 0.5% Buffer)."
            )

        # 3. Total Drawdown Limit Check (with 0.5% safety buffer)
        total_pnl = self.get_total_pnl_pct()
        total_limit_pct = settings.MAX_TOTAL_LOSS - 0.005
        if total_pnl <= -total_limit_pct:
            return False, (
                f"Total drawdown circuit breaker: Current Total Loss is {total_pnl * 100:.2f}% "
                f"which breaches the allowed threshold of -{total_limit_pct * 100:.1f}% (10.0% Limit - 0.5% Buffer)."
            )

        # 4. Daily Suggestions Spam Check (Resets at broker midnight)
        broker_date = self.get_broker_date_str()
        suggestions_today = self.journal.get_suggestions_count_for_date(broker_date)
        if suggestions_today >= settings.MAX_SUGGESTIONS_PER_DAY:
            return False, f"Daily suggestion limit reached: {suggestions_today}/{settings.MAX_SUGGESTIONS_PER_DAY} alerts today."

        # 5. Position Risk Ceiling Check (Max 1% of equity per trade)
        max_risk_allowed = current_equity * settings.RISK_PER_TRADE
        if risk_amount > max_risk_allowed:
            return False, (
                f"Proposed risk (${risk_amount:.2f}) exceeds max risk limit of 1.0% of equity "
                f"(${max_risk_allowed:.2f})."
            )

        return True, "Setup complies with all risk rules."
