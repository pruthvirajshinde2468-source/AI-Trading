"""
AI & Telegram Delivery End-to-End Verification

This script manually crafts a mock trade setup, triggers the Claude AI reviewer,
saves the resulting suggestion to the SQLite Trade Journal, and delivers the
formatted alert suggestion card to your Telegram chat.

How to run:
1. (Optional) Configure credentials.py with your real Anthropic API key
   and Telegram Bot Token/Chat ID to receive the notification on your phone.
2. In your terminal, run:
   python scratch/test_ai_delivery.py
"""

import os
import sys
from datetime import datetime
from loguru import logger

# Add parent directory of forex_copilot to path
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
grandparent_dir = os.path.dirname(parent_dir)
if grandparent_dir not in sys.path:
    sys.path.insert(0, grandparent_dir)

from forex_copilot.config import credentials
from forex_copilot.detectors.base import Setup
from forex_copilot.ai.claude_client import ClaudeReviewer
from forex_copilot.delivery.telegram_bot import TelegramNotifier
from forex_copilot.journal.trade_journal import TradeJournal


def run_delivery_test():
    logger.info("Initializing Manual AI & Telegram Delivery Test...")

    # 1. Initialize DB and Notifier components
    journal = TradeJournal()
    telegram = TelegramNotifier(
        bot_token=credentials.TELEGRAM_BOT_TOKEN,
        chat_id=credentials.TELEGRAM_CHAT_ID
    )
    claude = ClaudeReviewer(api_key=credentials.ANTHROPIC_API_KEY)

    # 2. Craft a mock setup object (representing an EURUSD S/R Bounce)
    logger.info("Crafting mock S/R bounce Setup object...")
    mock_setup = Setup(
        symbol="EURUSD",
        side="buy",
        entry=1.0850,
        stop_loss=1.0830,  # 20 pips risk
        take_profit=1.0890,  # 40 pips target (R:R = 2.0)
        timeframe="M15",
        detector_name="support_resistance",
        raw_score=85.0,
        features={
            "zone_strength": 4,
            "rsi_value": 28.5,
            "session": "London/NY Overlap",
            "spread_pips": 1.2,
            "atr_pips": 8.5,
            "distance_from_zone_pips": 0.5,
            "recent_volatility": "High"
        },
        reasoning="Price bouncing off H1 support at 1.0850. RSI is oversold on M15."
    )

    # 3. Simulate trader's account state
    account_context = {
        "balance": 1000.00,
        "daily_pnl_pct": -0.0015,  # -$15.00 P&L
        "remaining_budget": 25.00,
        "suggestions_today": 2
    }

    # 4. Trigger Claude Review
    logger.info("Invoking Claude AI reviewer...")
    ai_review = claude.review_setup(mock_setup, account_context)
    
    logger.info("="*50)
    logger.info("🤖 CLAUDE AUDIT RESPONSE")
    logger.info("-"*50)
    logger.info(f"Confidence: {ai_review.get('confidence')}%")
    logger.info(f"Reasoning:  {ai_review.get('reasoning')}")
    logger.info(f"Red Flags:  {ai_review.get('red_flags')}")
    logger.info("="*50)

    # 5. Log Suggestion in Journal
    logger.info("Saving suggestion to local SQLite database...")
    lot_size = 0.05
    actual_risk = 10.00
    suggestion_id = journal.log_suggestion(mock_setup, lot_size, actual_risk, ai_review)
    if suggestion_id:
        logger.info(f"✅ Setup logged in database. Suggestion ID: #{suggestion_id}")
    else:
        logger.error("❌ Failed to log setup in database.")

    # 6. Deliver suggestion card to Telegram
    logger.info("Formulating and delivering alert card to Telegram...")
    combined_dict = {
        "symbol": mock_setup.symbol,
        "direction": mock_setup.side.upper(),
        "entry": mock_setup.entry,
        "sl": mock_setup.stop_loss,
        "tp": mock_setup.take_profit,
        "lot_size": lot_size,
        "risk_amount": actual_risk,
        "risk_pct": (actual_risk / account_context["balance"]) * 100.0,
        "raw_score": mock_setup.raw_score,
        "ai_confidence": ai_review.get("confidence", mock_setup.raw_score),
        "reason": ai_review.get("reasoning", mock_setup.reasoning),
        "daily_pnl": -15.00,
        "daily_pnl_pct": -0.0015,
        "risk_budget_left": account_context["remaining_budget"]
    }

    success = telegram.send_setup(combined_dict)
    if success:
        logger.info("✅ Connection complete! Telegram suggestion alert sent to your phone.")
    else:
        logger.warning("⚠️ Warning: Could not deliver Telegram alert. Check your Bot Token and Chat ID.")


if __name__ == "__main__":
    run_delivery_test()
