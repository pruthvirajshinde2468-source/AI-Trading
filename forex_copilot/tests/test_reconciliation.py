"""
Tests for Phase 5: Reconciliation, Telegram Reply Parsing, and Summary Metrics

Covers:
    - Auto-linking positions to suggestions (within 5-pip / 30-minute tolerances)
    - Manual trade detection (no matching suggestion)
    - Closed trade processing via fetch_history_deal_func callback
    - Telegram reply command parsing ("taken", "taken 1.0852", "skipped", "skipped: reason")
    - get_suggestion_by_telegram_msg_id lookup
    - mark_suggestion_taken / mark_suggestion_skipped
    - get_summary_metrics aggregation
"""

import os
import sys
import pytest
from datetime import datetime, timedelta

# Ensure the project root is on the Python path for absolute imports
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from forex_copilot.journal.trade_journal import TradeJournal, Suggestion, TradeTaken
from forex_copilot.delivery.telegram_bot import TelegramNotifier


# =====================================================================
# Fixtures
# =====================================================================

@pytest.fixture
def journal(tmp_path):
    """Creates a fresh in-memory-like journal using a temporary SQLite file."""
    db_path = str(tmp_path / "test_journal.db")
    return TradeJournal(db_path=db_path)


@pytest.fixture
def notifier():
    """Creates a TelegramNotifier with placeholder credentials (no real network calls)."""
    return TelegramNotifier(bot_token="1234567890:FAKE", chat_id="999999")


def _insert_suggestion(journal, symbol="EURUSD", side="BUY", entry=1.0850,
                        sl=1.0830, tp=1.0900, ts_offset_minutes=0,
                        telegram_message_id=None):
    """
    Helper to directly insert a Suggestion row for testing.
    Returns the suggestion_id.
    """
    session = journal.Session()
    try:
        sugg = Suggestion(
            ts=datetime.utcnow() - timedelta(minutes=ts_offset_minutes),
            symbol=symbol.upper(),
            side=side.upper(),
            entry=entry,
            sl=sl,
            tp=tp,
            lot_size=0.10,
            risk_amount=10.0,
            confidence=75.0,
            reasoning_text="Test suggestion",
            telegram_message_id=telegram_message_id
        )
        session.add(sugg)
        session.commit()
        return sugg.id
    finally:
        session.close()


# =====================================================================
# Telegram Reply Parsing Tests
# =====================================================================

class TestReplyParsing:
    """Tests the static _parse_reply_command method on TelegramNotifier."""

    def test_taken_simple(self):
        action, price, reason = TelegramNotifier._parse_reply_command("taken")
        assert action == "taken"
        assert price is None
        assert reason is None

    def test_taken_with_price(self):
        action, price, reason = TelegramNotifier._parse_reply_command("taken 1.0852")
        assert action == "taken"
        assert price == pytest.approx(1.0852)
        assert reason is None

    def test_taken_with_at_sign_price(self):
        action, price, reason = TelegramNotifier._parse_reply_command("taken @ 1.0852")
        assert action == "taken"
        assert price == pytest.approx(1.0852)

    def test_taken_uppercase(self):
        action, price, reason = TelegramNotifier._parse_reply_command("TAKEN")
        assert action == "taken"
        assert price is None

    def test_taken_with_gold_price(self):
        action, price, reason = TelegramNotifier._parse_reply_command("taken 2350.50")
        assert action == "taken"
        assert price == pytest.approx(2350.50)

    def test_skipped_simple(self):
        action, price, reason = TelegramNotifier._parse_reply_command("skipped")
        assert action == "skipped"
        assert price is None
        assert reason is None

    def test_skipped_with_colon_reason(self):
        action, price, reason = TelegramNotifier._parse_reply_command("skipped: too late")
        assert action == "skipped"
        assert reason == "too late"

    def test_skipped_without_colon_reason(self):
        action, price, reason = TelegramNotifier._parse_reply_command("skipped too late")
        assert action == "skipped"
        assert reason == "too late"

    def test_skip_shorthand(self):
        action, price, reason = TelegramNotifier._parse_reply_command("skip")
        assert action == "skipped"
        assert reason is None

    def test_skip_with_reason(self):
        action, price, reason = TelegramNotifier._parse_reply_command("skip: spread too wide")
        assert action == "skipped"
        assert reason == "spread too wide"

    def test_unrecognized_command(self):
        action, price, reason = TelegramNotifier._parse_reply_command("hello world")
        assert action is None
        assert price is None
        assert reason is None

    def test_empty_string(self):
        action, price, reason = TelegramNotifier._parse_reply_command("")
        assert action is None

    def test_taken_mixed_case(self):
        action, price, reason = TelegramNotifier._parse_reply_command("Taken @ 1.2345")
        assert action == "taken"
        assert price == pytest.approx(1.2345)


# =====================================================================
# Suggestion Lookup by Telegram Message ID
# =====================================================================

class TestSuggestionLookup:
    """Tests the get_suggestion_by_telegram_msg_id method."""

    def test_found(self, journal):
        sid = _insert_suggestion(journal, telegram_message_id=12345)
        result = journal.get_suggestion_by_telegram_msg_id(12345)
        assert result is not None
        assert result["id"] == sid
        assert result["symbol"] == "EURUSD"
        assert result["side"] == "BUY"
        assert result["entry"] == pytest.approx(1.0850)

    def test_not_found(self, journal):
        _insert_suggestion(journal, telegram_message_id=12345)
        result = journal.get_suggestion_by_telegram_msg_id(99999)
        assert result is None

    def test_none_message_id(self, journal):
        _insert_suggestion(journal)  # No telegram_message_id
        result = journal.get_suggestion_by_telegram_msg_id(12345)
        assert result is None


# =====================================================================
# Mark Suggestion Taken / Skipped
# =====================================================================

class TestMarkSuggestion:
    """Tests mark_suggestion_taken and mark_suggestion_skipped."""

    def test_mark_taken(self, journal):
        sid = _insert_suggestion(journal)
        result = journal.mark_suggestion_taken(
            suggestion_id=sid,
            actual_entry=1.0852,
            ticket=-sid,  # Dummy ticket from Telegram reply
            notes="Via Telegram"
        )
        assert result is True

        # Verify suggestion was_taken is True
        session = journal.Session()
        sugg = session.query(Suggestion).filter(Suggestion.id == sid).first()
        assert sugg.was_taken is True

        # Verify TradeTaken was created
        trade = session.query(TradeTaken).filter(TradeTaken.suggestion_id == sid).first()
        assert trade is not None
        assert trade.ticket == -sid
        assert trade.entry == pytest.approx(1.0852)
        session.close()

    def test_mark_skipped_no_reason(self, journal):
        sid = _insert_suggestion(journal)
        result = journal.mark_suggestion_skipped(sid)
        assert result is True

        session = journal.Session()
        sugg = session.query(Suggestion).filter(Suggestion.id == sid).first()
        assert sugg.was_taken is False
        assert sugg.skipped_reason is None
        session.close()

    def test_mark_skipped_with_reason(self, journal):
        sid = _insert_suggestion(journal)
        result = journal.mark_suggestion_skipped(sid, reason="too late")
        assert result is True

        session = journal.Session()
        sugg = session.query(Suggestion).filter(Suggestion.id == sid).first()
        assert sugg.was_taken is False
        assert sugg.skipped_reason == "too late"
        session.close()

    def test_mark_nonexistent_suggestion(self, journal):
        result = journal.mark_suggestion_taken(999, 1.0, 12345)
        assert result is False

        result = journal.mark_suggestion_skipped(999)
        assert result is False


# =====================================================================
# Reconciliation: Auto-Linking
# =====================================================================

class TestReconciliation:
    """Tests the reconcile_positions method for auto-linking and manual trades."""

    def test_auto_link_within_5_pips(self, journal):
        """Position within 5 pips and 30 minutes of a suggestion should auto-link."""
        sid = _insert_suggestion(
            journal, symbol="EURUSD", side="BUY",
            entry=1.0850, ts_offset_minutes=10  # 10 minutes ago
        )

        open_positions = [{
            "ticket": 100001,
            "symbol": "EURUSD",
            "type": "BUY",
            "volume": 0.10,
            "price_open": 1.0853,  # 3 pips away (within 5)
            "sl": 1.0830,
            "tp": 1.0900,
            "time": datetime.utcnow()  # Now
        }]

        result = journal.reconcile_positions(open_positions)
        assert len(result) == 1

        # Verify the suggestion was marked as taken
        session = journal.Session()
        sugg = session.query(Suggestion).filter(Suggestion.id == sid).first()
        assert sugg.was_taken is True

        # Verify TradeTaken was linked to suggestion
        trade = session.query(TradeTaken).filter(TradeTaken.ticket == 100001).first()
        assert trade is not None
        assert trade.suggestion_id == sid
        assert "Auto-linked" in trade.notes
        session.close()

    def test_no_link_beyond_5_pips(self, journal):
        """Position > 5 pips away from suggestion should be logged as manual."""
        _insert_suggestion(
            journal, symbol="EURUSD", side="BUY",
            entry=1.0850, ts_offset_minutes=5
        )

        open_positions = [{
            "ticket": 100002,
            "symbol": "EURUSD",
            "type": "BUY",
            "volume": 0.10,
            "price_open": 1.0870,  # 20 pips away — too far
            "sl": 1.0830,
            "tp": 1.0900,
            "time": datetime.utcnow()
        }]

        result = journal.reconcile_positions(open_positions)
        assert len(result) == 1

        session = journal.Session()
        trade = session.query(TradeTaken).filter(TradeTaken.ticket == 100002).first()
        assert trade is not None
        assert trade.suggestion_id is None  # Not linked
        assert "manual" in trade.notes.lower()
        session.close()

    def test_no_link_beyond_30_minutes(self, journal):
        """Position opened > 30 minutes after suggestion should be manual."""
        _insert_suggestion(
            journal, symbol="EURUSD", side="BUY",
            entry=1.0850, ts_offset_minutes=60  # Suggestion was 60 mins ago
        )

        open_positions = [{
            "ticket": 100003,
            "symbol": "EURUSD",
            "type": "BUY",
            "volume": 0.10,
            "price_open": 1.0851,  # 1 pip — close enough
            "sl": 1.0830,
            "tp": 1.0900,
            "time": datetime.utcnow()  # Now — 60 mins after suggestion
        }]

        result = journal.reconcile_positions(open_positions)
        assert len(result) == 1

        session = journal.Session()
        trade = session.query(TradeTaken).filter(TradeTaken.ticket == 100003).first()
        assert trade is not None
        assert trade.suggestion_id is None
        session.close()

    def test_manual_trade_no_suggestions(self, journal):
        """Position with no recent suggestions at all should be a manual trade."""
        open_positions = [{
            "ticket": 100004,
            "symbol": "GBPUSD",
            "type": "SELL",
            "volume": 0.05,
            "price_open": 1.2700,
            "sl": 1.2730,
            "tp": 1.2650,
            "time": datetime.utcnow()
        }]

        result = journal.reconcile_positions(open_positions)
        assert len(result) == 1

        session = journal.Session()
        trade = session.query(TradeTaken).filter(TradeTaken.ticket == 100004).first()
        assert trade.suggestion_id is None
        assert "manual" in trade.notes.lower()
        session.close()

    def test_updates_dynamic_parameters(self, journal):
        """Existing trade should get updated SL/TP when position is still open."""
        # First reconciliation creates the trade
        open_positions = [{
            "ticket": 100005,
            "symbol": "EURUSD",
            "type": "BUY",
            "volume": 0.10,
            "price_open": 1.0850,
            "sl": 1.0830,
            "tp": 1.0900,
            "time": datetime.utcnow()
        }]
        journal.reconcile_positions(open_positions)

        # Second reconciliation with updated SL/TP (user moved stops)
        open_positions[0]["sl"] = 1.0840
        open_positions[0]["tp"] = 1.0920
        journal.reconcile_positions(open_positions)

        session = journal.Session()
        trade = session.query(TradeTaken).filter(TradeTaken.ticket == 100005).first()
        assert trade.sl == pytest.approx(1.0840)
        assert trade.tp == pytest.approx(1.0920)
        session.close()

    def test_jpy_pip_size(self, journal):
        """JPY pairs should use 0.01 pip size for the 5-pip threshold."""
        sid = _insert_suggestion(
            journal, symbol="USDJPY", side="BUY",
            entry=150.500, sl=150.300, tp=150.800,
            ts_offset_minutes=5
        )

        open_positions = [{
            "ticket": 100006,
            "symbol": "USDJPY",
            "type": "BUY",
            "volume": 0.10,
            "price_open": 150.540,  # 4 pips away (within 5 for JPY)
            "sl": 150.300,
            "tp": 150.800,
            "time": datetime.utcnow()
        }]

        journal.reconcile_positions(open_positions)

        session = journal.Session()
        trade = session.query(TradeTaken).filter(TradeTaken.ticket == 100006).first()
        assert trade.suggestion_id == sid
        session.close()

    def test_gold_pip_size(self, journal):
        """XAUUSD should use 0.1 pip size for the 5-pip threshold."""
        sid = _insert_suggestion(
            journal, symbol="XAUUSD", side="BUY",
            entry=2350.00, sl=2345.00, tp=2360.00,
            ts_offset_minutes=5
        )

        open_positions = [{
            "ticket": 100007,
            "symbol": "XAUUSD",
            "type": "BUY",
            "volume": 0.10,
            "price_open": 2350.40,  # 4 pips away for gold (0.4 / 0.1 = 4)
            "sl": 2345.00,
            "tp": 2360.00,
            "time": datetime.utcnow()
        }]

        journal.reconcile_positions(open_positions)

        session = journal.Session()
        trade = session.query(TradeTaken).filter(TradeTaken.ticket == 100007).first()
        assert trade.suggestion_id == sid
        session.close()


# =====================================================================
# Closed Trade Sync
# =====================================================================

class TestClosedTradeSync:
    """Tests that reconcile_positions detects closed trades via callback."""

    def test_closed_trade_updates_pnl(self, journal):
        """When a previously-open trade disappears from active positions,
        its closure should be fetched and stored."""
        # Step 1: Create an open trade via reconciliation
        open_positions = [{
            "ticket": 200001,
            "symbol": "EURUSD",
            "type": "BUY",
            "volume": 0.10,
            "price_open": 1.0850,
            "sl": 1.0830,
            "tp": 1.0900,
            "time": datetime.utcnow()
        }]
        journal.reconcile_positions(open_positions)

        # Step 2: Reconcile with empty positions (trade closed)
        close_info = {
            "close_time": datetime.utcnow(),
            "close_price": 1.0900,
            "pnl": 45.0,
            "close_reason": "TP"
        }

        def mock_fetch_deal(ticket):
            if ticket == 200001:
                return close_info
            return None

        journal.reconcile_positions([], fetch_history_deal_func=mock_fetch_deal)

        session = journal.Session()
        trade = session.query(TradeTaken).filter(TradeTaken.ticket == 200001).first()
        assert trade.close_time is not None
        assert trade.close_price == pytest.approx(1.0900)
        assert trade.pnl == pytest.approx(45.0)
        assert trade.close_reason == "TP"
        session.close()

    def test_closed_trade_no_callback(self, journal):
        """Without a fetch callback, closed trades should remain unchanged."""
        open_positions = [{
            "ticket": 200002,
            "symbol": "EURUSD",
            "type": "BUY",
            "volume": 0.10,
            "price_open": 1.0850,
            "sl": 1.0830,
            "tp": 1.0900,
            "time": datetime.utcnow()
        }]
        journal.reconcile_positions(open_positions)

        # Reconcile with empty positions but no callback
        journal.reconcile_positions([])

        session = journal.Session()
        trade = session.query(TradeTaken).filter(TradeTaken.ticket == 200002).first()
        assert trade.close_time is None  # Not updated
        session.close()


# =====================================================================
# Summary Metrics
# =====================================================================

class TestSummaryMetrics:
    """Tests the get_summary_metrics aggregation."""

    def test_empty_database(self, journal):
        """Summary should return zeroes for an empty database."""
        metrics = journal.get_summary_metrics()
        assert metrics["suggestions_count"] == 0
        assert metrics["trades_count"] == 0
        assert metrics["win_rate_pct"] == 0.0
        assert metrics["total_pnl"] == 0.0

    def test_counts_suggestions(self, journal):
        """Should count today's suggestions correctly."""
        _insert_suggestion(journal, ts_offset_minutes=0)
        _insert_suggestion(journal, symbol="GBPUSD", ts_offset_minutes=0)

        metrics = journal.get_summary_metrics()
        assert metrics["suggestions_count"] == 2

    def test_taken_skipped_ratio(self, journal):
        """Should compute correct taken/skipped ratios."""
        sid1 = _insert_suggestion(journal)
        sid2 = _insert_suggestion(journal, symbol="GBPUSD")
        sid3 = _insert_suggestion(journal, symbol="XAUUSD", entry=2350.0, sl=2340.0, tp=2370.0)

        journal.mark_suggestion_taken(sid1, 1.0850, -sid1)
        journal.mark_suggestion_taken(sid2, 1.2700, -sid2)
        journal.mark_suggestion_skipped(sid3, reason="spread too wide")

        metrics = journal.get_summary_metrics()
        assert metrics["taken_count"] == 2
        assert metrics["skipped_count"] == 1
        assert metrics["taken_ratio_pct"] == pytest.approx(66.67, abs=0.5)

    def test_win_loss_pnl(self, journal):
        """Should compute win/loss counts and total P&L from closed trades."""
        session = journal.Session()

        # Insert 2 closed trades: one winning, one losing
        trade1 = TradeTaken(
            ticket=300001, symbol="EURUSD", side="BUY",
            entry=1.0850, sl=1.0830, tp=1.0900, lot_size=0.10,
            open_time=datetime.utcnow() - timedelta(hours=2),
            close_time=datetime.utcnow() - timedelta(hours=1),
            close_price=1.0900, pnl=50.0, close_reason="TP"
        )
        trade2 = TradeTaken(
            ticket=300002, symbol="GBPUSD", side="SELL",
            entry=1.2700, sl=1.2730, tp=1.2650, lot_size=0.10,
            open_time=datetime.utcnow() - timedelta(hours=2),
            close_time=datetime.utcnow() - timedelta(hours=1),
            close_price=1.2730, pnl=-30.0, close_reason="SL"
        )
        session.add_all([trade1, trade2])
        session.commit()
        session.close()

        metrics = journal.get_summary_metrics()
        assert metrics["trades_count"] == 2
        assert metrics["win_count"] == 1
        assert metrics["loss_count"] == 1
        assert metrics["win_rate_pct"] == pytest.approx(50.0)
        assert metrics["total_pnl"] == pytest.approx(20.0)


# =====================================================================
# Telegram-to-DB Integration (Dummy Ticket Reconciliation)
# =====================================================================

class TestTelegramDummyTicketReconciliation:
    """
    Tests that when a user marks a suggestion as 'taken' via Telegram (creating
    a dummy negative ticket), the reconciler later syncs it with the real MT5 ticket.
    """

    def test_dummy_ticket_synced_with_real_position(self, journal):
        """Dummy -sid ticket should be updated to real MT5 ticket on reconciliation."""
        sid = _insert_suggestion(
            journal, symbol="EURUSD", side="BUY",
            entry=1.0850, ts_offset_minutes=5
        )

        # Simulate user replying "taken" via Telegram (creates dummy ticket)
        journal.mark_suggestion_taken(sid, actual_entry=1.0852, ticket=-sid, notes="Via Telegram")

        # Now MT5 shows the real open position
        open_positions = [{
            "ticket": 400001,
            "symbol": "EURUSD",
            "type": "BUY",
            "volume": 0.10,
            "price_open": 1.0852,
            "sl": 1.0830,
            "tp": 1.0900,
            "time": datetime.utcnow()
        }]

        journal.reconcile_positions(open_positions)

        session = journal.Session()
        # The dummy ticket should now be updated to the real ticket
        trade = session.query(TradeTaken).filter(TradeTaken.suggestion_id == sid).first()
        assert trade is not None
        assert trade.ticket == 400001
        assert "Synced with MT5 ticket" in trade.notes

        # The old dummy ticket should no longer exist
        dummy = session.query(TradeTaken).filter(TradeTaken.ticket == -sid).first()
        assert dummy is None
        session.close()
