"""
Package Imports Verification Test

This module tests that all custom written modules and external requirements
import cleanly without syntax errors, missing dependencies, or relative import bugs.
"""

def test_config_imports():
    """Verify that settings can be imported."""
    from forex_copilot.config import settings
    assert settings.ALLOWED_PAIRS == ["XAUUSD", "EURUSD"]
    assert settings.RISK_PER_TRADE == 0.01

def test_core_imports():
    """Verify core classes can be imported."""
    from forex_copilot.core.mt5_data import MT5Data
    from forex_copilot.core.risk_rules import RiskRules
    from forex_copilot.core.position_sizer import PositionSizer
    
    assert MT5Data is not None
    assert RiskRules is not None
    assert PositionSizer is not None

def test_detectors_imports():
    """Verify detectors base class imports."""
    from forex_copilot.detectors.base import SetupDetector
    assert SetupDetector is not None

def test_ai_imports():
    """Verify AI wrapper client imports."""
    from forex_copilot.ai.claude_client import ClaudeClient
    assert ClaudeClient is not None

def test_delivery_imports():
    """Verify Telegram notifier class imports."""
    from forex_copilot.delivery.telegram_bot import TelegramNotifier
    assert TelegramNotifier is not None

def test_journal_imports():
    """Verify SQL journal model and class imports."""
    from forex_copilot.journal.trade_journal import TradeJournal, Suggestion
    assert TradeJournal is not None
    assert Suggestion is not None
