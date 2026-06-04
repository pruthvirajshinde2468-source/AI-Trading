"""
Credentials Template (Example)

IMPORTANT FOR BEGINNERS:
Do NOT put your real passwords or API keys in this file. Instead, follow these steps:
1. Duplicate/Copy this file in the same folder.
2. Rename the new copy to `credentials.py`.
3. Open `credentials.py` and replace the placeholder strings with your actual credentials.
4. Keep `credentials.py` secret. It is already added to `.gitignore` so it won't be pushed to GitHub.
"""

# =====================================================================
# MetaTrader 5 Connection Settings
# =====================================================================
# These are used to log in to your MT5 trading terminal to fetch real-time
# candle data. You can get these details from your broker (e.g. Tickmill, IC Markets).
MT5_LOGIN = 12345678                 # Your MT5 account number (usually an integer)
MT5_PASSWORD = "YourMT5PasswordHere"  # Your MT5 master/read-only password
MT5_SERVER = "Tickmill-Demo"         # The exact broker server name (e.g., "Tickmill-Demo" or "ICMarkets-Demo")

# =====================================================================
# Telegram Notification Bot Settings
# =====================================================================
# The co-pilot sends suggestions to your phone via Telegram.
# 1. Message @BotFather on Telegram, type /newbot, and follow prompts to get the token.
# 2. To get your chat_id, message @userinfobot or search for your ID in Telegram.
TELEGRAM_BOT_TOKEN = "1234567890:ABCdefGhIJKlmNoPQRsTUVwxyZ-example"
TELEGRAM_CHAT_ID = "987654321"       # Your personal Telegram user ID (or group chat ID)

# =====================================================================
# Anthropic API Settings
# =====================================================================
# Claude is used by the co-pilot to analyze the market narrative and explain
# the "Why" behind detected setups.
# Get your API key from https://console.anthropic.com/
ANTHROPIC_API_KEY = "sk-ant-api03-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"

# =====================================================================
# Macro Data Credentials
# =====================================================================
# FRED API (free, https://fred.stlouisfed.org/docs/api/api_key.html)
FRED_API_KEY = "your_fred_api_key_here"

# CFTC Socrata API (optional, for higher rate limits)
CFTC_APP_TOKEN = ""

