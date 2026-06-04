"""
Weekly AI Trading Review Generator

Pulls the last 7 days of trades and suggestions from the journal, computes
objective statistics, and asks Claude to identify behavioural patterns.
Results are saved to logs/reviews/YYYY-WW.md and optionally sent to Telegram.
"""

import os
import json
from datetime import datetime, timedelta
from loguru import logger

try:
    import anthropic
except ImportError:
    anthropic = None

MIN_TRADES_FOR_REVIEW = 5


# =====================================================================
# Stats computation (pure — no DB access, easily unit-tested)
# =====================================================================

def compute_weekly_stats(trades: list, suggestions: list, skipped: list) -> dict:
    """
    Computes objective trading statistics from raw trade/suggestion data.

    Args:
        trades:      list of trade dicts from get_trades_for_period()
        suggestions: list of suggestion dicts from get_suggestions_for_period()
        skipped:     subset of suggestions where was_taken == False

    Returns:
        dict of aggregated statistics
    """
    closed = [t for t in trades if t.get("pnl") is not None]
    wins = [t for t in closed if t["pnl"] > 0]
    losses = [t for t in closed if t["pnl"] < 0]

    total = len(closed)
    win_rate = len(wins) / total if total > 0 else 0.0
    total_pnl = sum(t["pnl"] for t in closed)
    gross_profit = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in losses))
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else None

    # Win rate by UTC hour of entry
    by_hour: dict = {}
    for t in closed:
        h = t["open_time"].hour if t.get("open_time") else 0
        entry = by_hour.setdefault(str(h), {"wins": 0, "total": 0})
        entry["total"] += 1
        if t["pnl"] > 0:
            entry["wins"] += 1
    for v in by_hour.values():
        v["win_rate"] = v["wins"] / v["total"] if v["total"] > 0 else 0.0

    # Win rate by detector
    by_detector: dict = {}
    for t in closed:
        d = t.get("detector_name") or "unknown"
        entry = by_detector.setdefault(d, {"wins": 0, "total": 0})
        entry["total"] += 1
        if t["pnl"] > 0:
            entry["wins"] += 1
    for v in by_detector.values():
        v["win_rate"] = v["wins"] / v["total"] if v["total"] > 0 else 0.0

    # Win rate by AI confidence bucket
    by_confidence: dict = {
        "40-59": {"wins": 0, "total": 0, "win_rate": 0.0},
        "60-79": {"wins": 0, "total": 0, "win_rate": 0.0},
        "80+":   {"wins": 0, "total": 0, "win_rate": 0.0},
    }
    for t in closed:
        conf = t.get("confidence")
        if conf is not None:
            bk = "40-59" if conf < 60 else ("60-79" if conf < 80 else "80+")
            by_confidence[bk]["total"] += 1
            if t["pnl"] > 0:
                by_confidence[bk]["wins"] += 1
    for v in by_confidence.values():
        v["win_rate"] = v["wins"] / v["total"] if v["total"] > 0 else 0.0

    # R-multiples
    r_multiples = [t["r_multiple"] for t in closed if t.get("r_multiple") is not None]
    avg_r = sum(r_multiples) / len(r_multiples) if r_multiples else None

    # Average holding time (hours) for winners vs losers
    def _hold_hours(t):
        if t.get("open_time") and t.get("close_time"):
            return (t["close_time"] - t["open_time"]).total_seconds() / 3600
        return None

    hold_winners = [h for t in wins for h in [_hold_hours(t)] if h is not None]
    hold_losers = [h for t in losses for h in [_hold_hours(t)] if h is not None]
    avg_hold_winner = sum(hold_winners) / len(hold_winners) if hold_winners else None
    avg_hold_loser = sum(hold_losers) / len(hold_losers) if hold_losers else None

    # Average slippage between suggested and actual entry
    slippages = [
        abs(t["entry"] - t["suggested_entry"])
        for t in closed
        if t.get("entry") is not None and t.get("suggested_entry") is not None
    ]
    avg_slippage = sum(slippages) / len(slippages) if slippages else None

    return {
        "total_trades": total,
        "win_rate": win_rate,
        "wins": len(wins),
        "losses": len(losses),
        "total_pnl": total_pnl,
        "gross_profit": gross_profit,
        "gross_loss": gross_loss,
        "profit_factor": profit_factor,
        "avg_r_multiple": avg_r,
        "by_hour": by_hour,
        "by_detector": by_detector,
        "by_confidence": by_confidence,
        "avg_hold_winner_hrs": avg_hold_winner,
        "avg_hold_loser_hrs": avg_hold_loser,
        "avg_slippage": avg_slippage,
        "suggestions_sent": len(suggestions),
        "skipped_count": len(skipped),
    }


def _build_review_prompt(stats: dict, trades: list, skipped: list) -> str:
    """Assembles the Claude prompt from stats + trade list."""
    stats_json = json.dumps(stats, indent=2, default=str)

    trades_summary = []
    for t in trades:
        if t.get("pnl") is None:
            continue
        hold = None
        if t.get("open_time") and t.get("close_time"):
            hold = round((t["close_time"] - t["open_time"]).total_seconds() / 3600, 1)
        trades_summary.append({
            "symbol": t.get("symbol"),
            "side": t.get("side"),
            "entry": t.get("entry"),
            "close_price": t.get("close_price"),
            "pnl": t.get("pnl"),
            "r_multiple": t.get("r_multiple"),
            "close_reason": t.get("close_reason"),
            "open_time_utc": str(t.get("open_time", "")),
            "hold_hours": hold,
            "confidence": t.get("confidence"),
            "detector": t.get("detector_name"),
            "reasoning": (t.get("reasoning_text") or "")[:200],
        })

    skipped_summary = [
        {
            "symbol": s.get("symbol"),
            "side": s.get("side"),
            "reason": s.get("skipped_reason"),
            "ts": str(s.get("ts", "")),
        }
        for s in skipped
    ]

    trades_json = json.dumps(trades_summary, indent=2, default=str)
    skipped_json = json.dumps(skipped_summary, indent=2, default=str)

    return f"""You are reviewing one week of a developing trader's activity. Be honest and specific. Don't sugarcoat, don't catastrophize.

Objective stats (last 7 days):
{stats_json}

All trades (suggestion + outcome):
{trades_json}

All skipped suggestions (with reasons if provided):
{skipped_json}

Produce a review in markdown with:
1. The 2-3 biggest patterns you see (good or bad). Use specific numbers.
2. The single most important behavioral observation (e.g., "you take trades after 22:00 UTC and lose 70% of them — stop trading after 22:00").
3. What's working that they should keep doing.
4. One concrete experiment to try next week (specific and measurable).
5. Any signs of tilt or discipline breakdown (revenge trading, oversizing, trading outside the system, taking suggestions that violated risk rules and got lucky).

Be specific. "Trade better" is useless. "Your H1 EURUSD bounces won 4/5 but H4 XAUUSD bounces lost 3/3 — focus on H1 EURUSD next week" is useful."""


# =====================================================================
# Public API
# =====================================================================

def generate_weekly_review(
    journal,
    api_key: str,
    telegram=None,
    min_trades: int = MIN_TRADES_FOR_REVIEW,
) -> str:
    """
    Generates a weekly AI review of trading patterns.

    Args:
        journal:    TradeJournal instance
        api_key:    Anthropic API key (placeholder → skips Claude, returns raw stats)
        telegram:   Optional TelegramNotifier — if provided, sends condensed review
        min_trades: Minimum closed trades required; returns "not enough data" otherwise

    Returns:
        Markdown string (saved to logs/reviews/YYYY-WW.md)
    """
    end_dt = datetime.utcnow()
    start_dt = end_dt - timedelta(days=7)

    trades = journal.get_trades_for_period(start_dt, end_dt, include_open=False)
    suggestions = journal.get_suggestions_for_period(start_dt, end_dt)
    skipped = [s for s in suggestions if s.get("was_taken") is False]
    closed_trades = [t for t in trades if t.get("pnl") is not None]

    if len(closed_trades) < min_trades:
        review_text = (
            f"# Weekly Review — Not Enough Data\n\n"
            f"Only **{len(closed_trades)}** closed trade(s) in the last 7 days. "
            f"At least **{min_trades}** are needed for a meaningful pattern analysis.\n\n"
            f"Keep trading the system and check back next week."
        )
        _save_review(review_text)
        if telegram:
            telegram._send_to_telegram(
                f"📊 <b>Weekly Review</b>\n\nNot enough data — "
                f"{len(closed_trades)}/{min_trades} trades this week."
            )
        return review_text

    stats = compute_weekly_stats(trades, suggestions, skipped)
    is_placeholder = not api_key or api_key.startswith("sk-ant-api03-xxxx")

    if is_placeholder or not anthropic:
        review_text = (
            f"# Weekly Review — AI Unavailable\n\n"
            f"Claude API key is not configured. Raw stats:\n\n"
            f"```json\n{json.dumps(stats, indent=2, default=str)}\n```"
        )
    else:
        try:
            client = anthropic.Anthropic(api_key=api_key)
            prompt = _build_review_prompt(stats, trades, skipped)
            logger.info("Generating weekly review via Claude…")
            response = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=2000,
                messages=[{"role": "user", "content": prompt}],
            )
            review_text = response.content[0].text
            tok_in = response.usage.input_tokens
            tok_out = response.usage.output_tokens
            cost = (tok_in * 3.0 + tok_out * 15.0) / 1_000_000
            logger.info(f"Weekly review done. Tokens: {tok_in}+{tok_out}, ~${cost:.4f}")
        except Exception as e:
            logger.error(f"Claude weekly review failed: {e}")
            review_text = (
                f"# Weekly Review — Error\n\nFailed to generate: {e}\n\n"
                f"**Raw stats:**\n```json\n{json.dumps(stats, indent=2, default=str)}\n```"
            )

    _save_review(review_text)

    if telegram:
        _send_review_to_telegram(telegram, review_text)

    return review_text


def _save_review(review_text: str) -> str:
    """Saves review to logs/reviews/YYYY-WW.md. Returns the file path."""
    week_str = datetime.utcnow().strftime("%Y-W%W")
    here = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(here)
    logs_dir = os.path.join(project_dir, "logs", "reviews")
    os.makedirs(logs_dir, exist_ok=True)
    path = os.path.join(logs_dir, f"{week_str}.md")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}\n\n")
            f.write(review_text)
        logger.info(f"Weekly review saved to {path}")
    except Exception as e:
        logger.error(f"Failed to save weekly review: {e}")
    return path


def _send_review_to_telegram(telegram, review_text: str) -> None:
    """Sends the review to Telegram, splitting into ≤4000-char chunks."""
    MAX_LEN = 4000
    lines = []
    for line in review_text.split("\n"):
        if line.startswith("## "):
            lines.append(f"<b>{line[3:]}</b>")
        elif line.startswith("# "):
            lines.append(f"<b>{line[2:]}</b>")
        else:
            lines.append(line)
    body = "\n".join(lines)

    chunks = []
    while len(body) > MAX_LEN:
        split_at = body.rfind("\n\n", 0, MAX_LEN)
        if split_at == -1:
            split_at = MAX_LEN
        chunks.append(body[:split_at])
        body = body[split_at:].lstrip()
    if body:
        chunks.append(body)

    total = len(chunks)
    for i, chunk in enumerate(chunks):
        header = f"📊 <b>Weekly Review ({i+1}/{total})</b>\n\n" if total > 1 else "📊 <b>Weekly Review</b>\n\n"
        telegram._send_to_telegram(header + chunk)
