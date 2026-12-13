"""Optional GPT-6.3 Astra research commentary for paper-trading signals.

The advisor is deliberately non-authoritative: it cannot create, alter, approve,
reject, size, or execute orders. Deterministic strategy and risk code remain in
control. All market inputs are completed historical candles.
"""
from __future__ import annotations

import json
import os
from typing import Any, Sequence


class AITradingAdvisor:
    def __init__(self, model: str = "gpt-6.3-astra", api_key: str | None = None):
        key = api_key or os.getenv("OPENAI_API_KEY")
        if not key:
            raise ValueError("OPENAI_API_KEY is required to enable the AI advisor")
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError('Install the "ai" extra: pip install -e ".[ai]"') from exc
        self.client = OpenAI(api_key=key, timeout=25.0, max_retries=1)
        self.model = model

    def review(self, *, market: str, symbol: str, timeframe: str,
               candles: Sequence[Any], signals: Sequence[Any]) -> dict[str, Any]:
        """Return commentary only; callers must never use it as an execution gate."""
        history = [
            {
                "time": candle.timestamp.isoformat(),
                "open": candle.open, "high": candle.high,
                "low": candle.low, "close": candle.close,
                "volume": candle.volume,
            }
            for candle in candles[-80:]
        ]
        candidates = [
            {
                "side": signal.side.value,
                "confidence_from_baseline": signal.confidence,
                "stop_loss": signal.stop_loss,
                "take_profit": signal.take_profit,
                "rationale": signal.rationale,
            }
            for signal in signals
        ]
        payload = {
            "market": market, "symbol": symbol, "timeframe": timeframe,
            "completed_candles_oldest_first": history,
            "deterministic_candidates": candidates,
        }
        response = self.client.responses.create(
            model=self.model,
            reasoning={"effort": "medium"},
            max_output_tokens=700,
            instructions=(
                "You are a cautious quantitative research reviewer. Assess only "
                "the supplied completed OHLCV candles and candidate signals. "
                "Do not claim certainty, do not invent external prices or news, "
                "and distinguish observable facts from hypotheses. Return one "
                "compact JSON object with keys: market_regime, candidate_assessment "
                "(array), key_risks (array), missing_evidence (array), summary. "
                "Each candidate assessment should identify side, alignment "
                "(supportive/mixed/contrary/unclear), and concise reasoning. "
                "This is commentary only, not a trade instruction."
            ),
            input=json.dumps(payload, separators=(",", ":")),
        )
        raw = (response.output_text or "").strip()
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {"summary": raw[:3000], "unparsed": True}
        if not isinstance(parsed, dict):
            return {"summary": "Advisor returned a non-object response.", "unparsed": True}
        return parsed
