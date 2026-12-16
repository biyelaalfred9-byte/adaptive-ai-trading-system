"""Refresh a two-year crypto OHLCV dataset and run isolated walk-forward research.

This job is research-only: it never opens paper or live positions and does not
modify the paper portfolio, engine cursor, or risk settings.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from trading_system.backtesting import BacktestConfig, Backtester
from trading_system.market_data.crypto_ccxt import CCXTMarketData
from trading_system.market_data.historical import HistoricalDataBackfiller
from trading_system.market_data.storage import CandleStore
from trading_system.research_runner import ResearchJob, ResearchRunner
from trading_system.walk_forward import SelectionPolicy, WalkForwardEvaluator

SYMBOLS = ("BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT")
PUBLIC_API_URL = "https://data-api.binance.vision/api/v3"


def run(days: int, database: str, output: str) -> dict[str, Any]:
    end = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(days=days)
    store = CandleStore(database)
    provider = CCXTMarketData(exchange_id="binance", public_api_url=PUBLIC_API_URL)
    backfiller = HistoricalDataBackfiller(provider, store)

    ingestion = []
    jobs = []
    for symbol in SYMBOLS:
        try:
            count = backfiller.backfill(
                market="crypto", symbol=symbol, timeframe="1h",
                start=start, end=end, page_limit=1000, max_pages=100,
            )
            loaded = len(store.get("crypto", symbol, "1h", limit=20_000))
            ingestion.append({
                "symbol": symbol, "status": "completed",
                "candles_upserted": count, "candles_available": loaded,
            })
            if loaded >= 1_250:
                jobs.append(ResearchJob(
                    market="crypto", symbol=symbol, timeframe="1h",
                    train_size=1_000, test_size=250, candle_limit=20_000,
                ))
            else:
                ingestion[-1]["research_status"] = "insufficient_data"
        except Exception as exc:
            ingestion.append({
                "symbol": symbol, "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
            })

    research = None
    if jobs:
        policy = SelectionPolicy(
            min_oos_trades=30,
            min_profitable_fold_ratio=0.60,
            max_worst_fold_drawdown_pct=5.0,
            min_profit_factor=1.10,
        )
        evaluator = WalkForwardEvaluator(Backtester(BacktestConfig()), policy)
        research = ResearchRunner(store, evaluator=evaluator).run(jobs)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "mode": "historical_research_only",
        "live_trading_enabled": False,
        "paper_portfolio_modified": False,
        "risk_limits_modified": False,
        "ingestion": ingestion,
        "research": research,
    }
    target = Path(output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "report": str(target),
        "ingestion": ingestion,
        "research_summary": research["summary"] if research else None,
    }, indent=2, allow_nan=False))
    if not jobs:
        raise SystemExit("No market series had enough historical candles for research.")
    if all(item["status"] == "failed" for item in ingestion):
        raise SystemExit("All historical data downloads failed.")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh data and run isolated strategy research.")
    parser.add_argument("--days", type=int, default=730)
    parser.add_argument("--database", default="research_market_data.sqlite3")
    parser.add_argument("--output", default="reports/historical-research.json")
    args = parser.parse_args()
    if args.days < 90:
        parser.error("--days must be at least 90")
    run(args.days, args.database, args.output)


if __name__ == "__main__":
    main()
