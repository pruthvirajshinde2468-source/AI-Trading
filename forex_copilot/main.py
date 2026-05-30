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
    from forex_copilot.detectors.support_resistance import SupportResistanceBounceDetector
    from forex_copilot.detectors.base import SetupValidator

    logger.info(f"Starting support/resistance scanner loop (min_touches={min_touches})...")
    
    # Initialize read-only MT5 interface
    mt5_client = MT5Data(
        login=credentials.MT5_LOGIN,
        password=credentials.MT5_PASSWORD,
        server=credentials.MT5_SERVER
    )

    if not mt5_client.connect():
        logger.error("Could not establish initial connection to MT5 terminal. Stopping scanner.")
        return

    # Instantiate detector strategy
    detector = SupportResistanceBounceDetector(min_touches=min_touches)
    
    # Dictionary to track last setup candle time per pair to prevent duplicates
    # Key: symbol (str) -> Value: timestamp of the M15 trigger candle (pd.Timestamp)
    last_setup_time = {}

    try:
        while True:
            logger.info("Scanning ALLOWED_PAIRS for support/resistance setup bounces...")
            
            # Reconnect if terminal link went down
            if not mt5_client.is_connected():
                logger.warning("MT5 link lost. Retrying connection...")
                if not mt5_client.connect():
                    logger.warning("Reconnection failed. Will retry in next interval.")
                    time.sleep(settings.SCAN_INTERVAL_SECONDS)
                    continue

            for symbol in settings.ALLOWED_PAIRS:
                symbol_upper = symbol.upper()
                candles_by_tf = {}
                failed_retrieve = False

                # Gather candle history for each required timeframe (M15, H1, H4)
                for tf in detector.timeframes:
                    df = mt5_client.get_candles(symbol_upper, tf, 100)
                    if df is None or df.empty:
                        logger.warning(f"Could not retrieve candles for {symbol_upper} on {tf}.")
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

                    # Deduplication filter: do not fire again within 4 candles (60 mins) of M15
                    if symbol_upper in last_setup_time:
                        time_diff = current_ts - last_setup_time[symbol_upper]
                        if time_diff < pd.Timedelta(minutes=60):
                            logger.debug(f"Duplicate setup detected for {symbol_upper} on candle {current_ts}. Skipping.")
                            continue

                    # Extract current spread pips
                    latest_candle = df_m15.iloc[-1]
                    spread_pips = float(latest_candle.get('spread', 0)) / 10.0 if 'spread' in latest_candle else 1.5

                    # Run sanity checks
                    is_valid, reason = SetupValidator(setup, spread_pips)
                    if is_valid:
                        # Update tracker and lock out future triggers for 4 candles
                        last_setup_time[symbol_upper] = current_ts

                        decimals = 2 if ("XAU" in symbol_upper or "JPY" in symbol_upper) else 4

                        # Log setup nicely to terminal console
                        print("\n" + "🔥" * 20)
                        print(f"VALID TRADE SETUP: {symbol_upper} {setup.side.upper()}")
                        print("-" * 40)
                        print(f"Timeframe:   {setup.timeframe}")
                        print(f"Detector:    {setup.detector_name}")
                        print(f"Entry Price: {setup.entry:.{decimals}f}")
                        print(f"Stop Loss:   {setup.stop_loss:.{decimals}f}")
                        print(f"Take Profit: {setup.take_profit:.{decimals}f}")
                        print(f"Raw Score:   {setup.raw_score:.1f}/100")
                        print(f"Reasoning:   {setup.reasoning}")
                        print(f"Features:    {setup.features}")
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
        mt5_client.disconnect()
        logger.info("MT5 link shut down.")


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
