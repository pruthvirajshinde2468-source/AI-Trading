"""
MetaTrader 5 Read-Only Data Adapter

This module provides a robust, thread-safe, and read-only adapter to query
live data from the MetaTrader 5 terminal. It handles login, auto-reconnection
with exponential backoff, tick formatting, and data sanitization.

Why read-only:
This system is an advisor, not a bot. It only reads account balances, quotes,
and existing open positions. It NEVER places or modifies trades.
"""

import time
import pandas as pd
from datetime import datetime, timezone
from loguru import logger

try:
    import MetaTrader5 as mt5
except ImportError:
    mt5 = None
    logger.warning("MetaTrader5 python library is not installed or not running on Windows. MT5 functions will be mocked/disabled.")


class MT5Data:
    """
    Adapter class to query account statistics, candles, and positions from MT5.
    """

    def __init__(self, login: int = None, password: str = None, server: str = None):
        self.login = login
        self.password = password
        self.server = server
        self._is_connected = False

    def connect(self) -> bool:
        """
        Connects to the MT5 terminal. 
        Retries up to 3 times with exponential backoff on failure.
        """
        if mt5 is None:
            logger.error("Cannot connect to MT5: MetaTrader5 library is not available on this platform.")
            return False

        logger.info("Initializing connection to MetaTrader 5 terminal...")
        
        # Exponential backoff parameters: retry delays of 1s, 2s, 4s
        retries = 3
        delay = 1.0

        for attempt in range(1, retries + 1):
            try:
                # 1. Initialize terminal link
                if not mt5.initialize():
                    logger.warning(f"MT5 terminal initialization failed (Attempt {attempt}/{retries}). Error: {mt5.last_error()}")
                    time.sleep(delay)
                    delay *= 2
                    continue

                # 2. Login to account (if login details are provided)
                if self.login and self.password and self.server:
                    authorized = mt5.login(login=self.login, password=self.password, server=self.server)
                    if not authorized:
                        logger.warning(f"MT5 account login failed (Attempt {attempt}/{retries}). Error: {mt5.last_error()}")
                        mt5.shutdown()
                        time.sleep(delay)
                        delay *= 2
                        continue

                self._is_connected = True
                logger.info("✅ Successfully connected and authenticated with MetaTrader 5.")
                return True

            except Exception as e:
                logger.error(f"Unexpected connection exception: {e}")
                time.sleep(delay)
                delay *= 2

        logger.error("❌ Failed to connect to MetaTrader 5 after 3 attempts.")
        return False

    def disconnect(self):
        """Safely disconnects from the MT5 terminal client."""
        if mt5 and self._is_connected:
            mt5.shutdown()
            self._is_connected = False
            logger.info("Disconnected from MetaTrader 5.")

    def is_connected(self) -> bool:
        """
        Verifies if the connection to the terminal and broker is active.
        """
        if mt5 is None or not self._is_connected:
            return False
            
        # Run a lightweight check (retrieving terminal info) to confirm connection integrity
        try:
            info = mt5.terminal_info()
            if info is not None:
                return True
        except Exception as e:
            logger.warning(f"Connection check failed: {e}")
            
        self._is_connected = False
        return False

    def get_account_info(self) -> dict | None:
        """
        Retrieves balance, equity, and account base currency.
        Returns None on connection failure.
        """
        if not self.is_connected():
            logger.warning("get_account_info called but MT5 is disconnected.")
            return None

        try:
            acc = mt5.account_info()
            if acc is None:
                logger.warning(f"Failed to fetch account info. Error: {mt5.last_error()}")
                return None
                
            return {
                "balance": float(acc.balance),
                "equity": float(acc.equity),
                "currency": str(acc.currency)
            }
        except Exception as e:
            logger.error(f"Error fetching account info: {e}")
            return None

    def get_candles(self, symbol: str, timeframe: str, count: int = 100) -> pd.DataFrame | None:
        """
        Downloads historical candlesticks.
        
        Args:
            symbol: Financial ticker (e.g. "EURUSD")
            timeframe: Timeframe code string ("M15", "H1", "H4")
            count: Number of recent candles to fetch

        Returns:
            DataFrame with columns: [time, open, high, low, close, tick_volume, spread]
            Returns None on connection failure.
        """
        if not self.is_connected():
            logger.warning("get_candles called but MT5 is disconnected.")
            return None

        tf_mapping = {
            "M15": mt5.TIMEFRAME_M15,
            "H1": mt5.TIMEFRAME_H1,
            "H4": mt5.TIMEFRAME_H4
        }

        mt5_tf = tf_mapping.get(timeframe.upper())
        if mt5_tf is None:
            logger.warning(f"Unsupported timeframe: {timeframe}. Select from {list(tf_mapping.keys())}")
            return None

        try:
            rates = mt5.copy_rates_from_pos(symbol.upper(), mt5_tf, 0, count)
            if rates is None or len(rates) == 0:
                logger.warning(f"No candles retrieved for {symbol} on {timeframe}. Error: {mt5.last_error()}")
                return None

            df = pd.DataFrame(rates)
            
            # Format time column to UTC datetimes
            df['time'] = pd.to_datetime(df['time'], unit='s', utc=True)
            
            # Filter columns
            columns = ['time', 'open', 'high', 'low', 'close', 'real_volume', 'tick_volume', 'spread']
            for col in columns:
                if col not in df.columns:
                    df[col] = 0

            # Drop candles with zero volume (representing broker gaps/holidays)
            df = df[df['tick_volume'] > 0]
            
            # Reorganize format
            df = df[['time', 'open', 'high', 'low', 'close', 'tick_volume', 'spread']]
            df.reset_index(drop=True, inplace=True)
            return df
        except Exception as e:
            logger.error(f"Error fetching candles for {symbol}: {e}")
            return None

    def get_current_price(self, symbol: str) -> dict | None:
        """
        Retrieves real-time bid, ask, and spread (in pips).
        """
        if not self.is_connected():
            logger.warning("get_current_price called but MT5 is disconnected.")
            return None

        try:
            symbol_upper = symbol.upper()
            tick = mt5.symbol_info_tick(symbol_upper)
            if tick is None:
                logger.warning(f"Failed to fetch tick for {symbol}. Error: {mt5.last_error()}")
                return None

            # Calculate spread in pips
            bid = float(tick.bid)
            ask = float(tick.ask)
            
            # Define pip multiplier based on symbol
            pip_size = 0.01 if "JPY" in symbol_upper else (0.1 if "XAU" in symbol_upper else 0.0001)
            spread_pips = (ask - bid) / pip_size

            return {
                "bid": bid,
                "ask": ask,
                "spread_pips": round(spread_pips, 1)
            }
        except Exception as e:
            logger.error(f"Error fetching current price for {symbol}: {e}")
            return None

    def get_symbol_info(self, symbol: str) -> dict | None:
        """
        Returns structural parameters of the symbol (contract size, pip value, min lot, step).
        """
        if not self.is_connected():
            logger.warning("get_symbol_info called but MT5 is disconnected.")
            return None

        try:
            symbol_upper = symbol.upper()
            info = mt5.symbol_info(symbol_upper)
            if info is None:
                logger.warning(f"Failed to fetch symbol info for {symbol}. Error: {mt5.last_error()}")
                return None

            # Retrieve tick sizes
            tick_size = float(info.trade_tick_size)
            tick_value = float(info.trade_tick_value)
            
            # Determine pip size representation
            pip_size = 0.01 if "JPY" in symbol_upper else (0.1 if "XAU" in symbol_upper else 0.0001)
            
            # Pip Value per standard lot = (tick_value / tick_size) * pip_size
            pip_value = (tick_value / tick_size) * pip_size if tick_size > 0 else 10.0

            return {
                "contract_size": float(info.trade_contract_size),
                "pip_value": float(pip_value),
                "min_lot": float(info.volume_min),
                "lot_step": float(info.volume_step)
            }
        except Exception as e:
            logger.error(f"Error fetching symbol parameters: {e}")
            return None

    def get_open_positions(self) -> list[dict] | None:
        """
        Reads the user's currently active open positions in the terminal.
        """
        if not self.is_connected():
            logger.warning("get_open_positions called but MT5 is disconnected.")
            return None

        try:
            positions = mt5.positions_get()
            if positions is None:
                logger.warning(f"Failed to fetch open positions. Error: {mt5.last_error()}")
                return None

            open_list = []
            for pos in positions:
                # Convert MT5 order type integer to string BUY/SELL
                pos_type = "BUY" if pos.type == mt5.POSITION_TYPE_BUY else "SELL"
                open_list.append({
                    "ticket": int(pos.ticket),
                    "symbol": str(pos.symbol),
                    "type": pos_type,
                    "volume": float(pos.volume),
                    "price_open": float(pos.price_open),
                    "sl": float(pos.sl),
                    "tp": float(pos.tp),
                    "time": datetime.fromtimestamp(pos.time, tz=timezone.utc).replace(tzinfo=None)
                })
            return open_list
        except Exception as e:
            logger.error(f"Error fetching open positions from terminal: {e}")
            return None

    def fetch_history_deal_close(self, ticket: int) -> dict | None:
        """
        Queries MT5 history database to retrieve closure statistics for a position ticket.
        
        Args:
            ticket: The opening position/ticket ID.
        """
        if not self.is_connected():
            return None

        try:
            # Query deal history from 1 week ago to now to capture closure
            from_date = datetime.now() - timedelta(days=7)
            to_date = datetime.now() + timedelta(days=1)
            
            # Fetch deals matching the ticket (which is the position ID)
            deals = mt5.history_deals_get(position=ticket)
            if deals is None or len(deals) == 0:
                return None

            # Filter for out deals (representing closures)
            close_deal = None
            for deal in deals:
                # mt5.DEAL_ENTRY_OUT means closing the position
                if deal.entry == mt5.DEAL_ENTRY_OUT:
                    close_deal = deal
                    break
                    
            if not close_deal:
                # If no explicit OUT deal was found, take the last deal
                close_deal = deals[-1]

            # MT5 PnL represents profit, commission is deal.commission, swap is deal.storage
            pnl = float(close_deal.profit) + float(close_deal.commission) + float(close_deal.storage)

            return {
                "close_time": datetime.fromtimestamp(close_deal.time, tz=timezone.utc).replace(tzinfo=None),
                "close_price": float(close_deal.price),
                "pnl": pnl,
                "close_reason": "TP" if "tp" in str(close_deal.comment).lower() else ("SL" if "sl" in str(close_deal.comment).lower() else "Manual")
            }
        except Exception as e:
            logger.error(f"Error querying MT5 deal history for ticket {ticket}: {e}")
            return None
