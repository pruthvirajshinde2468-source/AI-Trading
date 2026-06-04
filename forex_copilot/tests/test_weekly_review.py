"""
Tests for Phase 6: Weekly Review Stats, Dashboard Queries, and Pattern Lab
"""

import os
import sys
import pytest
from datetime import datetime, timedelta

project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from forex_copilot.journal.trade_journal import TradeJournal, Suggestion, TradeTaken
from forex_copilot.ai.weekly_review import (
    compute_weekly_stats, _build_review_prompt, generate_weekly_review
)


# ── Fixtures ──────────────────────────────────────────────────────────

@pytest.fixture
def journal(tmp_path):
    return TradeJournal(db_path=str(tmp_path / "test.db"))


def _closed_trade(journal, symbol="EURUSD", pnl=50.0, offset_hours=2,
                  confidence=75.0, detector="support_resistance"):
    """Insert a closed trade optionally linked to a suggestion."""
    session = journal.Session()
    open_t = datetime.utcnow() - timedelta(hours=offset_hours + 1)
    close_t = datetime.utcnow() - timedelta(hours=offset_hours)

    sugg = Suggestion(
        ts=open_t, symbol=symbol.upper(), side="BUY",
        entry=1.0850, sl=1.0830, tp=1.0900,
        lot_size=0.1, risk_amount=10.0, confidence=confidence,
        detector_name=detector,
    )
    session.add(sugg)
    session.flush()

    trade = TradeTaken(
        suggestion_id=sugg.id,
        ticket=abs(hash(f"{symbol}{pnl}{offset_hours}")) % 999_999,
        symbol=symbol.upper(), side="BUY",
        entry=1.0851, sl=1.0830, tp=1.0900, lot_size=0.1,
        open_time=open_t, close_time=close_t,
        close_price=1.0900 if pnl > 0 else 1.0830,
        pnl=pnl, close_reason="TP" if pnl > 0 else "SL",
    )
    session.add(trade)
    session.commit()
    session.close()


# =====================================================================
# Stats calculator
# =====================================================================

class TestComputeWeeklyStats:

    def test_empty_returns_zeros(self):
        s = compute_weekly_stats([], [], [])
        assert s["total_trades"] == 0
        assert s["win_rate"] == 0.0
        assert s["total_pnl"] == 0.0
        assert s["profit_factor"] is None

    def test_win_rate_and_pnl(self):
        trades = [
            {"pnl": 50.0,  "open_time": datetime.utcnow(), "close_time": datetime.utcnow()},
            {"pnl": 30.0,  "open_time": datetime.utcnow(), "close_time": datetime.utcnow()},
            {"pnl": -20.0, "open_time": datetime.utcnow(), "close_time": datetime.utcnow()},
        ]
        s = compute_weekly_stats(trades, [], [])
        assert s["total_trades"] == 3
        assert s["wins"] == 2
        assert s["losses"] == 1
        assert abs(s["win_rate"] - 2 / 3) < 0.001
        assert abs(s["total_pnl"] - 60.0) < 0.001

    def test_profit_factor(self):
        trades = [
            {"pnl": 100.0, "open_time": datetime.utcnow(), "close_time": datetime.utcnow()},
            {"pnl": -40.0, "open_time": datetime.utcnow(), "close_time": datetime.utcnow()},
        ]
        s = compute_weekly_stats(trades, [], [])
        assert abs(s["profit_factor"] - 2.5) < 0.001

    def test_confidence_buckets(self):
        trades = [
            {"pnl": 50.0, "open_time": datetime.utcnow(), "close_time": datetime.utcnow(), "confidence": 85.0},
            {"pnl": -30.0, "open_time": datetime.utcnow(), "close_time": datetime.utcnow(), "confidence": 85.0},
            {"pnl": 20.0, "open_time": datetime.utcnow(), "close_time": datetime.utcnow(), "confidence": 70.0},
            {"pnl": -10.0, "open_time": datetime.utcnow(), "close_time": datetime.utcnow(), "confidence": 50.0},
        ]
        s = compute_weekly_stats(trades, [], [])
        assert s["by_confidence"]["80+"]["total"] == 2
        assert s["by_confidence"]["80+"]["wins"] == 1
        assert s["by_confidence"]["60-79"]["total"] == 1
        assert s["by_confidence"]["60-79"]["wins"] == 1
        assert s["by_confidence"]["40-59"]["total"] == 1
        assert s["by_confidence"]["40-59"]["wins"] == 0

    def test_avg_r_multiple(self):
        trades = [
            {"pnl": 20.0, "open_time": datetime.utcnow(), "close_time": datetime.utcnow(), "r_multiple": 2.0},
            {"pnl": -10.0, "open_time": datetime.utcnow(), "close_time": datetime.utcnow(), "r_multiple": -1.0},
        ]
        s = compute_weekly_stats(trades, [], [])
        assert abs(s["avg_r_multiple"] - 0.5) < 0.001

    def test_holding_time_split(self):
        now = datetime.utcnow()
        trades = [
            {"pnl": 30.0, "open_time": now - timedelta(hours=3), "close_time": now - timedelta(hours=1)},
            {"pnl": -20.0, "open_time": now - timedelta(hours=5), "close_time": now - timedelta(hours=4)},
        ]
        s = compute_weekly_stats(trades, [], [])
        assert abs(s["avg_hold_winner_hrs"] - 2.0) < 0.01
        assert abs(s["avg_hold_loser_hrs"] - 1.0) < 0.01

    def test_suggestion_and_skipped_counts(self):
        suggs = [{"was_taken": True}, {"was_taken": False}, {"was_taken": None}]
        skipped = [s for s in suggs if s["was_taken"] is False]
        s = compute_weekly_stats([], suggs, skipped)
        assert s["suggestions_sent"] == 3
        assert s["skipped_count"] == 1


# =====================================================================
# Prompt formation
# =====================================================================

class TestBuildReviewPrompt:

    def test_required_sections_present(self):
        prompt = _build_review_prompt({"total_trades": 5}, [], [])
        assert "Objective stats" in prompt
        assert "All trades" in prompt
        assert "All skipped suggestions" in prompt
        assert "biggest patterns" in prompt
        assert "behavioral observation" in prompt
        assert "concrete experiment" in prompt

    def test_stats_json_embedded(self):
        prompt = _build_review_prompt({"win_rate": 0.6, "total_trades": 10}, [], [])
        assert "0.6" in prompt
        assert "10" in prompt

    def test_no_python_none_in_json(self):
        prompt = _build_review_prompt({}, [], [])
        # JSON serialises None → null, not "None"
        assert "None" not in prompt


# =====================================================================
# Dashboard SQL queries
# =====================================================================

class TestDashboardQueries:

    def test_get_suggestions_for_period_shape(self, journal):
        session = journal.Session()
        session.add(Suggestion(
            ts=datetime.utcnow() - timedelta(hours=1),
            symbol="EURUSD", side="BUY",
            entry=1.085, sl=1.083, tp=1.090,
            lot_size=0.1, risk_amount=10.0, confidence=75.0,
        ))
        session.commit(); session.close()

        rows = journal.get_suggestions_for_period(
            datetime.utcnow() - timedelta(days=1), datetime.utcnow()
        )
        assert len(rows) == 1
        assert rows[0]["symbol"] == "EURUSD"
        assert "confidence" in rows[0]
        assert "detector_name" in rows[0]

    def test_get_trades_for_period_closed(self, journal):
        _closed_trade(journal, "EURUSD", 50.0, 2)
        _closed_trade(journal, "GBPUSD", -20.0, 3)
        rows = journal.get_trades_for_period(
            datetime.utcnow() - timedelta(days=7), datetime.utcnow()
        )
        assert len(rows) == 2
        symbols = {r["symbol"] for r in rows}
        assert "EURUSD" in symbols and "GBPUSD" in symbols

    def test_get_trades_r_multiple_computed(self, journal):
        _closed_trade(journal, "EURUSD", 20.0, 2, confidence=80.0)
        rows = journal.get_trades_for_period(
            datetime.utcnow() - timedelta(days=1), datetime.utcnow()
        )
        assert rows[0]["r_multiple"] == pytest.approx(2.0)  # 20 / 10 risk_amount

    def test_get_trades_include_open(self, journal):
        session = journal.Session()
        session.add(TradeTaken(
            ticket=999001, symbol="EURUSD", side="BUY",
            entry=1.085, sl=1.083, tp=1.090, lot_size=0.1,
            open_time=datetime.utcnow() - timedelta(hours=1),
        ))
        session.commit(); session.close()

        rows = journal.get_trades_for_period(
            datetime.utcnow() - timedelta(days=1), datetime.utcnow(),
            include_open=True,
        )
        assert len(rows) == 1
        assert rows[0]["close_time"] is None

    def test_get_alltime_stats_empty(self, journal):
        s = journal.get_alltime_stats()
        assert s["total_trades"] == 0
        assert s["win_rate_pct"] == 0.0
        assert s["best_trade"] is None
        assert s["worst_trade"] is None

    def test_get_alltime_stats_values(self, journal):
        _closed_trade(journal, "EURUSD", 100.0, 5)
        _closed_trade(journal, "GBPUSD", -40.0, 6)
        s = journal.get_alltime_stats()
        assert s["total_trades"] == 2
        assert abs(s["win_rate_pct"] - 50.0) < 0.1
        assert abs(s["total_pnl"] - 60.0) < 0.1
        assert abs(s["profit_factor"] - 2.5) < 0.1
        assert s["best_trade"]["symbol"] == "EURUSD"
        assert s["worst_trade"]["symbol"] == "GBPUSD"

    def test_equity_snapshots_roundtrip(self, journal):
        journal.add_equity_snapshot(10_000.0, 10_000.0)
        journal.add_equity_snapshot(10_050.0, 10_000.0)
        snaps = journal.get_equity_snapshots(datetime.utcnow() - timedelta(hours=1))
        assert len(snaps) == 2
        assert snaps[0]["equity"] == pytest.approx(10_000.0)
        assert snaps[1]["equity"] == pytest.approx(10_050.0)


# =====================================================================
# Pattern Lab
# =====================================================================

class TestPatternLab:

    def test_empty_does_not_crash(self, journal):
        d = journal.get_pattern_lab_data(datetime.utcnow() - timedelta(days=7))
        assert d["total_trades"] == 0
        assert d.get("by_hour") == {} or d.get("by_hour") is not None

    def test_win_rate_by_pair(self, journal):
        _closed_trade(journal, "EURUSD", 50.0, 2)
        _closed_trade(journal, "EURUSD", 30.0, 3)
        _closed_trade(journal, "EURUSD", -20.0, 4)
        d = journal.get_pattern_lab_data(datetime.utcnow() - timedelta(days=7))
        eu = d["by_pair"]["EURUSD"]
        assert eu["total"] == 3
        assert eu["wins"] == 2

    def test_confidence_bucket_split(self, journal):
        _closed_trade(journal, "EURUSD", 50.0, 2, confidence=85.0)
        _closed_trade(journal, "EURUSD", 40.0, 3, confidence=82.0)
        _closed_trade(journal, "EURUSD", -20.0, 4, confidence=45.0)
        d = journal.get_pattern_lab_data(datetime.utcnow() - timedelta(days=7))
        assert d["by_confidence"]["80+"]["total"] == 2
        assert d["by_confidence"]["80+"]["wins"] == 2
        assert d["by_confidence"]["40-59"]["total"] == 1
        assert d["by_confidence"]["40-59"]["wins"] == 0

    def test_r_multiple_average(self, journal):
        _closed_trade(journal, "EURUSD", 20.0, 2)  # r = 20/10 = 2.0
        _closed_trade(journal, "EURUSD", -10.0, 3)  # r = -10/10 = -1.0
        d = journal.get_pattern_lab_data(datetime.utcnow() - timedelta(days=7))
        avg_r = d["r_multiples_by_detector"].get("support_resistance")
        assert avg_r == pytest.approx(0.5)


# =====================================================================
# Weekly review edge cases
# =====================================================================

class TestWeeklyReviewEdgeCases:

    def test_not_enough_data_message(self, journal):
        review = generate_weekly_review(journal, api_key="sk-ant-api03-xxxx", min_trades=5)
        assert "not enough" in review.lower()

    def test_ai_unavailable_fallback(self, journal):
        for i in range(5):
            _closed_trade(journal, "EURUSD", 20.0 if i % 2 == 0 else -10.0, offset_hours=i + 2)
        review = generate_weekly_review(journal, api_key="sk-ant-api03-xxxx", min_trades=5)
        assert review
        assert "AI Unavailable" in review

    def test_review_saves_file(self, journal, tmp_path, monkeypatch):
        # Point _save_review at tmp_path so the test doesn't write to the real project
        import forex_copilot.ai.weekly_review as wr_mod

        def _fake_save(text):
            path = str(tmp_path / "review.md")
            with open(path, "w") as f:
                f.write(text)
            return path

        monkeypatch.setattr(wr_mod, "_save_review", _fake_save)

        for i in range(5):
            _closed_trade(journal, "EURUSD", 20.0 if i % 2 == 0 else -10.0, offset_hours=i + 2)

        generate_weekly_review(journal, api_key="sk-ant-api03-xxxx", min_trades=5)
        assert os.path.exists(str(tmp_path / "review.md"))
