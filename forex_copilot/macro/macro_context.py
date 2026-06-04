import time
from typing import Dict, Any, List, Optional
from loguru import logger
from forex_copilot.macro.fred_client import FREDClient
from forex_copilot.macro.ecb_client import ECBClient
from forex_copilot.macro.cot_client import COTClient
from forex_copilot.macro.calendar_client import CalendarClient
from forex_copilot.macro.gold_drivers import GoldDrivers

class MacroContext:
    """
    Main aggregator that assembles macroeconomic snapshot, weekly CFTC COT positioning,
    and upcoming high-impact calendar events.
    """
    def __init__(self):
        self.fred = FREDClient()
        self.ecb = ECBClient()
        self.cot = COTClient()
        self.calendar = CalendarClient()
        self.gold_drivers = GoldDrivers(fred_client=self.fred)

    def get_context_for_pair(self, symbol: str) -> Dict[str, Any]:
        symbol = symbol.upper()
        
        # We start with empty container
        stale_fields = []
        ctx = {
            "symbol": symbol,
            "rate_differential": None,
            "rate_diff_direction": "stable",
            "us_inflation_yoy": None,
            "us_inflation_trend": "unknown",
            "eu_inflation_yoy": None,
            "eu_inflation_trend": "unknown",
            "positioning": {},
            "macro_bias": "neutral",
            "macro_bias_reasoning": "",
            "upcoming_events": [],
            "stale_fields": stale_fields
        }

        # 1. High impact calendar events
        try:
            curr_list = ["EUR", "USD"] if symbol == "EURUSD" else ["USD"]
            ctx["upcoming_events"] = self.calendar.get_upcoming_high_impact(curr_list, hours_ahead=24)
        except Exception as e:
            logger.error(f"Error fetching calendar for {symbol}: {e}")
            stale_fields.append("upcoming_events")

        # 2. COT Positioning
        try:
            cot_data = self.cot.get_positioning(symbol)
            if cot_data:
                ctx["positioning"] = {
                    "net_position": cot_data.get("net_position"),
                    "extremity_signal": cot_data.get("extremity_signal"),
                    "long_pct": cot_data.get("long_pct"),
                    "net_change_week": cot_data.get("net_change_week"),
                    "as_of_date": cot_data.get("as_of_date")
                }
                if cot_data.get("stale"):
                    stale_fields.append("positioning")
        except Exception as e:
            logger.error(f"Error fetching COT for {symbol}: {e}")
            stale_fields.append("positioning")

        # 3. Dynamic metrics depending on pair
        if symbol == "EURUSD":
            # US Side
            us_snap = {}
            try:
                us_snap = self.fred.get_us_macro_snapshot()
                ctx["us_inflation_yoy"] = us_snap.get("cpi_yoy_pct")
                ctx["us_inflation_trend"] = us_snap.get("cpi_trend", "unknown")
                if us_snap.get("stale"):
                    stale_fields.append("us_inflation")
            except Exception as e:
                logger.error(f"Error fetching FRED US data: {e}")
                stale_fields.append("us_inflation")

            # EU Side
            eu_snap = {}
            try:
                eu_snap = self.ecb.get_eu_macro_snapshot()
                ctx["eu_inflation_yoy"] = eu_snap.get("hicp_yoy_pct")
                ctx["eu_inflation_trend"] = eu_snap.get("hicp_trend", "unknown")
                if eu_snap.get("stale"):
                    stale_fields.append("eu_inflation")
            except Exception as e:
                logger.error(f"Error fetching ECB EU data: {e}")
                stale_fields.append("eu_inflation")

            # Interest rates and differential
            fed_funds = us_snap.get("fed_funds_rate")
            ecb_depo = eu_snap.get("ecb_deposit_rate")

            if fed_funds is not None and ecb_depo is not None:
                # rate diff = Fed Funds Rate - ECB Deposit Rate
                diff = fed_funds - ecb_depo
                ctx["rate_differential"] = round(diff, 2)
                
                # Fetch US historical snapshot if possible to see rate diff 3 months ago
                # (Simple: check Fed Funds rate and ECB rate historical changes)
                # For safety, let's look at FRED Fed Funds 3 months ago vs ECB 3 months ago.
                # In typical production we'd do a time-series diff.
                # Here we compare current vs approx 3-months-ago snapshot from cache if possible,
                # or fallback to "stable" unless current diff differs significantly from a baseline.
                # Let's check cache history or calculate simple rate diff trend.
                ctx["rate_diff_direction"] = self._calculate_rate_diff_direction(symbol, diff)

            # EURUSD Macro Bias calculation
            self._determine_eurusd_bias(ctx, fed_funds, ecb_depo)

        elif symbol == "XAUUSD":
            # Gold drivers (DXY + Yields)
            gold_ctx = {}
            try:
                gold_ctx = self.gold_drivers.get_gold_context()
                ctx["gold_drivers"] = {
                    "dxy_trend_30d": gold_ctx.get("dxy_trend_30d"),
                    "real_yield_10y": gold_ctx.get("real_yield_10y"),
                    "real_yield_trend_30d": gold_ctx.get("real_yield_trend_30d"),
                    "fundamental_bias": gold_ctx.get("fundamental_bias"),
                    "bias_strength": gold_ctx.get("bias_strength")
                }
                ctx["macro_bias"] = gold_ctx.get("fundamental_bias", "neutral")
                
                real_yield_val = gold_ctx.get("real_yield_10y")
                yield_str = f"{real_yield_val}%" if real_yield_val is not None else "unknown"
                ctx["macro_bias_reasoning"] = (
                    f"Gold fundamental bias is {ctx['macro_bias']} based on DXY trend "
                    f"({gold_ctx.get('dxy_trend_30d')}) and 10Y Real Yield trend "
                    f"({gold_ctx.get('real_yield_trend_30d')}, current real yield: {yield_str})."
                )
                if gold_ctx.get("stale"):
                    stale_fields.append("gold_drivers")
            except Exception as e:
                logger.error(f"Error fetching gold drivers: {e}")
                stale_fields.append("gold_drivers")

        return ctx

    def _calculate_rate_diff_direction(self, symbol: str, current_diff: float) -> str:
        # Pull US macro snapshot to look at real history
        try:
            # Look up historical FRED observations of DFEDTARU (US) from 3 months ago
            obs_us = self.fred._fetch_series("DFEDTARU", limit=90)
            if not obs_us or len(obs_us) < 60:
                return "stable"
            
            # Simple 3 months (90 days) ago approximation
            hist_us = self.fred._get_latest_value(obs_us[60:90])
            
            # For ECB, since they meet less frequently, retrieve EU history
            # The ECB statistical API isn't easy to query for exact past dates quickly,
            # but we can fetch HICP or DFR history. Since we fetched DFR in ecb_client:
            # Let's approximate from cached snap or default
            obs_eu = self.ecb._fetch_series("FM", "D.U2.EUR.4F.KR.DFR.LEV")
            hist_eu_list = self.ecb._parse_sdmx_json(obs_eu)
            if not hist_eu_list or len(hist_eu_list) < 90:
                return "stable"
            
            # index -90 for daily series
            hist_eu = hist_eu_list[-90][1] if len(hist_eu_list) >= 90 else hist_eu_list[0][1]

            if hist_us is not None and hist_eu is not None:
                past_diff = hist_us - hist_eu
                change = current_diff - past_diff
                if change > 0.125: # More than 12.5 bps widening
                    return "widening"
                elif change < -0.125:
                    return "narrowing"
            
            return "stable"
        except Exception:
            return "stable"

    def _determine_eurusd_bias(self, ctx: Dict[str, Any], fed_funds: Optional[float], ecb_depo: Optional[float]) -> None:
        # Logic for EURUSD bias:
        # A widening rate differential (Fed Funds - ECB) favors USD -> Bearish EURUSD
        # A narrowing rate differential (ECB rising or Fed cutting) favors EUR -> Bullish EURUSD
        # If rate differential is stable, look at inflation trends:
        # Higher/rising US inflation -> Fed hawkish -> Bearish EURUSD
        # Higher/rising EU inflation -> ECB hawkish -> Bullish EURUSD
        bias = "neutral"
        reasons = []

        direction = ctx.get("rate_diff_direction")
        diff = ctx.get("rate_differential")

        if direction == "widening":
            bias = "bearish"
            reasons.append(f"US-EU rate differential is widening ({diff}%). Fed Funds rate is relatively stronger, favoring USD.")
        elif direction == "narrowing":
            bias = "bullish"
            reasons.append(f"US-EU rate differential is narrowing ({diff}%). ECB rates are catching up or Fed is easing, favoring EUR.")
        else:
            reasons.append(f"US-EU rate differential is stable ({diff}%).")

        # Overlay inflation prints
        us_inf = ctx.get("us_inflation_yoy")
        eu_inf = ctx.get("eu_inflation_yoy")
        us_trend = ctx.get("us_inflation_trend")
        eu_trend = ctx.get("eu_inflation_trend")

        if us_inf is not None and eu_inf is not None:
            reasons.append(f"US Inflation is {us_inf}% ({us_trend}) vs EU Inflation {eu_inf}% ({eu_trend}).")
            
            if bias == "neutral":
                # If rates stable, look at trends
                if us_trend == "rising" and eu_trend != "rising":
                    bias = "bearish"
                    reasons.append("Rising US inflation may keep Fed hawkish longer, boosting USD.")
                elif eu_trend == "rising" and us_trend != "rising":
                    bias = "bullish"
                    reasons.append("Rising EU inflation may keep ECB hawkish, boosting EUR.")

        ctx["macro_bias"] = bias
        ctx["macro_bias_reasoning"] = " ".join(reasons)
