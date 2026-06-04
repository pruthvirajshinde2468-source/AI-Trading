"""
Application Settings & Risk Parameters

This module stores global settings and risk thresholds for the co-pilot.
These values are hard-coded to enforce strict risk discipline. The co-pilot
uses these to filter out low-probability setups, control exposure, and size
positions safely.
"""

# =====================================================================
# Market Scan Configuration
# =====================================================================

# Forex pairs or commodities we are allowed to scan. Limiting this helps
# maintain focus on high-liquidity assets with stable spreads.
ALLOWED_PAIRS = ["XAUUSD", "EURUSD"]

# Candlestick timeframes to scan.
# M15 (15 Minutes): Used for identifying short-term momentum and precise entry triggers.
# H1 (1 Hour): Used for local trend direction, support, and resistance.
# H4 (4 Hours): Used for major market structure, key daily support/resistance zones.
TIMEFRAMES_TO_SCAN = ["M15", "H1", "H4"]

# Frequency of the scanner loop in seconds (60 seconds = 1 minute).
# Since candle closes happen at interval boundaries, running every 60 seconds
# allows the system to detect new candle closes without overloading the CPU or APIs.
SCAN_INTERVAL_SECONDS = 60


# =====================================================================
# Strict Risk Management Rules
# =====================================================================

# Maximum percentage of account balance we are willing to lose in a single day.
# 0.04 = 4.0%. If closed losses + current floating risk exceed this, the co-pilot
# will block new suggestion alerts to prevent emotional revenge trading.
MAX_DAILY_LOSS = 0.04

# Maximum cumulative drawdown allowed on the account.
# 0.10 = 10.0%. If total account equity falls below 90% of the initial capital,
# all analysis stops. This acts as an ultimate circuit breaker.
MAX_TOTAL_LOSS = 0.10

# Risk percentage per individual trade suggestion.
# 0.01 = 1.0% of the current account balance.
# Position sizes are dynamically calculated using the entry and stop-loss distance
# to ensure we never lose more than this amount on a single invalid trade.
RISK_PER_TRADE = 0.01

# Minimum acceptable Risk-to-Reward (R:R) ratio.
# 1.5 means for every $1.00 risked, we must target at least $1.50 in potential profit.
# Suggestions with less than a 1:1.5 R:R are automatically discarded to maintain
# a positive mathematical expectancy over the long run.
MIN_RR_RATIO = 1.5

# Anti-overtrading filter.
# Limit the bot to sending a maximum of 5 trade suggestions per day to avoid spam
# and prevent taking low-quality setups during highly volatile, noisy market conditions.
MAX_SUGGESTIONS_PER_DAY = 5


# =====================================================================
# Technical Analysis & Signal Settings
# =====================================================================

# List of enabled trade setup detector modules.
# We start with the classic support and resistance detector.
ENABLED_DETECTORS = ["support_resistance", "trend_continuation"]
NEWS_PAUSE_ENABLED = True

# =====================================================================
# Macro Context Layer
# =====================================================================
MACRO_ENABLED = True

MACRO_CACHE_TTL_FRED = 21600       # 6 hours
MACRO_CACHE_TTL_ECB = 21600        # 6 hours  
MACRO_CACHE_TTL_COT = 86400        # 24 hours
MACRO_CACHE_TTL_CALENDAR = 14400   # 4 hours
MACRO_CACHE_TTL_GOLD = 3600        # 1 hour

