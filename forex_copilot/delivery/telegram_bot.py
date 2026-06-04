"""
Telegram Notification & Polling Handler

This module manages sending notifications to the user's phone via Telegram,
and polls for user replies to act on suggestions ("taken", "skipped") as well
as slash commands (/summary, /review).

Why we rate-limit (3 seconds):
Telegram's Bot API enforces strict rate limits (typically max 30 messages per second
overall, but spam limits apply to individual chats). To avoid throttling (HTTP 429),
we enforce a minimum 3-second delay between outgoing messages.

Why we catch errors:
The co-pilot must run continuously. If internet connectivity drops or Telegram is blocked,
we log the event and continue scanning instead of letting the program crash.

Return values:
    _send_to_telegram / send_message / send_setup all return:
        int  — the Telegram message_id on success (truthy, so old boolean checks still work)
        None — on failure (falsy, same as old False)
"""

import re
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
    Also polls for user replies (taken / skipped) and slash commands (/summary, /review).
    """

    def __init__(self, bot_token: str, chat_id: str, api_key: str = ""):
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.api_key = api_key or ""
        self.last_sent_time = 0.0  # Timestamp of the last sent message (Unix epoch)
        self.rate_limit_seconds = 3.0
        # Tracks the last processed update_id so we don't re-process old messages.
        # Telegram's getUpdates offset works like a cursor — setting offset = last_id + 1
        # tells the server to only return newer updates.
        self.update_offset = 0

    # =====================================================================
    # Sending
    # =====================================================================

    def send_message(self, text: str, level: str = "INFO"):
        """
        Sends a standard text message prefixed with a level-based emoji.

        Args:
            text: The message body.
            level: The alert priority level ('INFO', 'SETUP', 'WARNING', 'CRITICAL').

        Returns:
            int (message_id) on success, None on failure.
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

    def send_setup(self, setup_dict: dict):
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
                - raw_score: detector's raw score (e.g. 85)
                - ai_confidence: Claude's confidence (e.g. 72)
                - reason: string containing trade reasoning
                - daily_pnl: current daily profit/loss amount (e.g. -15.00)
                - daily_pnl_pct: current daily profit/loss percentage (e.g. -0.15)
                - risk_budget_left: remaining daily risk budget in dollars (e.g. 25.00)

        Returns:
            int (message_id) on success, None on failure.
        """
        symbol = setup_dict.get("symbol", "EURUSD").upper()
        direction = setup_dict.get("direction", "BUY").upper()
        entry = setup_dict.get("entry", 0.0)
        sl = setup_dict.get("sl", 0.0)
        tp = setup_dict.get("tp", 0.0)
        lot_size = setup_dict.get("lot_size", 0.01)
        risk_amount = setup_dict.get("risk_amount", 0.0)
        risk_pct = setup_dict.get("risk_pct", 1.0)
        raw_score = setup_dict.get("raw_score", 50.0)
        ai_confidence = setup_dict.get("ai_confidence", 50.0)
        reason = setup_dict.get("reason", "No reason provided.")
        daily_pnl = setup_dict.get("daily_pnl", 0.0)
        daily_pnl_pct = setup_dict.get("daily_pnl_pct", 0.0)
        risk_budget_left = setup_dict.get("risk_budget_left", 0.0)
        macro_summary = setup_dict.get("macro_summary")
        next_event = setup_dict.get("next_event")

        # Decide precision based on symbol type (e.g. Gold is 2 decimals, standard pairs 4/5)
        decimals = 2 if ("XAU" in symbol or "JPY" in symbol) else 4

        # Calculate pip distances
        pip_multiplier = 10.0 if "XAU" in symbol else (100.0 if "JPY" in symbol else 10000.0)
        sl_pips = abs(entry - sl) * pip_multiplier
        tp_pips = abs(tp - entry) * pip_multiplier
        rr_ratio = tp_pips / sl_pips if sl_pips > 0 else 0.0

        # Construct a beautiful visual message block
        # We use HTML tags supported by Telegram (<b>, <code>, <i>, <pre>)
        card_parts = [
            f"🎯 <b>SETUP: {symbol} {direction}</b>",
            f"───────────────────",
            f"Entry: <code>{entry:.{decimals}f}</code>",
            f"Stop Loss: <code>{sl:.{decimals}f}</code> (-{sl_pips:.0f} pips)",
            f"Take Profit: <code>{tp:.{decimals}f}</code> (+{tp_pips:.0f} pips, R:R 1:{rr_ratio:.1f})\n",
            f"Position Size: <b>{lot_size:.2f} lots</b>",
            f"Risk: <b>${risk_amount:.2f}</b> ({risk_pct:.1f}% of balance)\n",
            f"Detector Score: <b>{raw_score:.0f}/100</b>",
            f"Claude Confidence: <b>{ai_confidence:.0f}/100</b>\n",
            f"Why: <i>{reason}</i>\n"
        ]

        if macro_summary:
            card_parts.append(f"🌐 Macro: {macro_summary}")
        
        card_parts.append(f"📅 Next: {next_event or 'No high-impact events in 24h'}\n")

        card_parts.extend([
            f"Daily P&L: <b>${daily_pnl:+.2f} ({daily_pnl_pct:+.2f}%)</b> | Risk budget left: <b>${risk_budget_left:.2f}</b>\n",
            f"⚠️ <i>This is a suggestion, not financial advice.</i>",
            f"   <i>You decide whether to take the trade.</i>"
        ])

        card = "\n".join(card_parts)

        return self.send_message(card, level="SETUP")


    def _send_reply(self, reply_to_message_id: int, text: str):
        """
        Sends a reply to a specific Telegram message (used for confirmation responses).

        Returns:
            int (message_id) on success, None on failure.
        """
        if not self.bot_token or self.bot_token.startswith("1234567890:"):
            logger.warning(f"Telegram placeholder token — reply would have been:\n{text}")
            return None

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "reply_to_message_id": reply_to_message_id
        }

        try:
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                url, data=data,
                headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=8) as response:
                resp_payload = json.loads(response.read().decode("utf-8"))
                if resp_payload.get("ok"):
                    msg_id = resp_payload["result"]["message_id"]
                    self.last_sent_time = time.time()
                    return msg_id
        except Exception as e:
            logger.error(f"Failed to send Telegram reply: {e}")
        return None

    def _send_to_telegram(self, message: str):
        """
        Internal method to enforce rate-limiting and post HTTP data to Telegram API.

        Returns:
            int — the message_id from Telegram's response on success.
            None — on any failure (placeholder token, network error, API rejection).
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
            return None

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
                    msg_id = resp_payload["result"]["message_id"]
                    logger.info(f"Telegram message sent successfully (message_id={msg_id}).")
                    return msg_id
                else:
                    error_desc = resp_payload.get("description", "Unknown error")
                    logger.error(f"Telegram API rejection: {error_desc}")
                    return None

        except Exception as e:
            # Catching connection failures, timeouts, etc.
            # Never raise so that co-pilot stays alive.
            logger.error(f"Failed to reach Telegram servers. Network/API might be down. Error: {e}")
            return None

    # =====================================================================
    # Polling & Command Processing
    # =====================================================================

    def poll_updates(self, journal) -> int:
        """
        Polls the Telegram Bot API for new messages, processes user replies
        to setup suggestions and handles slash commands.

        Supported reply commands (user replies to a setup card message):
            "taken"              — marks suggestion as taken at the suggested entry
            "taken 1.0852"       — marks suggestion as taken at a custom entry price
            "taken @ 1.0852"     — same as above (@ is optional)
            "skipped"            — marks suggestion as skipped (no reason)
            "skipped: too late"  — marks suggestion as skipped with a reason
            "skipped too late"   — same (colon is optional)

        Supported slash commands:
            /summary             — replies with today's performance summary
            /review              — stub acknowledging weekly review request

        Args:
            journal: TradeJournal instance for database operations.

        Returns:
            int — number of updates processed in this poll cycle.
        """
        # Don't poll if token is a placeholder
        if not self.bot_token or self.bot_token.startswith("1234567890:"):
            return 0

        url = (
            f"https://api.telegram.org/bot{self.bot_token}/getUpdates"
            f"?offset={self.update_offset}&timeout=1&allowed_updates=[\"message\"]"
        )

        try:
            req = urllib.request.Request(url)
            with urllib.request.urlopen(req, timeout=10) as response:
                data = json.loads(response.read().decode("utf-8"))

            if not data.get("ok"):
                logger.warning(f"Telegram getUpdates returned not-ok: {data}")
                return 0

            updates = data.get("result", [])
            processed = 0

            for update in updates:
                update_id = update["update_id"]
                # Always advance offset even if we skip the message
                self.update_offset = update_id + 1

                message = update.get("message")
                if not message:
                    continue

                # Only process messages from our configured chat
                msg_chat_id = str(message.get("chat", {}).get("id", ""))
                if msg_chat_id != str(self.chat_id):
                    continue

                text = (message.get("text") or "").strip()
                if not text:
                    continue

                # ----- Slash commands (not replies) -----
                if text.startswith("/summary"):
                    self._handle_summary_command(journal, message["message_id"])
                    processed += 1
                    continue

                if text.startswith("/review"):
                    self._handle_review_command(message["message_id"], journal)
                    processed += 1
                    continue

                if text.startswith("/news"):
                    self._handle_news_command(message["message_id"])
                    processed += 1
                    continue

                # ----- Reply-based commands (must be a reply to a setup card) -----
                reply_to = message.get("reply_to_message")
                if not reply_to:
                    continue  # Not a reply — ignore

                original_msg_id = reply_to["message_id"]

                # Look up the suggestion that was sent with this message_id
                suggestion = journal.get_suggestion_by_telegram_msg_id(original_msg_id)
                if not suggestion:
                    logger.debug(f"Reply to message {original_msg_id} doesn't match any suggestion.")
                    continue

                # Parse the reply command
                action, entry_price, reason = self._parse_reply_command(text)

                if action == "taken":
                    # Use custom entry price if provided, otherwise use suggested entry
                    actual_entry = entry_price if entry_price is not None else suggestion["entry"]
                    # Create a dummy negative ticket (will be reconciled with real MT5 ticket later)
                    dummy_ticket = -suggestion["id"]
                    journal.mark_suggestion_taken(
                        suggestion_id=suggestion["id"],
                        actual_entry=actual_entry,
                        ticket=dummy_ticket,
                        notes=f"Marked via Telegram reply"
                    )
                    # Format confirmation
                    decimals = 2 if ("XAU" in suggestion["symbol"] or "JPY" in suggestion["symbol"]) else 4
                    self._send_reply(
                        message["message_id"],
                        f"✅ Logged as <b>TAKEN</b> @ <code>{actual_entry:.{decimals}f}</code>\n"
                        f"(Will sync with MT5 ticket automatically)"
                    )
                    logger.info(f"User marked Suggestion #{suggestion['id']} as TAKEN via Telegram.")
                    processed += 1

                elif action == "skipped":
                    journal.mark_suggestion_skipped(
                        suggestion_id=suggestion["id"],
                        reason=reason
                    )
                    reason_text = f" — <i>{reason}</i>" if reason else ""
                    self._send_reply(
                        message["message_id"],
                        f"⏭️ Logged as <b>SKIPPED</b>{reason_text}"
                    )
                    logger.info(f"User marked Suggestion #{suggestion['id']} as SKIPPED via Telegram.")
                    processed += 1

                else:
                    logger.debug(f"Unrecognized reply text: '{text}'")

            return processed

        except Exception as e:
            logger.error(f"Error polling Telegram updates: {e}")
            return 0

    # =====================================================================
    # Command Handlers
    # =====================================================================

    def _handle_summary_command(self, journal, reply_to_msg_id: int):
        """
        Responds to /summary with today's performance stats.
        """
        try:
            metrics = journal.get_summary_metrics()

            if not metrics:
                self._send_reply(reply_to_msg_id, "⚠️ Could not retrieve summary data.")
                return

            summary_text = (
                f"📊 <b>Daily Summary — {metrics.get('date', 'Today')}</b>\n"
                f"───────────────────\n"
                f"Suggestions Sent: <b>{metrics.get('suggestions_count', 0)}</b>\n"
                f"Taken: <b>{metrics.get('taken_count', 0)}</b> | "
                f"Skipped: <b>{metrics.get('skipped_count', 0)}</b> | "
                f"Taken Rate: <b>{metrics.get('taken_ratio_pct', 0):.0f}%</b>\n\n"
                f"Closed Trades: <b>{metrics.get('trades_count', 0)}</b>\n"
                f"Wins: <b>{metrics.get('win_count', 0)}</b> | "
                f"Losses: <b>{metrics.get('loss_count', 0)}</b> | "
                f"Win Rate: <b>{metrics.get('win_rate_pct', 0):.0f}%</b>\n\n"
                f"Net P&L: <b>${metrics.get('total_pnl', 0):+.2f}</b>\n"
                f"Active Trades: <b>{metrics.get('active_trades_count', 0)}</b>"
            )
            self._send_reply(reply_to_msg_id, summary_text)

        except Exception as e:
            logger.error(f"Error handling /summary command: {e}")
            self._send_reply(reply_to_msg_id, f"⚠️ Error generating summary: {e}")

    def _handle_review_command(self, reply_to_msg_id: int, journal=None):
        """
        Generates and sends the weekly AI review in response to /review.
        Requires journal and a configured API key (stored on self.api_key).
        """
        if not journal:
            self._send_reply(reply_to_msg_id, "⚠️ Weekly review unavailable — journal not connected.")
            return

        self._send_reply(reply_to_msg_id, "⏳ Generating weekly review… this may take 15–30 seconds.")
        try:
            from forex_copilot.ai.weekly_review import generate_weekly_review
            generate_weekly_review(journal, self.api_key, telegram=self)
        except Exception as e:
            logger.error(f"Weekly review generation failed: {e}")
            self._send_reply(reply_to_msg_id, f"⚠️ Error generating review: {e}")

    def _handle_news_command(self, reply_to_msg_id: int):
        """
        Responds to /news with today's/upcoming high-impact news events.
        """
        try:
            from forex_copilot.detectors.news_aware import NewsAwarenessDetector
            from forex_copilot.config import settings
            
            detector = NewsAwarenessDetector()
            currencies = []
            for pair in settings.ALLOWED_PAIRS:
                currencies.extend(detector.get_currencies_for_symbol(pair))
            currencies = list(set(currencies))
            if not currencies:
                currencies = ["USD", "EUR"]
                
            upcoming = detector.get_upcoming_events(currencies, max_hours=24)
            
            if not upcoming:
                self._send_reply(reply_to_msg_id, "📅 <b>Economic News</b>\nNo upcoming high-impact events for your pairs in the next 24 hours.")
                return
                
            lines = ["📅 <b>Upcoming High-Impact News (Next 24h)</b>", "───────────────────"]
            for e in upcoming:
                # Format time nicely, e.g. HH:MM UTC
                time_str = e["date"].strftime("%H:%M UTC")
                lines.append(f"• <b>{e['country']}</b>: {e['title']} at <code>{time_str}</code>")
                
            self._send_reply(reply_to_msg_id, "\n".join(lines))
        except Exception as e:
            logger.error(f"Error handling /news command: {e}")
            self._send_reply(reply_to_msg_id, f"⚠️ Error fetching news calendar: {e}")

    # =====================================================================
    # Reply Parsing Helpers
    # =====================================================================

    @staticmethod
    def _parse_reply_command(text: str) -> tuple:
        """
        Parses a user's reply text into an action and optional parameters.

        Supported formats:
            "taken"              → ("taken", None, None)
            "taken 1.0852"       → ("taken", 1.0852, None)
            "taken @ 1.0852"     → ("taken", 1.0852, None)
            "skipped"            → ("skipped", None, None)
            "skipped: too late"  → ("skipped", None, "too late")
            "skipped too late"   → ("skipped", None, "too late")

        Returns:
            tuple of (action: str|None, entry_price: float|None, reason: str|None)
        """
        cleaned = text.strip().lower()

        # --- TAKEN ---
        if cleaned.startswith("taken"):
            rest = cleaned[5:].strip()
            if not rest:
                return ("taken", None, None)

            # Remove optional "@" prefix: "taken @ 1.0852" → "1.0852"
            rest = rest.lstrip("@").strip()

            # Try to parse a float entry price
            try:
                entry_price = float(rest)
                return ("taken", entry_price, None)
            except ValueError:
                # Could not parse price — treat entire rest as notes
                return ("taken", None, None)

        # --- SKIPPED ---
        if cleaned.startswith("skipped") or cleaned.startswith("skip"):
            # Normalize "skip" to "skipped"
            if cleaned.startswith("skipped"):
                rest = cleaned[7:].strip()
            else:
                rest = cleaned[4:].strip()

            if not rest:
                return ("skipped", None, None)

            # Remove optional colon separator: "skipped: too late" → "too late"
            rest = rest.lstrip(":").strip()

            return ("skipped", None, rest if rest else None)

        return (None, None, None)
