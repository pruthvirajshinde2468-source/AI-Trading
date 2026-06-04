"""
Forex Co-Pilot — Live Monitoring Dashboard

Run from the forex_copilot directory:
    streamlit run dashboard/app.py
"""

import os
import sys
from datetime import datetime, date, timedelta

# ── Python path ──────────────────────────────────────────────────────
_here = os.path.dirname(os.path.abspath(__file__))       # …/forex_copilot/dashboard
_project = os.path.dirname(_here)                        # …/forex_copilot
_repo = os.path.dirname(_project)                        # …/AI-Trading
if _repo not in sys.path:
    sys.path.insert(0, _repo)

import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from streamlit_autorefresh import st_autorefresh

from forex_copilot.journal.trade_journal import TradeJournal
from forex_copilot.config import settings

# ── Page config ───────────────────────────────────────────────────────
st.set_page_config(page_title="Forex Co-Pilot", page_icon="🎯", layout="wide")

# Auto-refresh every 15 seconds
_refresh_count = st_autorefresh(interval=15_000, key="fx_refresh")

DB_PATH = os.path.join(_project, "data", "trade_journal.db")


@st.cache_resource
def _get_journal() -> TradeJournal:
    return TradeJournal(db_path=DB_PATH)


journal = _get_journal()


# ── Formatting helpers ────────────────────────────────────────────────
def _pnl(v):
    return f"${v:+.2f}" if v is not None else "—"


def _bar_html(fraction: float, label: str) -> str:
    fraction = max(0.0, min(1.0, fraction))
    pct = fraction * 100
    color = "#28a745" if pct < 50 else ("#fd7e14" if pct < 80 else "#dc3545")
    return (
        f"<small>{label}</small>"
        f"<div style='background:#e9ecef;border-radius:5px;height:12px;margin:3px 0'>"
        f"<div style='background:{color};border-radius:5px;height:12px;width:{pct:.1f}%'></div>"
        f"</div><small>{pct:.1f}% consumed</small>"
    )


# ── Shared time boundaries ────────────────────────────────────────────
_now = datetime.utcnow()
_today_str = date.today().strftime("%Y-%m-%d")
_today_start = datetime.combine(date.today(), datetime.min.time())
_week_start = _today_start - timedelta(days=_today_start.weekday())  # Monday

# ── Live account values ───────────────────────────────────────────────
_eq_raw = journal.get_account_state("current_equity")
_current_equity = float(_eq_raw) if _eq_raw else None
_daily_start = journal.get_daily_start_equity(_today_str)
_account_start = journal.get_account_start_equity()
_heartbeat = journal.get_account_state("last_mt5_heartbeat")

# =====================================================================
# SIDEBAR — Generate Weekly Review
# =====================================================================
with st.sidebar:
    st.title("🎯 Forex Co-Pilot")
    st.caption(f"Auto-refresh every 15 s · tick {_refresh_count}")
    st.divider()

    if st.button("📊 Generate Weekly Review", use_container_width=True):
        try:
            from forex_copilot.config import credentials as _creds
            from forex_copilot.ai.weekly_review import generate_weekly_review
            with st.spinner("Asking Claude for your weekly review…"):
                _review = generate_weekly_review(journal, _creds.ANTHROPIC_API_KEY, min_trades=5)
            st.session_state["_review_md"] = _review
            st.success("Review generated!")
        except Exception as _err:
            st.error(f"Error: {_err}")

    if "_review_md" in st.session_state:
        st.divider()
        with st.expander("📋 Latest Review", expanded=True):
            st.markdown(st.session_state["_review_md"])

# =====================================================================
# TOP BAR
# =====================================================================
st.markdown("## 🎯 Forex Co-Pilot — Live Dashboard")
_c1, _c2, _c3, _c4, _c5 = st.columns([1, 1.5, 1.5, 2.5, 2.5])

with _c1:
    if _heartbeat:
        try:
            _age = (_now - datetime.fromisoformat(_heartbeat)).total_seconds()
            if _age < 180:
                st.success("🟢 Connected")
            elif _age < 600:
                st.warning("🟡 Stale")
            else:
                st.error("🔴 Offline")
        except Exception:
            st.error("🔴 Offline")
    else:
        st.error("🔴 No Data")

with _c2:
    st.metric("Equity", f"${_current_equity:,.2f}" if _current_equity else "—")

with _c3:
    if _current_equity and _daily_start and _daily_start > 0:
        _dpnl = _current_equity - _daily_start
        _dpct = _dpnl / _daily_start * 100
        st.metric("Today P&L", f"${_dpnl:+,.2f}", f"{_dpct:+.2f}%")
    else:
        st.metric("Today P&L", "—")

with _c4:
    if _current_equity and _daily_start and _daily_start > 0:
        _dloss = max(0.0, (_daily_start - _current_equity) / _daily_start)
    else:
        _dloss = 0.0
    st.markdown(
        _bar_html(_dloss / settings.MAX_DAILY_LOSS, f"Daily Risk Limit ({settings.MAX_DAILY_LOSS*100:.0f}%)"),
        unsafe_allow_html=True,
    )

with _c5:
    if _current_equity and _account_start and _account_start > 0:
        _tloss = max(0.0, (_account_start - _current_equity) / _account_start)
    else:
        _tloss = 0.0
    st.markdown(
        _bar_html(_tloss / settings.MAX_TOTAL_LOSS, f"Total Risk Limit ({settings.MAX_TOTAL_LOSS*100:.0f}%)"),
        unsafe_allow_html=True,
    )

st.divider()

# =====================================================================
# TABS
# =====================================================================
_tab_today, _tab_week, _tab_alltime, _tab_patterns, _tab_macro, _tab_charts = st.tabs(
    ["📅 Today", "📈 This Week", "🏆 All Time", "🔬 Pattern Lab", "🌐 Macro Snapshot", "📊 Charts"]
)



# ──────────────────────────────────────────────────────────────────────
# TODAY
# ──────────────────────────────────────────────────────────────────────
with _tab_today:
    _suggs = journal.get_suggestions_for_period(_today_start, _now)
    _trades_today = journal.get_trades_for_period(_today_start, _now, include_open=True)
    _taken_suggs = [s for s in _suggs if s.get("was_taken") is True]
    _skipped_suggs = [s for s in _suggs if s.get("was_taken") is False]
    _pending_suggs = [s for s in _suggs if s.get("was_taken") is None]

    _m1, _m2, _m3, _m4 = st.columns(4)
    _m1.metric("Suggestions", len(_suggs))
    _m2.metric("Taken", len(_taken_suggs))
    _m3.metric("Skipped", len(_skipped_suggs))
    _m4.metric("Pending", len(_pending_suggs))

    # ── Suggestions table ─────────────────────────────────────────────
    st.markdown("### Suggestions Today")
    if _suggs:
        _df_s = pd.DataFrame(_suggs)
        _df_s["ts"] = pd.to_datetime(_df_s["ts"]).dt.strftime("%H:%M")
        _status_map = {True: "✅ Taken", False: "⏭ Skipped", None: "⏳ Pending"}
        _df_s["Status"] = _df_s["was_taken"].map(_status_map)
        _show_cols = ["ts", "symbol", "side", "entry", "sl", "tp", "confidence", "Status", "skipped_reason"]
        _df_s_disp = _df_s[[c for c in _show_cols if c in _df_s.columns]].rename(columns={
            "ts": "Time", "symbol": "Pair", "side": "Dir",
            "entry": "Entry", "sl": "SL", "tp": "TP",
            "confidence": "Conf", "skipped_reason": "Skip Reason",
        })

        _s_event = st.dataframe(_df_s_disp, use_container_width=True,
                                on_select="rerun", selection_mode="single-row",
                                key="sugg_table")
        _s_sel = _s_event.selection.rows
        if _s_sel:
            _sd = _suggs[_s_sel[0]]
            with st.expander("📋 Suggestion Detail", expanded=True):
                _sd1, _sd2, _sd3 = st.columns(3)
                _sd1.markdown(f"**{_sd['symbol']} {_sd['side']}**")
                _sd1.markdown(f"Entry `{_sd['entry']:.4f}` · SL `{_sd['sl']:.4f}` · TP `{_sd['tp']:.4f}`")
                _sd1.markdown(f"Lots `{_sd['lot_size']:.2f}` · Risk `${_sd['risk_amount']:.2f}`")
                _sd2.markdown(f"Detector: `{_sd.get('detector_name') or '—'}`")
                _sd2.markdown(f"AI Confidence: `{_sd.get('confidence', 0):.0f}/100`")
                _sd3.markdown("**AI Reasoning:**")
                _sd3.markdown(_sd.get("reasoning_text") or "—")
    else:
        st.info("No suggestions yet today.")

    # ── Trades taken table ────────────────────────────────────────────
    st.markdown("### Trades Taken Today")
    if _trades_today:
        _df_t = pd.DataFrame(_trades_today)
        for _col in ["open_time", "close_time"]:
            if _col in _df_t.columns:
                _df_t[_col] = pd.to_datetime(_df_t[_col]).dt.strftime("%H:%M")
        _df_t["P&L"] = _df_t["pnl"].map(lambda v: f"{v:+.2f}" if v is not None else "Open")
        _df_t["R"] = _df_t["r_multiple"].map(lambda v: f"{v:+.2f}R" if v is not None else "—")
        _trade_show = ["symbol", "side", "entry", "close_price", "P&L", "R",
                       "close_reason", "open_time", "close_time"]
        _df_t_disp = _df_t[[c for c in _trade_show if c in _df_t.columns]].rename(columns={
            "symbol": "Pair", "side": "Dir", "entry": "Entry",
            "close_price": "Close", "close_reason": "Reason",
            "open_time": "Open", "close_time": "Close Time",
        })

        _t_event = st.dataframe(_df_t_disp, use_container_width=True,
                                on_select="rerun", selection_mode="single-row",
                                key="trade_table")
        _t_sel = _t_event.selection.rows
        if _t_sel:
            _td = _trades_today[_t_sel[0]]
            with st.expander("📋 Trade Detail", expanded=True):
                _td1, _td2, _td3 = st.columns(3)
                _td1.markdown(f"**{_td['symbol']} {_td['side']}**")
                _td1.markdown(f"Entry `{_td['entry']:.4f}` · Close `{_td.get('close_price') or 'Open'}`")
                _td1.markdown(f"P&L: **{_pnl(_td.get('pnl'))}** | R: `{_td.get('r_multiple') or '—'}`")
                _td2.markdown(f"MT5 Ticket: `{_td.get('ticket')}`")
                _td2.markdown(f"Close reason: `{_td.get('close_reason') or 'Open'}`")
                if _td.get("suggestion_id"):
                    _td3.markdown("**Original suggestion:**")
                    _td3.markdown(f"Detector: `{_td.get('detector_name') or '—'}`")
                    _td3.markdown(f"Confidence: `{_td.get('confidence') or '—'}`")
                    _td3.markdown(_td.get("reasoning_text") or "—")
    else:
        st.info("No trades recorded today.")

    # ── Skipped suggestions ───────────────────────────────────────────
    st.markdown("### Skipped Suggestions")
    if _skipped_suggs:
        _df_sk = pd.DataFrame(_skipped_suggs)[["ts", "symbol", "side", "entry", "confidence", "skipped_reason"]].copy()
        _df_sk["ts"] = pd.to_datetime(_df_sk["ts"]).dt.strftime("%H:%M")
        _df_sk.rename(columns={"ts": "Time", "symbol": "Pair", "side": "Dir",
                                "entry": "Entry", "confidence": "Conf",
                                "skipped_reason": "Reason"}, inplace=True)
        st.dataframe(_df_sk, use_container_width=True)
    else:
        st.info("No skipped suggestions today.")


# ──────────────────────────────────────────────────────────────────────
# THIS WEEK
# ──────────────────────────────────────────────────────────────────────
with _tab_week:
    _week_trades = journal.get_trades_for_period(_week_start, _now, include_open=False)
    _eq_snaps = journal.get_equity_snapshots(_week_start)

    # Equity curve
    st.markdown("### Equity Curve")
    if _eq_snaps:
        _df_eq = pd.DataFrame(_eq_snaps)
        _df_eq["ts"] = pd.to_datetime(_df_eq["ts"])
        _fig_eq = go.Figure()
        _fig_eq.add_trace(go.Scatter(
            x=_df_eq["ts"], y=_df_eq["equity"],
            mode="lines", name="Equity",
            line=dict(color="#0066cc", width=2),
            fill="tozeroy", fillcolor="rgba(0,102,204,0.08)",
        ))
        _fig_eq.update_layout(
            xaxis_title="Time (UTC)", yaxis_title="Equity ($)",
            height=280, margin=dict(l=0, r=0, t=10, b=0),
            hovermode="x unified",
        )
        st.plotly_chart(_fig_eq, use_container_width=True)
    else:
        st.info("No equity snapshots yet — start the scanner to collect data.")

    if _week_trades:
        _df_w = pd.DataFrame(_week_trades)
        _wc1, _wc2 = st.columns(2)

        with _wc1:
            st.markdown("### Win / Loss per Day")
            _df_w["day"] = pd.to_datetime(_df_w["close_time"]).dt.date
            _day_grp = _df_w.groupby("day").apply(
                lambda g: pd.Series({
                    "Wins": int((g["pnl"] > 0).sum()),
                    "Losses": int((g["pnl"] < 0).sum()),
                })
            ).reset_index()
            _fig_wl = go.Figure()
            _fig_wl.add_bar(x=_day_grp["day"].astype(str), y=_day_grp["Wins"],
                            name="Wins", marker_color="#28a745")
            _fig_wl.add_bar(x=_day_grp["day"].astype(str), y=_day_grp["Losses"],
                            name="Losses", marker_color="#dc3545")
            _fig_wl.update_layout(barmode="group", height=280,
                                  margin=dict(l=0, r=0, t=10, b=0))
            st.plotly_chart(_fig_wl, use_container_width=True)

        with _wc2:
            st.markdown("### Per-Pair P&L")
            _pair_pnl = _df_w.groupby("symbol")["pnl"].sum().reset_index()
            _pair_pnl.columns = ["Pair", "PnL"]
            _fig_pp = go.Figure(go.Bar(
                x=_pair_pnl["Pair"], y=_pair_pnl["PnL"],
                marker_color=["#28a745" if v >= 0 else "#dc3545" for v in _pair_pnl["PnL"]],
                text=[f"${v:+.2f}" for v in _pair_pnl["PnL"]],
                textposition="outside",
            ))
            _fig_pp.update_layout(height=280, yaxis_title="P&L ($)",
                                  margin=dict(l=0, r=0, t=10, b=0))
            st.plotly_chart(_fig_pp, use_container_width=True)
    else:
        st.info("No closed trades this week yet.")


# ──────────────────────────────────────────────────────────────────────
# ALL TIME
# ──────────────────────────────────────────────────────────────────────
with _tab_alltime:
    _at = journal.get_alltime_stats()

    _a1, _a2, _a3, _a4, _a5 = st.columns(5)
    _a1.metric("Total P&L",
               _pnl(_at.get("total_pnl")),
               f"{_at.get('total_pnl_pct', 0):+.2f}% vs start")
    _a2.metric("Total Trades", _at.get("total_trades", 0))
    _a3.metric("Win Rate",
               f"{_at.get('win_rate_pct', 0):.1f}%",
               f"W {_at.get('wins', 0)} / L {_at.get('losses', 0)}")
    _a4.metric("Profit Factor",
               f"{_at.get('profit_factor', 0):.2f}" if _at.get("profit_factor") else "—")
    _a5.metric("Max Drawdown", f"{_at.get('max_drawdown_pct', 0):.1f}%")

    st.divider()
    _b1, _b2 = st.columns(2)
    with _b1:
        st.markdown("### Best Trade")
        _best = _at.get("best_trade")
        if _best:
            st.success(
                f"**{_best['symbol']}** — {_pnl(_best['pnl'])} "
                f"({_best.get('close_reason', '—')})"
            )
            st.caption(str(_best.get("open_time", "")))
        else:
            st.info("No completed trades yet.")

    with _b2:
        st.markdown("### Worst Trade")
        _worst = _at.get("worst_trade")
        if _worst:
            st.error(
                f"**{_worst['symbol']}** — {_pnl(_worst['pnl'])} "
                f"({_worst.get('close_reason', '—')})"
            )
            st.caption(str(_worst.get("open_time", "")))
        else:
            st.info("No completed trades yet.")


# ──────────────────────────────────────────────────────────────────────
# PATTERN LAB
# ──────────────────────────────────────────────────────────────────────
with _tab_patterns:
    _pdata = journal.get_pattern_lab_data(_now - timedelta(days=90))

    if _pdata.get("total_trades", 0) == 0:
        st.info("Not enough data yet. Pattern Lab activates once you have closed trades.")
    else:
        # ── Hour-of-day heatmap ────────────────────────────────────────
        st.markdown("### Win Rate by Hour of Day (UTC)")
        _by_h = _pdata.get("by_hour", {})
        _hours = list(range(24))
        _wr_h = []
        _tot_h = []
        for _h in _hours:
            _hd = _by_h.get(_h, {"wins": 0, "total": 0})
            _tot = _hd.get("total", 0)
            _tot_h.append(_tot)
            _wr_h.append(_hd["wins"] / _tot * 100 if _tot > 0 else None)

        _fig_hm = go.Figure(go.Heatmap(
            z=[_wr_h],
            x=[f"{_h:02d}:00" for _h in _hours],
            y=["Win %"],
            colorscale=[[0, "#dc3545"], [0.5, "#fd7e14"], [1, "#28a745"]],
            zmin=0, zmax=100,
            text=[[f"{v:.0f}%" if v is not None else "—" for v in _wr_h]],
            texttemplate="%{text}",
        ))
        _fig_hm.update_layout(height=140, margin=dict(l=0, r=0, t=10, b=0))
        st.plotly_chart(_fig_hm, use_container_width=True)
        _h_caption = "  ".join(
            f"{_h:02d}:00 ({_tot_h[_h]})" for _h in _hours if _tot_h[_h] > 0
        )
        st.caption(f"Hours with trades: {_h_caption or 'none'}")

        # ── Three-column breakdown ─────────────────────────────────────
        _p1, _p2, _p3 = st.columns(3)

        def _wr_bar(data: dict, title: str, container):
            container.markdown(f"### {title}")
            if not data:
                container.info("No data.")
                return
            _keys = list(data.keys())
            _wrs = [data[k]["wins"] / data[k]["total"] * 100 if data[k]["total"] > 0 else 0 for k in _keys]
            _tots = [data[k]["total"] for k in _keys]
            _fig = go.Figure(go.Bar(
                x=[str(k) for k in _keys], y=_wrs,
                marker_color=["#28a745" if v >= 50 else "#dc3545" for v in _wrs],
                text=[f"{v:.0f}%\n({t})" for v, t in zip(_wrs, _tots)],
                textposition="outside",
            ))
            _fig.update_layout(height=280, yaxis=dict(range=[0, 115]),
                               margin=dict(l=0, r=0, t=10, b=0))
            container.plotly_chart(_fig, use_container_width=True)

        _wr_bar(_pdata.get("by_pair", {}), "Win Rate by Pair", _p1)
        _wr_bar(_pdata.get("by_detector", {}), "Win Rate by Detector", _p2)

        # Confidence bucket chart with meta-check annotation
        _p3.markdown("### Win Rate by AI Confidence")
        _bc = _pdata.get("by_confidence", {})
        _buckets = ["40-59", "60-79", "80+"]
        _wr_bc = [_bc.get(b, {}).get("wins", 0) / _bc.get(b, {}).get("total", 1) * 100
                  if _bc.get(b, {}).get("total", 0) > 0 else 0 for b in _buckets]
        _tot_bc = [_bc.get(b, {}).get("total", 0) for b in _buckets]
        _fig_bc = go.Figure(go.Bar(
            x=_buckets, y=_wr_bc,
            marker_color=["#dc3545", "#fd7e14", "#28a745"],
            text=[f"{v:.0f}%\n({t})" for v, t in zip(_wr_bc, _tot_bc)],
            textposition="outside",
        ))
        _fig_bc.update_layout(height=280, yaxis=dict(range=[0, 115]),
                              margin=dict(l=0, r=0, t=10, b=0))
        _p3.plotly_chart(_fig_bc, use_container_width=True)
        if all(_bc.get(b, {}).get("total", 0) > 0 for b in _buckets):
            if _wr_bc[2] > _wr_bc[0]:
                _p3.success("✅ Confidence correlates with outcome")
            else:
                _p3.warning("⚠️ Confidence does NOT correlate — review Claude calibration")

        # ── Average R-multiple per setup type ─────────────────────────
        st.markdown("### Average R-Multiple per Setup Type")
        _rdata = _pdata.get("r_multiples_by_detector", {})
        if _rdata:
            _rd_keys = list(_rdata.keys())
            _rd_vals = [_rdata[k] for k in _rd_keys]
            _fig_r = go.Figure(go.Bar(
                x=_rd_keys, y=_rd_vals,
                marker_color=["#28a745" if v >= 0 else "#dc3545" for v in _rd_vals],
                text=[f"{v:+.2f}R" for v in _rd_vals],
                textposition="outside",
            ))
            _fig_r.add_hline(y=0, line_dash="dash", line_color="gray")
            _fig_r.update_layout(height=240, yaxis_title="Avg R-Multiple",
                                 margin=dict(l=0, r=0, t=10, b=0))
            st.plotly_chart(_fig_r, use_container_width=True)
        else:
            st.info("R-multiple data requires trades linked to suggestions with risk_amount.")


# ──────────────────────────────────────────────────────────────────────
# MACRO SNAPSHOT
# ──────────────────────────────────────────────────────────────────────
with _tab_macro:
    st.markdown("### 🌐 Macro Snapshot (Bloomberg-Lite)")

    # Shared MacroContext instance cached by Streamlit helper
    @st.cache_data(ttl=300)  # Cache for 5 minutes
    def _fetch_macro_context(symbol: str):
        try:
            from forex_copilot.macro.macro_context import MacroContext
            mc = MacroContext()
            return mc.get_context_for_pair(symbol)
        except Exception as e:
            return {"error": str(e), "stale_fields": ["all"]}

    _macro_eurusd = _fetch_macro_context("EURUSD")
    _macro_xauusd = _fetch_macro_context("XAUUSD")

    # Stale warnings
    _all_stale = []
    if "stale_fields" in _macro_eurusd:
        _all_stale.extend([f"EURUSD:{f}" for f in _macro_eurusd["stale_fields"]])
    if "stale_fields" in _macro_xauusd:
        _all_stale.extend([f"XAUUSD:{f}" for f in _macro_xauusd["stale_fields"]])
    
    if _all_stale:
        st.warning(f"⚠️ Serving cached/stale data for: {', '.join(set(_all_stale))}")

    # Row 1: Key Metrics Side-by-Side (EURUSD and XAUUSD overall)
    _col_e, _col_x = st.columns(2)

    with _col_e:
        st.subheader("🇪🇺🇺🇸 EUR/USD Drivers")
        if "error" in _macro_eurusd:
            st.error(f"Error fetching EURUSD context: {_macro_eurusd['error']}")
        else:
            _rate_diff = _macro_eurusd.get("rate_differential")
            _rate_dir = _macro_eurusd.get("rate_diff_direction", "stable")
            _us_inf = _macro_eurusd.get("us_inflation_yoy")
            _us_inf_trend = _macro_eurusd.get("us_inflation_trend", "stable")
            _eu_inf = _macro_eurusd.get("eu_inflation_yoy")
            _eu_inf_trend = _macro_eurusd.get("eu_inflation_trend", "stable")
            _bias = _macro_eurusd.get("macro_bias", "neutral").upper()
            _reason = _macro_eurusd.get("macro_bias_reasoning", "")

            # Metric cards
            _mc1, _mc2, _mc3 = st.columns(3)
            _mc1.metric("Rate Differential", f"{_rate_diff}%" if _rate_diff is not None else "—", f"Direction: {_rate_dir}")
            _mc2.metric("US Inflation (YoY)", f"{_us_inf}%" if _us_inf is not None else "—", f"Trend: {_us_inf_trend}")
            _mc3.metric("EU Inflation (YoY)", f"{_eu_inf}%" if _eu_inf is not None else "—", f"Trend: {_eu_inf_trend}")

            # Bias Alert Box
            _color_map = {"BULLISH": "success", "BEARISH": "error", "NEUTRAL": "info"}
            _alert_type = _color_map.get(_bias, "info")
            if _bias == "BULLISH":
                st.success(f"🟢 **Macro Bias: {_bias}** — {_reason}")
            elif _bias == "BEARISH":
                st.error(f"🔴 **Macro Bias: {_bias}** — {_reason}")
            else:
                st.info(f"🔵 **Macro Bias: {_bias}** — {_reason}")

    with _col_x:
        st.subheader("🪙🇺🇸 Gold (XAU/USD) Drivers")
        if "error" in _macro_xauusd:
            st.error(f"Error fetching XAUUSD context: {_macro_xauusd['error']}")
        else:
            _gd = _macro_xauusd.get("gold_drivers", {})
            _dxy_trend = _gd.get("dxy_trend_30d", "unknown")
            _ry = _gd.get("real_yield_10y")
            _ry_trend = _gd.get("real_yield_trend_30d", "unknown")
            _g_bias = _macro_xauusd.get("macro_bias", "neutral").upper()
            _g_reason = _macro_xauusd.get("macro_bias_reasoning", "")

            # Metric cards
            _g_mc1, _g_mc2 = st.columns(2)
            _g_mc1.metric("DXY Trend (30d)", _dxy_trend.title())
            _g_mc2.metric("10Y Real Yield", f"{_ry}%" if _ry is not None else "—", f"Trend: {_ry_trend}")

            if _g_bias == "BULLISH":
                st.success(f"🟢 **Macro Bias: {_g_bias}** — {_g_reason}")
            elif _g_bias == "BEARISH":
                st.error(f"🔴 **Macro Bias: {_g_bias}** — {_g_reason}")
            else:
                st.info(f"🔵 **Macro Bias: {_g_bias}** — {_g_reason}")

    st.divider()

    # Row 2: Charts (DXY trend, Real Yields trend)
    _chart_col1, _chart_col2 = st.columns(2)

    with _chart_col1:
        st.markdown("### DXY Trend (FRED Trade Weighted Dollar Index)")
        try:
            from forex_copilot.macro.fred_client import FREDClient
            _fc = FREDClient()
            _snap = _fc.get_us_macro_snapshot()
            _dxy_hist = _snap.get("dxy_history", [])
            if _dxy_hist:
                _df_dxy = pd.DataFrame(_dxy_hist)
                _fig_dxy = go.Figure()
                _fig_dxy.add_trace(go.Scatter(
                    x=_df_dxy["date"], y=_df_dxy["value"],
                    mode="lines", name="DXY",
                    line=dict(color="#17a2b8", width=2)
                ))
                _fig_dxy.update_layout(height=260, margin=dict(l=0, r=0, t=10, b=0))
                st.plotly_chart(_fig_dxy, use_container_width=True)
            else:
                st.info("No DXY historical data available.")
        except Exception as ex:
            st.error(f"Failed to load DXY chart: {ex}")

    with _chart_col2:
        st.markdown("### US 10-Year Real Yield (FRED Inflation-Indexed Bond)")
        try:
            from forex_copilot.macro.fred_client import FREDClient
            _fc = FREDClient()
            _snap = _fc.get_us_macro_snapshot()
            _ry_hist = _snap.get("real_yield_history", [])
            if _ry_hist:
                _df_ry = pd.DataFrame(_ry_hist)
                _fig_ry = go.Figure()
                _fig_ry.add_trace(go.Scatter(
                    x=_df_ry["date"], y=_df_ry["value"],
                    mode="lines", name="Real Yield",
                    line=dict(color="#fd7e14", width=2)
                ))
                _fig_ry.update_layout(height=260, margin=dict(l=0, r=0, t=10, b=0))
                st.plotly_chart(_fig_ry, use_container_width=True)
            else:
                st.info("No Real Yield historical data available.")
        except Exception as ex:
            st.error(f"Failed to load Real Yield chart: {ex}")

    st.divider()

    # Row 3: COT Positioning
    st.markdown("### CFTC COT Weekly positioning (Non-Commercials)")
    _cot_col1, _cot_col2 = st.columns(2)

    def _display_cot_details(symbol_name: str, cot_data: dict, container):
        if not cot_data or "net_position" not in cot_data:
            container.info(f"No COT data available for {symbol_name}")
            return
        
        _net = cot_data.get("net_position")
        _chg = cot_data.get("net_change_week", 0)
        _long_pct = cot_data.get("long_pct", 50.0)
        _extremity = cot_data.get("extremity_signal", "neutral")
        _date = cot_data.get("as_of_date", "")

        # Info cards
        _cc1, _cc2, _cc3 = container.columns(3)
        _cc1.metric("Net Contracts", f"{_net:,}", f"Change/W: {_chg:+,}")
        _cc2.metric("Long Percentage", f"{_long_pct}%", f"Short: {100 - _long_pct}%")
        _cc3.metric("Extremity Status", _extremity.replace("_", " ").title())

        # Bar chart
        _hist = cot_data.get("historical_net", [])
        if _hist:
            _df_hist = pd.DataFrame(_hist)
            _fig_cot = go.Figure()
            # Net position line
            _fig_cot.add_trace(go.Scatter(
                x=_df_hist["date"], y=_df_hist["net"],
                mode="lines", name="Net Positions",
                line=dict(color="#28a745" if _net >= 0 else "#dc3545", width=2),
                fill="tozeroy",
                fillcolor="rgba(40,167,69,0.08)" if _net >= 0 else "rgba(220,53,69,0.08)"
            ))
            _fig_cot.update_layout(height=200, margin=dict(l=0, r=0, t=10, b=0))
            container.plotly_chart(_fig_cot, use_container_width=True)

    with _cot_col1:
        st.subheader("🇪🇺 EUR Position Profile")
        try:
            from forex_copilot.macro.cot_client import COTClient
            _cc = COTClient()
            _data = _cc.get_positioning("EURUSD")
            _display_cot_details("EURUSD", _data, st)
        except Exception as ex:
            st.error(f"Failed to load EUR COT: {ex}")

    with _cot_col2:
        st.subheader("🪙 Gold (XAU) Position Profile")
        try:
            from forex_copilot.macro.cot_client import COTClient
            _cc = COTClient()
            _data = _cc.get_positioning("XAUUSD")
            _display_cot_details("XAUUSD", _data, st)
        except Exception as ex:
            st.error(f"Failed to load Gold COT: {ex}")

    st.divider()

    # Row 4: Upcoming News Calendar
    st.markdown("### Upcoming High-Impact Economic Calendar (24 Hours)")
    try:
        from forex_copilot.macro.calendar_client import CalendarClient
        _cal = CalendarClient()
        _events = _cal.get_upcoming_high_impact(["EUR", "USD"], hours_ahead=24)
        if _events:
            _df_cal = pd.DataFrame(_events)
            # Reformat time for nicer display
            _df_cal["Time (UTC)"] = pd.to_datetime(_df_cal["time"]).dt.strftime("%Y-%m-%d %H:%M")
            _df_cal_disp = _df_cal[["Time (UTC)", "currency", "name", "impact"]].rename(columns={
                "currency": "Currency", "name": "Event", "impact": "Impact"
            })
            st.dataframe(_df_cal_disp, use_container_width=True)
        else:
            st.info("No high-impact events scheduled for EUR or USD in the next 24 hours.")
    except Exception as ex:
        st.error(f"Failed to load Calendar: {ex}")


# ──────────────────────────────────────────────────────────────────────
# CHARTS TAB
# ──────────────────────────────────────────────────────────────────────
with _tab_charts:
    st.markdown("### 📊 Interactive Chart Panel")

    # 1. Selectors in Columns
    _col_sel1, _col_sel2 = st.columns(2)
    with _col_sel1:
        chart_symbol = st.selectbox("Select Asset", options=["EURUSD", "XAUUSD"], index=0, key="chart_sym")
    with _col_sel2:
        chart_timeframe = st.selectbox("Select Timeframe", options=["M15", "H1", "H4"], index=1, key="chart_tf")

    # 2. Indicator Toggles
    st.markdown("#### Chart Layers")
    _tcol1, _tcol2, _tcol3, _tcol4, _tcol5 = st.columns(5)
    with _tcol1:
        t_ema9 = st.checkbox("EMA 9", value=True, key="t_ema9")
        t_ema21 = st.checkbox("EMA 21", value=True, key="t_ema21")
    with _tcol2:
        t_ema50 = st.checkbox("EMA 50", value=True, key="t_ema50")
        t_bb = st.checkbox("Bollinger Bands (20,2)", value=False, key="t_bb")
    with _tcol3:
        t_rsi = st.checkbox("RSI (14)", value=True, key="t_rsi")
        t_sr = st.checkbox("S/R Zones", value=True, key="t_sr")
    with _tcol4:
        t_markers = st.checkbox("Trade Markers", value=True, key="t_markers")
        t_news = st.checkbox("News Lines", value=True, key="t_news")

    toggles_dict = {
        "EMA 9": t_ema9,
        "EMA 21": t_ema21,
        "EMA 50": t_ema50,
        "BB": t_bb,
        "RSI": t_rsi,
        "SR Zones": t_sr,
        "Trade Markers": t_markers,
        "News Lines": t_news
    }

    # 3. Mount MT5 connection to fetch candle data
    from forex_copilot.core.mt5_data import MT5Data
    from forex_copilot.config import credentials as _creds
    
    _mt5 = MT5Data(
        login=_creds.MT5_LOGIN,
        password=_creds.MT5_PASSWORD,
        server=_creds.MT5_SERVER
    )

    if _mt5.connect():
        # Get support/resistance detector state
        # In a real scanner this is populated. We can reconstruct a basic state for rendering.
        # Support/Resistance zones detection state simulation:
        simulated_detector_state = {"sr_zones": []}
        
        # Pull mock or active S/R lines from candles or detector logic
        df_for_sr = _mt5.get_candles(chart_symbol, chart_timeframe, 100)
        if df_for_sr is not None and not df_for_sr.empty:
            # Reconstruct basic simulated S/R zones from recent high/lows for visual confirmation
            highs = df_for_sr['high'].values
            lows = df_for_sr['low'].values
            simulated_detector_state["sr_zones"] = [
                {"price": float(np.max(highs[-20:])), "type": "resistance"},
                {"price": float(np.min(lows[-20:])), "type": "support"}
            ]

        # 4. Render Chart
        from forex_copilot.dashboard.chart_panel import render_chart_panel
        render_chart_panel(
            symbol=chart_symbol,
            timeframe=chart_timeframe,
            mt5_data=_mt5,
            journal=journal,
            detectors_state=simulated_detector_state,
            toggles=toggles_dict
        )
        
        _mt5.disconnect()
    else:
        st.error("Failed to connect to MT5 for charting data.")

    # 5. Below the chart: Recent Suggestions Table with Manual Action Buttons
    st.markdown("### Recent Suggestions (Manual Actions)")
    # Get last 10 suggestions for this symbol
    all_recent = journal.get_suggestions_for_period(datetime.utcnow() - timedelta(days=7), datetime.utcnow())
    symbol_recent = [s for s in all_recent if s.get("symbol", "").upper() == chart_symbol.upper()]
    # Take top 10 desc by time
    symbol_recent.sort(key=lambda x: x.get("ts"), reverse=True)
    symbol_recent = symbol_recent[:10]

    if symbol_recent:
        for s in symbol_recent:
            _s_id = s.get("id")
            _side = s.get("side")
            _entry = s.get("entry")
            _status = "Pending" if s.get("was_taken") is None else ("Taken" if s.get("was_taken") else "Skipped")
            _reason = s.get("skipped_reason") or "—"
            
            _col_s1, _col_s2, _col_s3, _col_s4 = st.columns([2, 1, 2, 2])
            with _col_s1:
                st.write(f"**Suggestion #{_s_id}**: {_side} @ {_entry} (Status: **{_status}**)")
            with _col_s2:
                if s.get("was_taken") is None:
                    if st.button("Mark Taken", key=f"btn_taken_{_s_id}"):
                        journal.mark_suggestion_taken(suggestion_id=_s_id, actual_entry=_entry, ticket=-(_s_id))
                        st.success(f"Suggestion #{_s_id} marked as Taken!")
                        st.rerun()
            with _col_s3:
                if s.get("was_taken") is None:
                    skip_reason_input = st.text_input("Reason", value="too late", key=f"skip_input_{_s_id}", label_visibility="collapsed")
            with _col_s4:
                if s.get("was_taken") is None:
                    if st.button("Mark Skipped", key=f"btn_skip_{_s_id}"):
                        journal.mark_suggestion_skipped(suggestion_id=_s_id, reason=skip_reason_input)
                        st.success(f"Suggestion #{_s_id} marked as Skipped!")
                        st.rerun()
            st.divider()
    else:
        st.info("No suggestions found for this symbol within the last 7 days.")


