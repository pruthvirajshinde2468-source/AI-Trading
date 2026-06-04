import json
import time
import pandas as pd
import numpy as np
import streamlit as st
import streamlit.components.v1 as components
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from forex_copilot.macro.macro_context import MacroContext

def render_chart_panel(symbol: str, timeframe: str, mt5_data: Any, journal: Any, detectors_state: Dict[str, Any], toggles: Dict[str, bool]) -> None:
    """
    Renders an interactive chart panel using TradingView's Lightweight Charts inside Streamlit.
    """
    symbol = symbol.upper()
    
    # ── LAYER 5: Macro Context Strip ──────────────────────────────────────
    try:
        mc = MacroContext()
        macro_ctx = mc.get_context_for_pair(symbol)
    except Exception as e:
        macro_ctx = {"error": str(e)}

    if "error" not in macro_ctx:
        rate_diff = macro_ctx.get("rate_differential", "—")
        rate_dir = macro_ctx.get("rate_diff_direction", "stable")
        
        positioning = macro_ctx.get("positioning", {})
        net_pos = positioning.get("net_position", "—")
        extremity = positioning.get("extremity_signal", "neutral")
        
        bias = macro_ctx.get("macro_bias", "neutral").upper()
        bias_reason = macro_ctx.get("macro_bias_reasoning", "")
        
        upcoming = macro_ctx.get("upcoming_events", [])
        next_event_str = "None"
        if upcoming:
            e = upcoming[0]
            next_event_str = f"{e.get('name')} ({e.get('currency')})"

        # Color the macro_bias field red/green/grey based on bias direction
        bias_color = "#28a745" if bias == "BULLISH" else ("#dc3545" if bias == "BEARISH" else "#6c757d")
        
        st.markdown(
            f"""
            <div style="background-color: #f8f9fa; padding: 10px; border-radius: 5px; border-left: 5px solid {bias_color}; margin-bottom: 15px;">
                <span style="font-weight: bold; font-size: 16px;">{symbol}</span> | 
                Rate diff: <b>{rate_diff}% ({rate_dir})</b> | 
                Bias: <span style="color: {bias_color}; font-weight: bold;">{bias}</span> | 
                Positioning: <b>{net_pos} ({extremity})</b> | 
                Next Event: <b>{next_event_str}</b>
                <br><small style="color: #6c757d;">{bias_reason}</small>
            </div>
            """,
            unsafe_allow_html=True
        )
    else:
        st.warning("Could not fetch macro context.")

    # ── Fetch and Cache Candles (30 seconds cache) ───────────────────────
    # Using Streamlit session state for simple caching
    cache_key = f"candles_{symbol}_{timeframe}"
    now_ts = time.time()
    
    if cache_key not in st.session_state or (now_ts - st.session_state.get(f"{cache_key}_ts", 0) > 30):
        df_candles = mt5_data.get_candles(symbol, timeframe, 300)
        if df_candles is not None and not df_candles.empty:
            st.session_state[cache_key] = df_candles
            st.session_state[f"{cache_key}_ts"] = now_ts
        else:
            df_candles = st.session_state.get(cache_key, None)
    else:
        df_candles = st.session_state[cache_key]

    if df_candles is None or df_candles.empty:
        st.error("No candle data available.")
        return

    # Prepare candle data for JS (Time as UNIX timestamp in seconds)
    df_prepared = df_candles.copy()
    if not pd.api.types.is_datetime64_any_dtype(df_prepared['time']):
        df_prepared['time'] = pd.to_datetime(df_prepared['time'])
    
    # Compute UNIX timestamp in seconds
    df_prepared['time_sec'] = df_prepared['time'].view('int64') // 10**9
    
    candles_list = []
    volume_list = []
    
    for idx, row in df_prepared.iterrows():
        t_sec = int(row['time_sec'])
        candles_list.append({
            "time": t_sec,
            "open": float(row['open']),
            "high": float(row['high']),
            "low": float(row['low']),
            "close": float(row['close'])
        })
        volume_list.append({
            "time": t_sec,
            "value": float(row.get('tick_volume', row.get('volume', 0))),
            "color": "rgba(0, 150, 136, 0.4)" if row['close'] >= row['open'] else "rgba(255, 82, 82, 0.4)"
        })

    # ── Indicator Calculations ───────────────────────────────────────────
    close_prices = df_prepared['close'].values
    
    # EMA Calculations
    ema_9 = _calculate_ema(close_prices, 9) if toggles.get("EMA 9") else []
    ema_21 = _calculate_ema(close_prices, 21) if toggles.get("EMA 21") else []
    ema_50 = _calculate_ema(close_prices, 50) if toggles.get("EMA 50") else []
    
    # Bollinger Bands (20, 2)
    bb_upper, bb_lower = [], []
    if toggles.get("BB"):
        bb_upper, bb_lower = _calculate_bollinger_bands(close_prices, 20, 2)

    # RSI (14)
    rsi_list = []
    if toggles.get("RSI"):
        rsi_vals = _calculate_rsi(close_prices, 14)
        for i, val in enumerate(rsi_vals):
            if not np.isnan(val):
                rsi_list.append({
                    "time": int(df_prepared['time_sec'].iloc[i]),
                    "value": float(val)
                })

    # Support / Resistance Zones from state
    sr_zones = []
    if toggles.get("SR Zones") and detectors_state:
        # Fetch active support/resistance lines/zones from detectors state
        # The SR Detector typically stores fields like support_zones, resistance_zones or levels
        sr_zones = detectors_state.get("sr_zones", [])

    # Trade Markers from Journal
    # Fetch suggestions/trades for this symbol in visible time range
    trade_markers = []
    horizontal_lines = []
    if toggles.get("Trade Markers"):
        start_dt = df_prepared['time'].iloc[0]
        end_dt = df_prepared['time'].iloc[-1]
        
        # Suggestions
        suggestions = journal.get_suggestions_for_period(start_dt, end_dt)
        for s in suggestions:
            if s.get("symbol", "").upper() != symbol:
                continue
            
            s_ts = pd.to_datetime(s.get("ts"))
            s_sec = int(s_ts.timestamp())
            
            # Find closest candle time in our chart
            closest_sec = _find_closest_time(s_sec, df_prepared['time_sec'].values)
            if closest_sec is None:
                continue

            side = s.get("side", "").upper()
            was_taken = s.get("was_taken")
            
            # Colors
            if was_taken is None:
                color = "#0066cc" # pending / blue
                status_str = "Pending"
            elif was_taken is False:
                color = "#808080" # skipped / grey
                status_str = "Skipped"
            else:
                # Taken. Determine outcome if trade closed
                # (For simplicity: check if win/loss was set, or default to green if outcome unknown)
                trade_pnl = s.get("pnl")
                if trade_pnl is not None:
                    color = "#28a745" if trade_pnl > 0 else "#dc3545"
                    status_str = f"Taken (Closed P&L: ${trade_pnl:+.2f})"
                else:
                    color = "#28a745" # default green if taken
                    status_str = "Taken"

            trade_markers.append({
                "time": closest_sec,
                "position": "belowBar" if side == "BUY" else "aboveBar",
                "color": color,
                "shape": "arrowUp" if side == "BUY" else "arrowDown",
                "text": f"{side} @ {s.get('entry')}",
                "id": s.get("id"),
                "tooltip": f"Conf: {s.get('confidence', 0)} | {status_str}"
            })

        # Horizontal Lines for currently open trades
        # Get active trades
        active_trades = journal.get_trades_for_period(start_dt, end_dt, include_open=True)
        for t in active_trades:
            if t.get("symbol", "").upper() != symbol:
                continue
            # If trade is closed, don't show entry/SL/TP lines
            if t.get("close_time") is not None:
                continue
                
            entry_p = t.get("entry")
            sl_p = t.get("sl")
            tp_p = t.get("tp")
            
            if entry_p:
                horizontal_lines.append({"price": entry_p, "color": "#000000", "lineStyle": 0, "title": "Entry"})
            if sl_p:
                horizontal_lines.append({"price": sl_p, "color": "#dc3545", "lineStyle": 2, "title": "SL"})
            if tp_p:
                horizontal_lines.append({"price": tp_p, "color": "#28a745", "lineStyle": 2, "title": "TP"})

    # News events vertical lines
    news_lines = []
    if toggles.get("News Lines") and "upcoming_events" in macro_ctx:
        for ev in macro_ctx.get("upcoming_events", []):
            try:
                ev_dt = datetime.fromisoformat(ev.get("time"))
                ev_sec = int(ev_dt.timestamp())
                
                # Check if it lies in our visible time range
                if df_prepared['time_sec'].iloc[0] <= ev_sec <= df_prepared['time_sec'].iloc[-1]:
                    # Find closest candle time
                    closest_sec = _find_closest_time(ev_sec, df_prepared['time_sec'].values)
                    if closest_sec:
                        news_lines.append({
                            "time": closest_sec,
                            "color": "#ff9f43",
                            "label": f"{ev.get('name')} ({ev.get('currency')})"
                        })
            except Exception:
                continue

    # Prepare data dict for javascript component
    chart_data = {
        "candles": candles_list,
        "volume": volume_list,
        "ema_9": _format_line_data(df_prepared['time_sec'].values, ema_9),
        "ema_21": _format_line_data(df_prepared['time_sec'].values, ema_21),
        "ema_50": _format_line_data(df_prepared['time_sec'].values, ema_50),
        "bb_upper": _format_line_data(df_prepared['time_sec'].values, bb_upper),
        "bb_lower": _format_line_data(df_prepared['time_sec'].values, bb_lower),
        "rsi": rsi_list,
        "sr_zones": sr_zones,
        "markers": trade_markers,
        "lines": horizontal_lines,
        "news": news_lines
    }

    # Render HTML component using lightweight-charts JS CDN
    _render_lightweight_chart_html(chart_data)

def _find_closest_time(target_sec: int, times: np.ndarray) -> Optional[int]:
    if len(times) == 0:
        return None
    idx = (np.abs(times - target_sec)).argmin()
    # Check if within reasonable distance (e.g. 1 candle interval)
    diff = abs(times[idx] - target_sec)
    if diff < 86400:  # Allow mapping to nearest day/hour/minute
        return int(times[idx])
    return None

def _calculate_ema(prices: np.ndarray, period: int) -> List[float]:
    if len(prices) < period:
        return []
    prices_series = pd.Series(prices)
    ema = prices_series.ewm(span=period, adjust=False).mean()
    return ema.tolist()

def _calculate_bollinger_bands(prices: np.ndarray, period: int, std_dev: float) -> tuple:
    if len(prices) < period:
        return [], []
    prices_series = pd.Series(prices)
    sma = prices_series.rolling(window=period).mean()
    rstd = prices_series.rolling(window=period).std()
    upper = sma + std_dev * rstd
    lower = sma - std_dev * rstd
    return upper.bfill().tolist(), lower.bfill().tolist()


def _calculate_rsi(prices: np.ndarray, period: int) -> np.ndarray:
    if len(prices) < period:
        return np.array([np.nan] * len(prices))
    deltas = np.diff(prices)
    seed = deltas[:period+1]
    up = seed[seed >= 0].sum()/period
    down = -seed[seed < 0].sum()/period
    rs = up/down if down != 0 else 0
    rsi = np.zeros_like(prices)
    rsi[:period] = 100. - 100./(1. + rs)

    for i in range(period, len(prices)):
        delta = deltas[i-1]
        if delta > 0:
            upval = delta
            downval = 0.
        else:
            upval = 0.
            downval = -delta

        up = (up * (period - 1) + upval) / period
        down = (down * (period - 1) + downval) / period
        rs = up/down if down != 0 else 0
        rsi[i] = 100. - 100./(1. + rs)
    return rsi

def _format_line_data(times: np.ndarray, vals: list) -> List[dict]:
    res = []
    if not vals:
        return res
    for i, v in enumerate(vals):
        if not np.isnan(v):
            res.append({"time": int(times[i]), "value": float(v)})
    return res

def _render_lightweight_chart_html(data: dict) -> None:
    # Build complete HTML string embedding Lightweight Charts
    html_code = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8" />
        <script src="https://unpkg.com/lightweight-charts/dist/lightweight-charts.standalone.production.js"></script>
        <style>
            body {{
                margin: 0;
                padding: 0;
                background-color: #ffffff;
                font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            }}
            #chart-container {{
                width: 100%;
                height: 480px;
                position: relative;
            }}
            #rsi-container {{
                width: 100%;
                height: 120px;
                margin-top: 10px;
                position: relative;
                border-top: 1px solid #eeeeee;
            }}
        </style>
    </head>
    <body>
        <div id="chart-container"></div>
        <div id="rsi-container" style="display: {'block' if data['rsi'] else 'none'};"></div>

        <script>
            const chartElement = document.getElementById('chart-container');
            const chart = LightweightCharts.createChart(chartElement, {{
                width: chartElement.clientWidth,
                height: 480,
                layout: {{
                    backgroundColor: '#ffffff',
                    textColor: '#333333',
                }},
                grid: {{
                    vertLines: {{ color: '#f0f3fa' }},
                    horzLines: {{ color: '#f0f3fa' }},
                }},
                crosshair: {{
                    mode: LightweightCharts.CrosshairMode.Normal,
                }},
                rightPriceScale: {{
                    borderColor: '#dfe2e9',
                }},
                timeScale: {{
                    borderColor: '#dfe2e9',
                    timeVisible: true,
                    secondsVisible: false
                }},
            }});

            const candleSeries = chart.addCandlestickSeries({{
                upColor: '#26a69a',
                downColor: '#ef5350',
                borderVisible: false,
                wickUpColor: '#26a69a',
                wickDownColor: '#ef5350',
            }});

            const rawCandles = {json.dumps(data['candles'])};
            candleSeries.setData(rawCandles);

            // Volume Series overlay
            const volumeSeries = chart.addHistogramSeries({{
                priceFormat: {{
                    type: 'volume',
                }},
                priceScaleId: '',
                scaleMargins: {{
                    top: 0.8,
                    bottom: 0,
                }},
            }});
            volumeSeries.setData({json.dumps(data['volume'])});

            // Render EMAs
            const ema9Data = {json.dumps(data['ema_9'])};
            if (ema9Data.length > 0) {{
                const ema9Series = chart.addLineSeries({{ color: '#2196F3', lineWidth: 1.5, title: 'EMA 9' }});
                ema9Series.setData(ema9Data);
            }}

            const ema21Data = {json.dumps(data['ema_21'])};
            if (ema21Data.length > 0) {{
                const ema21Series = chart.addLineSeries({{ color: '#4CAF50', lineWidth: 1.5, title: 'EMA 21' }});
                ema21Series.setData(ema21Data);
            }}

            const ema50Data = {json.dumps(data['ema_50'])};
            if (ema50Data.length > 0) {{
                const ema50Series = chart.addLineSeries({{ color: '#FF9800', lineWidth: 1.5, title: 'EMA 50' }});
                ema50Series.setData(ema50Data);
            }}

            // Render Bollinger Bands
            const bbUpperData = {json.dumps(data['bb_upper'])};
            const bbLowerData = {json.dumps(data['bb_lower'])};
            if (bbUpperData.length > 0 && bbLowerData.length > 0) {{
                const bbUpperSeries = chart.addLineSeries({{ color: 'rgba(156, 39, 176, 0.4)', lineWidth: 1, lineStyle: 2, title: 'BB Upper' }});
                const bbLowerSeries = chart.addLineSeries({{ color: 'rgba(156, 39, 176, 0.4)', lineWidth: 1, lineStyle: 2, title: 'BB Lower' }});
                bbUpperSeries.setData(bbUpperData);
                bbLowerSeries.setData(bbLowerData);
            }}

            // Render Support/Resistance Zones as horizontal lines
            const srZones = {json.dumps(data['sr_zones'])};
            srZones.forEach(zone => {{
                // Support/Resistance line configuration
                candleSeries.createPriceLine({{
                    price: zone.price,
                    color: zone.type === 'support' ? '#4CAF50' : '#FF5252',
                    lineWidth: 1.5,
                    lineStyle: 1, // dotted
                    axisLabelVisible: true,
                    title: zone.type.toUpperCase()
                }});
            }});

            // Render horizontal Entry/SL/TP lines for open trades
            const tradeLines = {json.dumps(data['lines'])};
            tradeLines.forEach(line => {{
                candleSeries.createPriceLine({{
                    price: line.price,
                    color: line.color,
                    lineWidth: 1.5,
                    lineStyle: line.lineStyle,
                    axisLabelVisible: true,
                    title: line.title
                }});
            }});

            // Render Trade Markers (BUY/SELL arrows)
            const markers = {json.dumps(data['markers'])};
            if (markers.length > 0) {{
                candleSeries.setMarkers(markers);
            }}

            // Render News events vertical lines (using custom line or crosshair hacks)
            const newsEvents = {json.dumps(data['news'])};
            newsEvents.forEach(evt => {{
                // For Lightweight Charts, vertical lines are created by marking time points or utilizing markers
                // We add them as custom markers with text info
                markers.push({{
                    time: evt.time,
                    position: 'inSeries',
                    color: evt.color,
                    shape: 'square',
                    text: '⚠️ ' + evt.label
                }});
            }});
            if (newsEvents.length > 0) {{
                candleSeries.setMarkers(markers.sort((a,b) => a.time - b.time));
            }}

            // Render RSI panel
            const rsiData = {json.dumps(data['rsi'])};
            if (rsiData.length > 0) {{
                const rsiElement = document.getElementById('rsi-container');
                const rsiChart = LightweightCharts.createChart(rsiElement, {{
                    width: rsiElement.clientWidth,
                    height: 120,
                    layout: {{
                        backgroundColor: '#ffffff',
                        textColor: '#333333',
                    }},
                    grid: {{
                        vertLines: {{ color: '#f0f3fa' }},
                        horzLines: {{ color: '#f0f3fa' }},
                    }},
                    rightPriceScale: {{
                        borderColor: '#dfe2e9',
                        visible: true,
                    }},
                    timeScale: {{
                        visible: false, // Hide time scale to align perfectly with price chart
                    }},
                }});

                const rsiSeries = rsiChart.addLineSeries({{
                    color: '#9C27B0',
                    lineWidth: 1.5,
                    title: 'RSI(14)'
                }});
                rsiSeries.setData(rsiData);

                // Add 30/70 horizontal bands
                rsiSeries.createPriceLine({{
                    price: 70,
                    color: '#FF5252',
                    lineWidth: 1,
                    lineStyle: 2,
                    title: '70'
                }});
                rsiSeries.createPriceLine({{
                    price: 30,
                    color: '#4CAF50',
                    lineWidth: 1,
                    lineStyle: 2,
                    title: '30'
                }});

                // Synchronize charts time range and scrolling
                chart.timeScale().subscribeVisibleTimeRangeChange(range => {{
                    rsiChart.timeScale().setVisibleRange(range);
                }});
                rsiChart.timeScale().subscribeVisibleTimeRangeChange(range => {{
                    chart.timeScale().setVisibleRange(range);
                }});
            }}

            window.addEventListener('resize', () => {{
                chart.resize(chartElement.clientWidth, 480);
                if (rsiData.length > 0) {{
                    const rsiElement = document.getElementById('rsi-container');
                    rsiChart.resize(rsiElement.clientWidth, 120);
                }}
            }});
        </script>
    </body>
    </html>
    """
    components.html(html_code, height=640)
