"""
Telegram Notification Delivery Handler

This module manages sending notifications to the user's phone via Telegram.
It formats trade suggestions, logs warning levels, and ensures the co-pilot
never crashes if the user is offline or Telegram's API is temporarily down.

Why we rate-limit (3 seconds):
Telegram's Bot API enforces strict rate limits (typically max 30 messages per second
overall, but spam limits apply to individual chats). To avoid throttling (HTTP 429),
we enforce a minimum 3-second delay between outgoing messages.

Why we catch errors:
The co-pilot must run continuously. If internet connectivity drops or Telegram is blocked,
we log the event and continue scanning instead of letting the program crash.
"""

import time
import json
import urllib.request
from loguru import logger

# Mapping warning levels to recognizable alert emojis.
LEVEL_EMOJIS = {
    "INFO": "ℹ️",
    "SETUP": "🎯",
    "WARNING": "⚠️",
    "CRITICAL": "🚨"
}


class TelegramNotifier:
    """
    Handles sending structured messages and trade setups to Telegram with rate limits.
    """

    def __init__(self, bot_token: str, chat_id: str):
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.last_sent_time = 0.0  # Timestamp of the last sent message (Unix epoch)
        self.rate_limit_seconds = 3.0

    def send_message(self, text: str, level: str = "INFO") -> bool:
        """
        Sends a standard text message prefixed with a level-based emoji.
        
        Args:
            text: The message body.
            level: The alert priority level ('INFO', 'SETUP', 'WARNING', 'CRITICAL').
        """
        level_upper = level.upper()
        emoji = LEVEL_EMOJIS.get(level_upper, "ℹ️")

        # Format message prefix. For SETUP, the header is generated in send_setup()
        # to avoid duplicating the emoji.
        if level_upper == "SETUP" and "SETUP:" in text:
            full_message = text
        else:
            full_message = f"{emoji} <b>{level_upper}</b>:\n{text}"

        return self._send_to_telegram(full_message)

    def send_setup(self, setup_dict: dict) -> bool:
        """
        Formats and sends a beautiful trade setup suggestion card.
        
        Args:
            setup_dict: Dictionary containing:
                - symbol: e.g., "EURUSD"
                - direction: "BUY" or "SELL"
                - entry: entry price
                - sl: stop loss price
                - tp: take profit price
                - lot_size: position size in lots
                - risk_amount: risk amount in dollars
                - risk_pct: risk percentage of account balance
                - confidence: percentage integer (e.g. 72)
                - reason: string containing trade reasoning
                - daily_pnl: current daily profit/loss amount (e.g. -15.00)
                - daily_pnl_pct: current daily profit/loss percentage (e.g. -0.15)
                - risk_budget_left: remaining daily risk budget in dollars (e.g. 25.00)
        """
        symbol = setup_dict.get("symbol", "EURUSD").upper()
        direction = setup_dict.get("direction", "BUY").upper()
        entry = setup_dict.get("entry", 0.0)
        sl = setup_dict.get("sl", 0.0)
        tp = setup_dict.get("tp", 0.0)
        lot_size = setup_dict.get("lot_size", 0.01)
        risk_amount = setup_dict.get("risk_amount", 0.0)
        risk_pct = setup_dict.get("risk_pct", 1.0)
        confidence = setup_dict.get("confidence", 50)
        reason = setup_dict.get("reason", "No reason provided.")
        daily_pnl = setup_dict.get("daily_pnl", 0.0)
        daily_pnl_pct = setup_dict.get("daily_pnl_pct", 0.0)
        risk_budget_left = setup_dict.get("risk_budget_left", 0.0)

        # Decide precision based on symbol type (e.g. Gold is 2 decimals, standard pairs 4/5)
        decimals = 2 if ("XAU" in symbol or "JPY" in symbol) else 4

        # Calculate pip distances
        pip_multiplier = 10.0 if "XAU" in symbol else (100.0 if "JPY" in symbol else 10000.0)
        sl_pips = abs(entry - sl) * pip_multiplier
        tp_pips = abs(tp - entry) * pip_multiplier
        rr_ratio = tp_pips / sl_pips if sl_pips > 0 else 0.0

        # Construct a beautiful visual message block
        # We use HTML tags supported by Telegram (<b>, <code>, <i>, <pre>)
        card = (
            f"🎯 <b>SETUP: {symbol} {direction}</b>\n"
            f"───────────────────\n"
            f"Entry: <code>{entry:.{decimals}f}</code>\n"
            f"Stop Loss: <code>{sl:.{decimals}f}</code> (-{sl_pips:.0f} pips)\n"
            f"Take Profit: <code>{tp:.{decimals}f}</code> (+{tp_pips:.0f} pips, R:R 1:{rr_ratio:.1f})\n\n"
            f"Position Size: <b>{lot_size:.2f} lots</b>\n"
            f"Risk: <b>${risk_amount:.2f}</b> ({risk_pct:.1f}% of balance)\n\n"
            f"Confidence: <b>{confidence}%</b>\n"
            f"Why: <i>{reason}</i>\n\n"
            f"Daily P&L: <b>${daily_pnl:+.2f} ({daily_pnl_pct:+.2f}%)</b> | Risk budget left: <b>${risk_budget_left:.2f}</b>\n\n"
            f"⚠️ <i>This is a suggestion, not financial advice.</i>\n"
            f"   <i>You decide whether to take the trade.</i>"
        )

        return self.send_message(card, level="SETUP")

    def _send_to_telegram(self, message: str) -> bool:
        """
        Internal method to enforce rate-limiting and post HTTP data to Telegram API.
        """
        # Enforce rate limit (max 1 message per 3 seconds)
        current_time = time.time()
        time_since_last = current_time - self.last_sent_time
        if time_since_last < self.rate_limit_seconds:
            sleep_duration = self.rate_limit_seconds - time_since_last
            logger.debug(f"Rate limiter active. Sleeping for {sleep_duration:.2f}s...")
            time.sleep(sleep_duration)

        # Check for placeholder credential values
        if not self.bot_token or self.bot_token.startswith("1234567890:"):
            logger.warning(
                "Telegram Bot Token is not configured or is set to placeholder.\n"
                f"Notification text would have been:\n{message}"
            )
            # Update timestamp to emulate a successful call block
            self.last_sent_time = time.time()
            return False

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": message,
            "parse_mode": "HTML"
        }

        try:
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=data,
                headers={"Content-Type": "application/json"}
            )
            # Request timeout of 8 seconds to prevent hanging the scan thread
            with urllib.request.urlopen(req, timeout=8) as response:
                resp_payload = json.loads(response.read().decode("utf-8"))
                
                if resp_payload.get("ok"):
                    self.last_sent_time = time.time()
                    logger.info("Telegram message sent successfully.")
                    return True
                else:
                    error_desc = resp_payload.get("description", "Unknown error")
                    logger.error(f"Telegram API rejection: {error_desc}")
                    return False

        except Exception as e:
            # Catching connection failures, timeouts, etc.
            # Never raise so that co-pilot stays alive.
            logger.error(f"Failed to reach Telegram servers. Network/API might be down. Error: {e}")
            return False
