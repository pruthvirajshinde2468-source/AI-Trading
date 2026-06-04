"""
Claude AI Setup Reviewer

This module handles querying Anthropic's Claude 3.5 Sonnet to get a sober,
expert-level second opinion on detected trade setups. It includes caching
to save API costs and cost logging.
"""

import time
import json
from loguru import logger

try:
    import anthropic
except ImportError:
    anthropic = None
    logger.warning("Anthropic library is not installed.")


class ClaudeReviewer:
    """
    Communicates with Anthropic API to review trade setups and return confluences,
    confidence ratings, and potential red flags.
    """

    def __init__(self, api_key: str):
        self.api_key = api_key
        self.client = None
        self.cache = {}  # Key: (symbol, side, timeframe, entry) -> (timestamp, review_dict)

        if anthropic and self.api_key and not self.api_key.startswith("sk-ant-api03-xxxx"):
            try:
                self.client = anthropic.Anthropic(api_key=self.api_key)
                logger.info("Initialized Anthropic client successfully.")
            except Exception as e:
                logger.error(f"Failed to initialize Anthropic client: {e}")

    def review_setup(self, setup, account_context: dict, macro_context: dict = None) -> dict:
        """
        Sends the setup and context to Claude for audit.
        Caches reviews for 5 minutes. Returns fallback dict on API failure.

        Args:
            setup: Setup dataclass instance
            account_context: Dictionary with balance, daily_pnl_pct, remaining_budget, suggestions_today
            macro_context: Optional dictionary with rates, inflation, COT positioning, high-impact events
        """
        symbol = setup.symbol.upper()
        side = setup.side.upper()
        timeframe = setup.timeframe
        entry = setup.entry

        # 1. Cache Check (5 minutes = 300 seconds)
        cache_key = (symbol, side, timeframe, entry)
        current_time = time.time()
        if cache_key in self.cache:
            cache_ts, cached_review = self.cache[cache_key]
            if current_time - cache_ts < 300:
                logger.info(f"Using cached Claude review for {symbol} {side} at {entry}")
                return cached_review

        # 2. Setup Fallback if API key is placeholders or client not initialized
        fallback_review = {
            "confidence": int(setup.raw_score),
            "reasoning": f"Detector raw confluence score is {setup.raw_score:.1f}. Check support/resistance bounce zones carefully.",
            "red_flags": ["Claude API reviewer unavailable (placeholder credentials), manual caution recommended."]
        }

        if not self.client:
            logger.warning("Claude client is not initialized. Using fallback review.")
            return fallback_review

        # 3. Formulate prompt
        # Calculate R:R distance
        stop_dist = abs(entry - setup.stop_loss)
        rr_ratio = abs(setup.take_profit - entry) / stop_dist if stop_dist > 0 else 1.5

        balance = account_context.get("balance", 1000.0)
        daily_pnl_pct = account_context.get("daily_pnl_pct", 0.0)
        remaining_budget = account_context.get("remaining_budget", 0.0)
        suggestions_today = account_context.get("suggestions_today", 0)

        macro_block = ""
        if macro_context:
            rate_diff = macro_context.get("rate_differential")
            rate_dir = macro_context.get("rate_diff_direction")
            us_inf = macro_context.get("us_inflation_yoy")
            us_inf_trend = macro_context.get("us_inflation_trend")
            eu_inf = macro_context.get("eu_inflation_yoy")
            eu_inf_trend = macro_context.get("eu_inflation_trend")
            
            positioning = macro_context.get("positioning", {})
            net_pos = positioning.get("net_position")
            extremity = positioning.get("extremity_signal")
            
            bias = macro_context.get("macro_bias")
            bias_reason = macro_context.get("macro_bias_reasoning")
            
            upcoming_list = macro_context.get("upcoming_events", [])
            events_str = ", ".join([f"{e.get('name')} ({e.get('currency')})" for e in upcoming_list]) if upcoming_list else "None"

            # Dynamic components depending on symbol
            pair_macro_str = ""
            if symbol == "EURUSD":
                pair_macro_str = (
                    f"- Rate differential: {rate_diff}% ({rate_dir})\n"
                    f"- US inflation YoY: {us_inf}% ({us_inf_trend})\n"
                    f"- EU inflation YoY: {eu_inf}% ({eu_inf_trend})\n"
                )
            elif symbol == "XAUUSD":
                gold_drv = macro_context.get("gold_drivers", {})
                dxy_trend = gold_drv.get("dxy_trend_30d")
                yield_val = gold_drv.get("real_yield_10y")
                yield_trend = gold_drv.get("real_yield_trend_30d")
                pair_macro_str = (
                    f"- Gold Drivers: DXY trend: {dxy_trend}, 10Y Real Yield: {yield_val}% ({yield_trend})\n"
                )

            macro_block = f"""
Macro context for {symbol}:
{pair_macro_str}- Positioning: {net_pos} ({extremity})
- Macro bias: {bias} — {bias_reason}
- High-impact events in next 24h: {events_str}
"""

        prompt = f"""
You are a senior forex trading mentor reviewing a setup detected by an automated scanner. Your job is to give the trader a sober, honest second opinion. You are not promotional — if the setup is mediocre, say so.

Evaluate the setup generated by the detector `{setup.detector_name}`. Consider any active trend (e.g. from the detector features or macro context) and news context (e.g. upcoming high-impact economic events). When the macro bias or the active trend contradicts the chart setup direction, that's a significant red flag — call it out specifically. When they align, that's a confidence boost but don't double-count it. If 'stretched' positioning exists in the direction of the setup, mention contrarian risk. If a high-impact news event is within 4 hours, suggest waiting or sizing down.

Setup detected:
{symbol} {side}
Entry: {entry}
Stop Loss: {setup.stop_loss}
Take Profit: {setup.take_profit}
Risk:Reward: {rr_ratio:.2f}
Timeframe: {timeframe}
Detector: {setup.detector_name}
Detector's raw score: {setup.raw_score}/100

Market context:
{json.dumps(setup.features, indent=2)}
{macro_block}
Trader's account context:
- Current balance: ${balance:.2f}
- Today's P&L so far: {daily_pnl_pct:+.2%}
- Remaining daily risk budget: ${remaining_budget:.2f}
- Setups suggested today already: {suggestions_today}

Respond in JSON only, no other text:
{{
  "confidence": <0-100 integer>,
  "reasoning": "<2-3 sentence explanation>",
  "red_flags": ["<flag1>", "<flag2>", ...]
}}

Confidence calibration:
- 80+ : strong setup, all factors aligned
- 60-79 : decent setup with one or two minor concerns
- 40-59 : marginal, you'd want extra confirmation
- below 40 : weak, probably skip
"""

        try:
            logger.info(f"Querying Claude 3.5 Sonnet to review setup: {symbol} {side}...")
            
            # Request response from Anthropic API
            response = self.client.messages.create(
                model="claude-3-5-sonnet-20241022",
                max_tokens=600,
                temperature=0.2,
                messages=[
                    {"role": "user", "content": prompt}
                ]
            )

            # Parse JSON safely (removing markdown code fences if generated)
            content = response.content[0].text.strip()
            if content.startswith("```"):
                lines = content.split("\n")
                if lines[0].startswith("```json"):
                    content = "\n".join(lines[1:-1])
                elif lines[0].startswith("```"):
                    content = "\n".join(lines[1:-1])
            
            review_dict = json.loads(content)

            # Estimate cost: Input is $3.00/M tokens, Output is $15.00/M tokens
            input_tokens = response.usage.input_tokens
            output_tokens = response.usage.output_tokens
            cost = (input_tokens * 3.0 / 1_000_000.0) + (output_tokens * 15.0 / 1_000_000.0)
            logger.info(f"Claude API Usage: input={input_tokens} t, output={output_tokens} t | Est. Cost: ${cost:.5f}")

            # Cache the result
            self.cache[cache_key] = (current_time, review_dict)
            return review_dict

        except Exception as e:
            logger.error(f"Claude API request failed: {e}. Using fallback review.")
            return fallback_review


    def analyze_setup(self, setup_info: dict) -> str:
        """
        Deprecated: Maintained for backward compatibility with Phase 1 imports test.
        """
        return (
            f"Claude analysis: Price Action bounce on {setup_info.get('symbol')} "
            "aligns with key structure levels."
        )


# Backward compatibility import alias
ClaudeClient = ClaudeReviewer
