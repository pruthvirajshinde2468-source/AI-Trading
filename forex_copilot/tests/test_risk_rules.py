"""
Risk Rules Unit Test Suite

This module tests the RiskRules logic in isolation by mocking the live MT5 data loader
and using a fast, in-memory SQLite instance for the trade journal database.
"""

import pytest
from unittest.mock import MagicMock
from datetime import datetime, date
from forex_copilot.config import settings
from forex_copilot.core.risk_rules import RiskRules
from forex_copilot.journal.trade_journal import TradeJournal


@pytest.fixture
def temp_journal():
    """Provides a fresh, isolated in-memory TradeJournal database for each test."""
    return TradeJournal(db_path=":memory:")


@pytest.fixture
def mock_mt5():
    """Provides a mocked MT5 interface client."""
    client = MagicMock()
    client.is_connected.return_value = True
    client.get_account_info.return_value = {"balance": 1000.0, "equity": 1000.0, "currency": "USD"}
    return client


def test_reject_wrong_symbol(mock_mt5, temp_journal):
    """Verifies that trades on symbols not present in ALLOWED_PAIRS are rejected."""
    rules = RiskRules(mt5_data=mock_mt5, journal=temp_journal)
    
    # Configure mock account info
    mock_mt5.get_account_info.return_value = {"balance": 1000.0, "equity": 1000.0, "currency": "USD"}
    
    # EURUSD is allowed
    allowed, reason = rules.can_suggest_trade(symbol="EURUSD", risk_amount=5.0)
    assert allowed is True
    
    # GBPUSD is not allowed
    allowed, reason = rules.can_suggest_trade(symbol="GBPUSD", risk_amount=5.0)
    assert allowed is False
    assert "not in settings.ALLOWED_PAIRS" in reason


def test_reject_when_daily_limit_approached(mock_mt5, temp_journal):
    """
    Verifies that new suggestions are blocked when daily drawdown is within the 0.5% buffer.
    MAX_DAILY_LOSS = 4% (0.04). Buffer = 0.5% (0.005). Stop suggestions at 3.5% loss.
    """
    rules = RiskRules(mt5_data=mock_mt5, journal=temp_journal)
    
    # Day starts with 1000.0 equity
    mock_mt5.get_account_info.return_value = {"balance": 1000.0, "equity": 1000.0, "currency": "USD"}
    rules.get_daily_pnl_pct()  # Forces daily start equity to initialize to 1000.0
    
    # 1. 2% Loss (Equity: 980.0) -> PnL: -2% -> Allowed
    mock_mt5.get_account_info.return_value = {"balance": 1000.0, "equity": 980.0, "currency": "USD"}
    allowed, reason = rules.can_suggest_trade(symbol="EURUSD", risk_amount=5.0)
    assert allowed is True
    
    # 2. 3.4% Loss (Equity: 966.0) -> PnL: -3.4% -> Allowed (Limit is 3.5%)
    mock_mt5.get_account_info.return_value = {"balance": 1000.0, "equity": 966.0, "currency": "USD"}
    allowed, reason = rules.can_suggest_trade(symbol="EURUSD", risk_amount=5.0)
    assert allowed is True
    
    # 3. 3.6% Loss (Equity: 964.0) -> PnL: -3.6% -> Blocked (within 0.5% safety buffer of 4.0%)
    mock_mt5.get_account_info.return_value = {"balance": 1000.0, "equity": 964.0, "currency": "USD"}
    allowed, reason = rules.can_suggest_trade(symbol="EURUSD", risk_amount=5.0)
    assert allowed is False
    assert "Daily drawdown circuit breaker" in reason


def test_reject_when_total_limit_hit(mock_mt5, temp_journal):
    """
    Verifies that suggestions are blocked when total drawdown breaches limit with buffer.
    MAX_TOTAL_LOSS = 10% (0.10). Buffer = 0.5% (0.005). Stop suggestions at 9.5% cumulative loss.
    """
    # Initialize baseline account at 10000.0 equity
    mock_mt5.get_account_info.return_value = {"balance": 10000.0, "equity": 10000.0, "currency": "USD"}
    rules = RiskRules(mt5_data=mock_mt5, journal=temp_journal)
    rules.get_total_pnl_pct()  # Forces account start equity to initialize to 10000.0
    
    # 1. 8.0% cumulative loss (Equity: 9200.0) -> Allowed
    broker_date = rules.get_broker_date_str()
    # Override daily start equity to 9200.0 so daily PnL is 0% (not breaching the 3.5% daily limit)
    temp_journal.set_account_state(f"daily_start_equity_{broker_date}", "9200.0")
    
    mock_mt5.get_account_info.return_value = {"balance": 10000.0, "equity": 9200.0, "currency": "USD"}
    allowed, reason = rules.can_suggest_trade(symbol="EURUSD", risk_amount=10.0)
    assert allowed is True
    
    # 2. 9.6% cumulative loss (Equity: 9040.0) -> Blocked (Limit is 9.5%)
    mock_mt5.get_account_info.return_value = {"balance": 10000.0, "equity": 9040.0, "currency": "USD"}
    allowed, reason = rules.can_suggest_trade(symbol="EURUSD", risk_amount=10.0)
    assert allowed is False
    assert "Total drawdown circuit breaker" in reason


def test_daily_budget_calculation_correct(mock_mt5, temp_journal):
    """
    Tests the remaining dollar risk budget math.
    Daily Start: 1000.0. Max loss threshold: 3.5% (floor is 965.0).
    """
    rules = RiskRules(mt5_data=mock_mt5, journal=temp_journal)
    
    # Start of day
    mock_mt5.get_account_info.return_value = {"balance": 1000.0, "equity": 1000.0, "currency": "USD"}
    rules.get_daily_pnl_pct()
    
    # 1. Equity at 1000.0 -> Budget should be 1000 - 965 = 35.0 USD
    budget = rules.get_remaining_daily_budget()
    assert pytest.approx(budget) == 35.0
    
    # 2. Equity at 980.0 -> Budget should be 980 - 965 = 15.0 USD
    mock_mt5.get_account_info.return_value = {"balance": 1000.0, "equity": 980.0, "currency": "USD"}
    budget = rules.get_remaining_daily_budget()
    assert pytest.approx(budget) == 15.0
    
    # 3. Equity at 960.0 (breached floor) -> Budget should be 0.0 USD (not negative)
    mock_mt5.get_account_info.return_value = {"balance": 1000.0, "equity": 960.0, "currency": "USD"}
    budget = rules.get_remaining_daily_budget()
    assert budget == 0.0


def test_account_start_equity_persists(mock_mt5, temp_journal):
    """
    Verifies that the account starting equity anchors drawdowns and is never overwritten
    on subsequent instantiations.
    """
    # First boot: Equity is 5000.0
    mock_mt5.get_account_info.return_value = {"balance": 5000.0, "equity": 5000.0, "currency": "USD"}
    rules1 = RiskRules(mt5_data=mock_mt5, journal=temp_journal)
    rules1.get_total_pnl_pct()  # Forces initial save
    
    assert temp_journal.get_account_start_equity() == 5000.0
    
    # Second boot (or bot restart): Equity has dropped to 4800.0
    mock_mt5.get_account_info.return_value = {"balance": 5000.0, "equity": 4800.0, "currency": "USD"}
    rules2 = RiskRules(mt5_data=mock_mt5, journal=temp_journal)
    rules2.get_total_pnl_pct()  # Trigger check
    
    # Should STILL read 5000.0 from DB, not 4800.0
    assert temp_journal.get_account_start_equity() == 5000.0
    
    # Drawdown calculated against original 5000.0 (200.0 loss = 4.0%)
    assert pytest.approx(rules2.get_total_pnl_pct()) == -0.04


def test_suggestions_reset_at_broker_midnight(mock_mt5, temp_journal):
    """
    Verifies that daily suggestion counters reset when the broker date increments.
    """
    rules = RiskRules(mt5_data=mock_mt5, journal=temp_journal)
    mock_mt5.get_account_info.return_value = {"balance": 1000.0, "equity": 1000.0, "currency": "USD"}
    
    # Day 1: 2026-05-23
    rules.get_broker_date_str = MagicMock(return_value="2026-05-23")
    
    # Log 5 suggestions on Day 1
    setup = {"symbol": "EURUSD", "direction": "BUY", "entry": 1.0800, "sl": 1.0780, "tp": 1.0840, "broker_date": "2026-05-23"}
    for _ in range(5):
        allowed, reason = rules.can_suggest_trade("EURUSD", 5.0)
        assert allowed is True
        temp_journal.log_suggestion(setup, 0.05, 5.0)
        
    # 6th suggestion on Day 1 should be blocked
    allowed, reason = rules.can_suggest_trade("EURUSD", 5.0)
    assert allowed is False
    assert "Daily suggestion limit reached" in reason

    # Day 2: 2026-05-24 (Midnight transition)
    rules.get_broker_date_str = MagicMock(return_value="2026-05-24")
    
    # Suggestion count for the new day should read 0, so suggestions are allowed again
    allowed, reason = rules.can_suggest_trade("EURUSD", 5.0)
    assert allowed is True
