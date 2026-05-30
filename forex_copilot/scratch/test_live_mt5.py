"""
Live MT5 Connection Verification Script

This script verifies that the co-pilot can establish a live connection to your
actual MT5 trading terminal, authenticate with your broker demo account,
and retrieve live account metrics and candlesticks.

How to run:
1. Ensure your MetaTrader 5 desktop terminal is open and running on your computer.
2. In your terminal, run:
   python scratch/test_live_mt5.py
"""

import os
import sys
from loguru import logger

# Configure path resolution to handle package imports
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
grandparent_dir = os.path.dirname(parent_dir)
if grandparent_dir not in sys.path:
    sys.path.insert(0, grandparent_dir)

from forex_copilot.config import credentials
from forex_copilot.core.mt5_data import MT5Data


def run_verification():
    logger.info("Initializing Live MT5 Connection Check...")
    
    # Initialize connection using credentials configured by the user
    loader = MT5Data(
        login=credentials.MT5_LOGIN,
        password=credentials.MT5_PASSWORD,
        server=credentials.MT5_SERVER
    )
    
    # 1. Connect
    success = loader.connect()
    if not success:
        logger.error(
            "❌ Connection failed! Make sure that:\n"
            "  1. Your MT5 desktop terminal is open and logged into your account.\n"
            "  2. The credentials.py variables match your account details.\n"
            "  3. You are running on Windows."
        )
        return
        
    try:
        # 2. Fetch Account Info
        logger.info("Retrieving account statistics...")
        info = loader.get_account_info()
        if info:
            print("\n" + "="*40)
            print("📊 METATRADER 5 ACCOUNT DETAILS")
            print("="*40)
            print(f"Balance:  ${info['balance']:,.2f}")
            print(f"Equity:   ${info['equity']:,.2f}")
            print(f"Currency: {info['currency']}")
            print("="*40 + "\n")
        else:
            logger.warning("Could not retrieve account details.")

        # 3. Fetch symbol parameters
        logger.info("Retrieving symbol parameters for EURUSD...")
        sym_info = loader.get_symbol_info("EURUSD")
        if sym_info:
            print("="*40)
            print("🎯 EURUSD SYMBOL PARAMETERS")
            print("="*40)
            print(f"Contract Size: {sym_info['contract_size']:,} units")
            print(f"Pip Value:     ${sym_info['pip_value']:.2f} per lot")
            print(f"Min Lot:       {sym_info['min_lot']} lots")
            print(f"Lot Step:      {sym_info['lot_step']} lots")
            print("="*40 + "\n")

        # 4. Fetch last 20 candles of EURUSD H1
        logger.info("Fetching last 20 candles for EURUSD on H1...")
        df = loader.get_candles("EURUSD", "H1", 20)
        if df is not None and not df.empty:
            print("="*80)
            print("🕯️ LAST 20 EURUSD H1 CANDLESTICKS (UTC)")
            print("="*80)
            print(df.to_string(index=False))
            print("="*80 + "\n")
            logger.info("✅ Live MT5 data is flowing correctly!")
        else:
            logger.warning("Could not fetch candlestick data. Verify symbol name or internet connection.")

    finally:
        # 5. Disconnect
        loader.disconnect()
        logger.info("Verification routine complete. Disconnected from terminal.")


if __name__ == "__main__":
    run_verification()
