"""
Forex Trading Co-Pilot Entry Point

This is the main entry point to start the co-pilot system.
It performs the startup checklist, verifies credentials, and runs
the live market scanning loop looking for technical setups.
"""

import os
import sys
import time
import argparse
import threading
from datetime import datetime
import pandas as pd
from loguru import logger

# =====================================================================
# Python Path Configuration
# =====================================================================
# If run directly as `python main.py` inside the forex_copilot directory,
# Python does not automatically treat 'forex_copilot' as an importable module.
# We append the parent directory to sys.path to enable absolute imports.
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
if os.path.basename(current_dir) == "forex_copilot":
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)
else:
    # If run from the workspace root folder
    if current_dir not in sys.path:
        sys.path.insert(0, current_dir)


def check_setup() -> bool:
    """
    Performs startup verification.
    Loads settings and credentials, warning the user about missing files or parameters.
    """
    print("Co-pilot starting...")
    logger.info("Initializing Forex Co-Pilot Checklist...")

    # 1. Attempt imports of settings
    try:
        from forex_copilot.config import settings
        logger.info("✅ Core settings loaded successfully.")
    except Exception as e:
        logger.critical(f"❌ Failed to load settings.py. Error: {e}")
        return False

    # 2. Attempt imports of credentials.py
    try:
        from forex_copilot.config import credentials
        logger.info("✅ credentials.py found.")
    except ImportError:
        # User hasn't copied the credentials template yet
        err_msg = (
            "\n"
            "===================================================================\n"
            "❌ CONFIGURATION ERROR: credentials.py is missing!\n"
            "===================================================================\n"
            "The co-pilot requires api keys and accounts to scan markets.\n\n"
            "To fix this:\n"
            "  1. Navigate to the folder: forex_copilot/config/\n"
            "  2. Make a copy of 'credentials.example.py'\n"
            "  3. Rename that copy to 'credentials.py'\n"
            "  4. Open 'credentials.py' and fill in your login credentials.\n"
            "===================================================================\n"
        )
        print(err_msg, file=sys.stderr)
        return False

    # 3. Check for placeholder values in credentials
    is_placeholder = False
    if credentials.MT5_LOGIN == 12345678:
        logger.warning("MT5_LOGIN is still set to placeholder '12345678'.")
        is_placeholder = True
    if credentials.TELEGRAM_BOT_TOKEN.startswith("1234567890:"):
        logger.warning("TELEGRAM_BOT_TOKEN is still set to placeholder.")
        is_placeholder = True
    if credentials.ANTHROPIC_API_KEY.startswith("sk-ant-api03-xxxx"):
        logger.warning("ANTHROPIC_API_KEY is still set to placeholder.")
        is_placeholder = True
    
    fred_key = getattr(credentials, "FRED_API_KEY", "")
    if not fred_key or "your_fred_api_key" in fred_key or "dummy" in fred_key:
        logger.warning("FRED_API_KEY is not configured. Macro details will be unavailable or fallback to mock/cache data.")

    if is_placeholder:
        logger.warning(
            "You are using one or more default placeholder credentials.\n"
            "The program will proceed, but network API requests might fail.\n"
            "Please configure credentials.py with your real keys to test fully."
        )


    # 4. Instantiate Telegram Notifier and send a test check connection message
    from forex_copilot.delivery.telegram_bot import TelegramNotifier
    notifier = TelegramNotifier(
        bot_token=credentials.TELEGRAM_BOT_TOKEN,
        chat_id=credentials.TELEGRAM_CHAT_ID
    )

    logger.info("Testing Telegram connection...")
    # Send raw confirmation message directly to Telegram
    test_msg = "✅ Co-pilot connected successfully"
    success = notifier._send_to_telegram(test_msg)
    
    if success:
        logger.info("✅ Connection test message sent to Telegram successfully.")
        print("\n🎉 Startup check complete! Verification message sent to your Telegram phone app.")
    else:
        logger.warning("⚠️ Could not send Telegram test. Check your Token/Chat ID configuration in credentials.py.")

    return True


def run_scanner(min_touches: int = 3):
    """
    Main loop to periodically fetch live price candles and detect trade setups.
    """
    from forex_copilot.config import settings, credentials
    from forex_copilot.core.mt5_data import MT5Data
    from forex_copilot.detectors.base import SetupValidator
    from forex_copilot.core.position_sizer import PositionSizer
    from forex_copilot.core.risk_rules import RiskRules
    from forex_copilot.ai.claude_client import ClaudeReviewer
    from forex_copilot.journal.trade_journal import TradeJournal
    from forex_copilot.delivery.telegram_bot import TelegramNotifier

    logger.info(f"Starting multi-detector scanner loop...")
    
    # Initialize read-only MT5 interface
    mt5_client = MT5Data(
        login=credentials.MT5_LOGIN,
        password=credentials.MT5_PASSWORD,
        server=credentials.MT5_SERVER
    )

    if not mt5_client.connect():
        logger.error("Could not establish initial connection to MT5 terminal. Stopping scanner.")
        return

    # Initialize supporting components
    journal = TradeJournal()
    risk_rules = RiskRules(mt5_client, journal)
    claude = ClaudeReviewer(api_key=credentials.ANTHROPIC_API_KEY)
    telegram = TelegramNotifier(
        bot_token=credentials.TELEGRAM_BOT_TOKEN,
        chat_id=credentials.TELEGRAM_CHAT_ID,
        api_key=credentials.ANTHROPIC_API_KEY,
    )

    # Instantiate detectors configured in settings
    detectors = []
    if "support_resistance" in getattr(settings, "ENABLED_DETECTORS", []):
        from forex_copilot.detectors.support_resistance import SupportResistanceBounceDetector
        detectors.append(SupportResistanceBounceDetector(min_touches=min_touches))
        logger.info("Support/Resistance Detector loaded.")
    if "trend_continuation" in getattr(settings, "ENABLED_DETECTORS", []):
        from forex_copilot.detectors.trend_continuation import TrendContinuationDetector
        detectors.append(TrendContinuationDetector())
        logger.info("Trend Continuation Detector loaded.")

    # Initialize News Awareness Detector if enabled
    news_aware = None
    if getattr(settings, "NEWS_PAUSE_ENABLED", False):
        from forex_copilot.detectors.news_aware import NewsAwarenessDetector
        news_aware = NewsAwarenessDetector()
        logger.info("News Awareness Layer enabled.")

    # Initialize Macro Context if enabled
    macro_ctx_agg = None
    if getattr(settings, "MACRO_ENABLED", False):
        from forex_copilot.macro.macro_context import MacroContext
        macro_ctx_agg = MacroContext()
        logger.info("Macro Context Layer enabled.")

    # Dictionary to track last setup candle time per pair and detector to prevent duplicates
    # Key: (symbol, detector_name) -> Value: timestamp of the M15 trigger candle (pd.Timestamp)
    last_setup_time = {}
    
    # Dictionary to track last news window notification time to prevent spam
    # Key: symbol -> Value: timestamp of the notification (pd.Timestamp)
    last_news_notified = {}

    # Start background thread for Telegram polling & MT5 position reconciliation.
    # This daemon thread runs every 60 seconds so we catch user replies and
    # auto-link trades without blocking the main scan loop.
    stop_event = threading.Event()
    bg_thread = threading.Thread(
        target=_background_poller,
        args=(mt5_client, journal, telegram, stop_event),
        daemon=True,
        name="background-poller"
    )
    bg_thread.start()
    logger.info("Background poller thread started (Telegram replies + MT5 reconciliation, every 60s).")

    try:
        while True:
            logger.info("Scanning ALLOWED_PAIRS for trade setups...")

            # Reconnect if terminal link went down
            if not mt5_client.is_connected():
                logger.warning("MT5 link lost. Retrying connection...")
                if not mt5_client.connect():
                    logger.warning("Reconnection failed. Will retry in next interval.")
                    time.sleep(settings.SCAN_INTERVAL_SECONDS)
                    continue

            # Once per scan cycle: snapshot equity + update heartbeat for dashboard
            acc_snapshot = mt5_client.get_account_info()
            if acc_snapshot:
                journal.add_equity_snapshot(acc_snapshot["equity"], acc_snapshot["balance"])
                journal.set_account_state("current_equity", str(acc_snapshot["equity"]))
                journal.set_account_state("last_mt5_heartbeat", datetime.utcnow().isoformat())

            for symbol in settings.ALLOWED_PAIRS:
                symbol_upper = symbol.upper()
                
                # Fetch baseline M15 candles first to determine the reference time
                df_m15_check = mt5_client.get_candles(symbol_upper, "M15", 100)
                if df_m15_check is None or df_m15_check.empty:
                    logger.warning(f"Could not retrieve M15 candles for {symbol_upper}.")
                    continue
                
                current_ts = df_m15_check['time'].iloc[-1]

                # Check news pause window before running any detector
                if news_aware:
                    if news_aware.is_in_news_window(symbol_upper, current_ts):
                        logger.info(f"skipped, news window for {symbol_upper} at {current_ts}")
                        # Send rate-limited Telegram notification
                        last_notified = last_news_notified.get(symbol_upper)
                        if last_notified is None or (current_ts - last_notified) >= pd.Timedelta(minutes=30):
                            telegram.send_message(
                                f"⏸️ <b>NEWS WINDOW ACTIVE</b>\n"
                                f"Scanner paused for <b>{symbol_upper}</b> around high-impact economic news.",
                                level="INFO"
                            )
                            last_news_notified[symbol_upper] = current_ts
                        continue

                # Run each active detector
                for detector in detectors:
                    candles_by_tf = {}
                    failed_retrieve = False

                    # Gather candle history for each required timeframe
                    for tf in detector.timeframes:
                        df = mt5_client.get_candles(symbol_upper, tf, 100)
                        if df is None or df.empty:
                            logger.warning(f"Could not retrieve candles for {symbol_upper} on {tf} for {detector.name}.")
                            failed_retrieve = True
                            break
                        candles_by_tf[tf] = df

                    if failed_retrieve:
                        continue

                    # Run detection logic
                    setup = detector.scan(symbol_upper, candles_by_tf)
                    if setup:
                        df_m15 = candles_by_tf["M15"]
                        current_ts = df_m15['time'].iloc[-1]

                        # Deduplication filter: do not fire again within 4 candles (60 mins) of M15 for this detector
                        dup_key = (symbol_upper, detector.name)
                        if dup_key in last_setup_time:
                            time_diff = current_ts - last_setup_time[dup_key]
                            if time_diff < pd.Timedelta(minutes=60):
                                logger.debug(f"Duplicate setup detected for {symbol_upper} ({detector.name}) on candle {current_ts}. Skipping.")
                                continue

                        # Extract current spread pips
                        latest_candle = df_m15.iloc[-1]
                        spread_pips = float(latest_candle.get('spread', 0)) / 10.0 if 'spread' in latest_candle else 1.5

                        # Run sanity checks
                        is_valid, reason = SetupValidator(setup, spread_pips)
                        if is_valid:
                            # 1. Fetch live account balance
                            acc_info = mt5_client.get_account_info()
                            if not acc_info:
                                logger.warning("Could not retrieve account info from MT5. Skipping setup evaluation.")
                                continue
                            
                            balance = acc_info["balance"]

                            # 2. Position Sizing
                            lot_size, actual_risk = PositionSizer.calculate_lot_size(
                                symbol=symbol_upper,
                                entry=setup.entry,
                                sl=setup.stop_loss,
                                account_balance=balance,
                                mt5_data=mt5_client
                            )

                            if lot_size == 0.0:
                                logger.info(f"Skipping setup for {symbol_upper}. Sizer returned 0.0 lots (stop too wide).")
                                continue

                            # 3. Check Risk Rules
                            allowed, risk_reason = risk_rules.can_suggest_trade(symbol_upper, actual_risk)
                            if not allowed:
                                logger.warning(f"Trade suggestion rejected by RiskRules: {risk_reason}")
                                # Send WARNING directly to Telegram and skip
                                telegram.send_message(
                                    f"⚠️ <b>RISK RULE VIOLATION BLOCKED</b>\n"
                                    f"Pair: <b>{symbol_upper}</b>\n"
                                    f"Reason: <i>{risk_reason}</i>",
                                    level="WARNING"
                                )
                                continue

                            # Update tracker and lock out future triggers for 4 candles
                            last_setup_time[dup_key] = current_ts

                            # 4. Fetch daily start equity and suggestions count for Claude context
                            broker_date = risk_rules.get_broker_date_str()
                            suggestions_today = journal.get_suggestions_count_for_date(broker_date)
                            daily_pnl_pct = risk_rules.get_daily_pnl_pct()
                            remaining_budget = risk_rules.get_remaining_daily_budget()

                            account_context = {
                                "balance": balance,
                                "daily_pnl_pct": daily_pnl_pct,
                                "remaining_budget": remaining_budget,
                                "suggestions_today": suggestions_today
                            }

                            # 5. Fetch Macro Context
                            macro_ctx = None
                            if macro_ctx_agg:
                                try:
                                    logger.info(f"Fetching macro context for {symbol_upper}...")
                                    macro_ctx = macro_ctx_agg.get_context_for_pair(symbol_upper)
                                except Exception as me:
                                    logger.error(f"Error gathering macro context for {symbol_upper}: {me}")

                            # 6. AI Reviewer
                            ai_review = claude.review_setup(setup, account_context, macro_context=macro_ctx)

                            # 7. Database Log
                            suggestion_id = journal.log_suggestion(setup, lot_size, actual_risk, ai_review)

                            # 8. Telegram Delivery
                            daily_start = journal.get_daily_start_equity(broker_date)
                            current_equity = acc_info["equity"]
                            if daily_start:
                                actual_daily_pnl = current_equity - daily_start
                                actual_daily_pnl_pct = actual_daily_pnl / daily_start
                            else:
                                actual_daily_pnl = 0.0
                                actual_daily_pnl_pct = 0.0

                            # Get macro summary and next economic event
                            macro_summary = None
                            next_event = None
                            if macro_ctx:
                                bias = macro_ctx.get("macro_bias", "neutral").upper()
                                reason = macro_ctx.get("macro_bias_reasoning", "")
                                # Keep it short/concise for the summary line
                                if reason:
                                    macro_summary = f"{bias} - {reason}"
                                else:
                                    macro_summary = f"{bias}"

                                upcoming = macro_ctx.get("upcoming_events", [])
                                if upcoming:
                                    # Show the first event
                                    e = upcoming[0]
                                    next_event = f"{e.get('name')} ({e.get('currency')}) in next 24h"

                            combined_dict = {
                                "symbol": symbol_upper,
                                "direction": setup.side.upper(),
                                "entry": setup.entry,
                                "sl": setup.stop_loss,
                                "tp": setup.take_profit,
                                "lot_size": lot_size,
                                "risk_amount": actual_risk,
                                "risk_pct": (actual_risk / balance) * 100.0 if balance > 0 else 1.0,
                                "raw_score": setup.raw_score,
                                "ai_confidence": ai_review.get("confidence", setup.raw_score),
                                "reason": ai_review.get("reasoning", setup.reasoning),
                                "daily_pnl": actual_daily_pnl,
                                "daily_pnl_pct": actual_daily_pnl_pct,
                                "risk_budget_left": remaining_budget,
                                "macro_summary": macro_summary,
                                "next_event": next_event
                            }

                            telegram_msg_id = telegram.send_setup(combined_dict)

                            # Link the Telegram message_id to the suggestion so the user
                            # can reply "taken" or "skipped" directly to this message.
                            if telegram_msg_id and suggestion_id:
                                journal.update_telegram_message_id(suggestion_id, telegram_msg_id)

                            decimals = 2 if ("XAU" in symbol_upper or "JPY" in symbol_upper) else 4

                            # Log setup nicely to terminal console
                            print("\n" + "🔥" * 20)
                            print(f"VALID TRADE SUGGESTION SENT: {symbol_upper} {setup.side.upper()}")
                            print("-" * 40)
                            print(f"Suggestion ID: {suggestion_id}")
                            print(f"Entry Price:   {setup.entry:.{decimals}f}")
                            print(f"Stop Loss:     {setup.stop_loss:.{decimals}f}")
                            print(f"Take Profit:   {setup.take_profit:.{decimals}f}")
                            print(f"Lots Sized:    {lot_size:.2f} lots | Risk: ${actual_risk:.2f}")
                            print(f"Detector Raw:  {setup.raw_score:.1f}/100")
                            print(f"AI Confidence: {combined_dict['ai_confidence']:.0f}/100")
                            print(f"AI Reasoning:  {combined_dict['reason']}")
                            print("🔥" * 20 + "\n")
                        else:
                            logger.debug(f"Rejected raw setup for {symbol_upper}: {reason}")

            logger.info(f"Scan complete. Sleeping for {settings.SCAN_INTERVAL_SECONDS} seconds...")
            time.sleep(settings.SCAN_INTERVAL_SECONDS)

    except KeyboardInterrupt:
        logger.info("Scanner loop stopped by user.")
    except Exception as e:
        logger.critical(f"Scanner crash encountered: {e}")
    finally:
        # Signal the background poller to stop gracefully
        stop_event.set()
        bg_thread.join(timeout=5)
        mt5_client.disconnect()
        logger.info("MT5 link shut down.")


def _background_poller(mt5_client, journal, telegram, stop_event: threading.Event):
    """
    Background daemon thread that runs every 60 seconds to:
      1. Poll Telegram for user replies ("taken", "skipped") and commands (/summary).
      2. Reconcile open MT5 positions against recent suggestions (auto-linking).
      3. Detect closed trades and sync P&L from MT5 deal history.

    This thread is intentionally defensive — any exception is caught and logged
    so it never crashes the main scanner loop.
    """
    logger.info("Background poller initialized. First poll in 60 seconds.")

    while not stop_event.is_set():
        # Wait 60 seconds between each poll cycle, but check stop_event every second
        # so we shut down promptly on KeyboardInterrupt.
        if stop_event.wait(timeout=60):
            break

        try:
            # --- 1. Poll Telegram for user replies and commands ---
            updates_processed = telegram.poll_updates(journal)
            if updates_processed > 0:
                logger.info(f"Telegram poller processed {updates_processed} update(s).")

            # --- 2. Reconcile MT5 positions ---
            if mt5_client.is_connected():
                open_positions = mt5_client.get_open_positions()
                if open_positions is not None:
                    journal.reconcile_positions(
                        open_positions,
                        fetch_history_deal_func=mt5_client.fetch_history_deal_close
                    )
            else:
                logger.debug("Background poller: MT5 not connected, skipping reconciliation.")

        except Exception as e:
            logger.error(f"Background poller error (non-fatal): {e}")

    logger.info("Background poller thread stopped.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Forex Trading Co-Pilot Scanner")
    parser.add_argument(
        "--min-touches", 
        type=int, 
        default=3, 
        help="Minimum touches to consider support/resistance zone significant (default: 3)"
    )
    args = parser.parse_args()

    success = check_setup()
    if not success:
        sys.exit(1)

    run_scanner(min_touches=args.min_touches)
