#!/usr/bin/env python3
"""Independent, paper-only SMAOffsetOptV1 mechanics reproduction.

Uses public Binance Vision 5m spot candles. No API keys or order endpoints.
This is a conservative approximation, not Freqtrade's exact fill simulator:
entries and signal exits fill at next candle open; stop checks precede profit
targets when both are touched; trailing-stop changes apply from the next bar.
"""
from __future__ import annotations
import csv, io, json, math, urllib.request, zipfile
from collections import defaultdict
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

PAIRS = ("BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT")
START = (2023, 1)
END = (2026, 9)  # exclusive; includes data through August 2026
FEE = 0.001
SPREAD = 0.0002
SLIPPAGE = 0.0001
MAX_POSITIONS = 2
RISK_FRACTION = 0.005
STOP_DISTANCE = 0.01
INITIAL_EQUITY = 1000.0
CACHE = Path("research/market-data/smaoffset")
OUT = Path("research/results/smaoffset")


def months():
    y, m = START
    while (y, m) < END:
        yield y, m
        m += 1
        if m == 13:
            y, m = y + 1, 1


def download_month(job):
    symbol, year, month = job
    name = f"{symbol}-5m-{year}-{month:02d}.zip"
    path = CACHE / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        url = f"https://data.binance.vision/data/spot/monthly/klines/{symbol}/5m/{name}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                payload = response.read()
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(payload)
            tmp.replace(path)
        except Exception as exc:
            if "404" in str(exc):
                return []
            raise RuntimeError(f"{name}: {exc}") from exc
    with zipfile.ZipFile(path) as archive:
        with archive.open(archive.namelist()[0]) as raw:
            rows = csv.reader(io.TextIOWrapper(raw, encoding="utf-8"))
            result = []
            for row in rows:
                if not row or not row[0].isdigit():
                    continue
                ts = int(row[0])
                if ts >= 100_000_000_000_000:
                    ts //= 1000
                result.append((ts, *map(float, row[1:6])))
            return result


def load_market(symbol):
    by_ts = {}
    jobs = [(symbol, y, m) for y, m in months()]
    with ThreadPoolExecutor(max_workers=8) as pool:
        for chunk in pool.map(download_month, jobs):
            for row in chunk:
                by_ts[row[0]] = row
    data = [by_ts[t] for t in sorted(by_ts)]
    if len(data) < 100_000:
        raise RuntimeError(f"{symbol}: incomplete history ({len(data)} candles)")
    return data


def sma(values, period):
    out = [None] * len(values)
    running = 0.0
    for i, value in enumerate(values):
        running += value
        if i >= period:
            running -= values[i-period]
        if i >= period-1:
            out[i] = running / period
    return out


def ema(values, period):
    out = [None] * len(values)
    if len(values) < period:
        return out
    alpha = 2.0 / (period + 1)
    prev = sum(values[:period]) / period
    out[period-1] = prev
    for i in range(period, len(values)):
        prev = values[i] * alpha + prev * (1-alpha)
        out[i] = prev
    return out


def prepare(data):
    close = [r[4] for r in data]
    buy_ma = sma(close, 34)
    sell_ma = ema(close, 30)
    buy_line = [x * 0.90 if x is not None else None for x in buy_ma]
    sell_line = [x * 1.012 if x is not None else None for x in sell_ma]
    buy = [False] * len(data)
    sell = [False] * len(data)
    for i in range(1, len(data)):
        if buy_line[i] is not None and buy_line[i-1] is not None:
            buy[i] = close[i] > buy_line[i] and close[i-1] <= buy_line[i-1] and data[i][5] > 0
        if sell_line[i] is not None and sell_line[i-1] is not None:
            sell[i] = close[i] < sell_line[i] and close[i-1] >= sell_line[i-1] and data[i][5] > 0
    return buy, sell


def cost_price(price, side):
    # Marketable fill: half-spread plus slippage in the adverse direction.
    impact = SPREAD / 2 + SLIPPAGE
    return price * (1 + impact if side == "buy" else 1 - impact)


def summarize(trades, start, end, label):
    selected = [t for t in trades if start <= t["exit_ts"] < end]
    wins = [t["net_pnl"] for t in selected if t["net_pnl"] > 0]
    losses = [-t["net_pnl"] for t in selected if t["net_pnl"] < 0]
    gross_loss = sum(losses)
    return {
        "window": label, "trades": len(selected),
        "wins": len(wins), "losses": len(losses),
        "win_rate_pct": round(100*len(wins)/len(selected), 2) if selected else 0,
        "net_pnl_usdt": round(sum(t["net_pnl"] for t in selected), 4),
        "profit_factor": round(sum(wins)/gross_loss, 4) if gross_loss else None,
        "average_trade_usdt": round(sum(t["net_pnl"] for t in selected)/len(selected), 4) if selected else 0,
    }


def run():
    markets = {}
    for symbol in PAIRS:
        data = load_market(symbol)
        markets[symbol] = (data, *prepare(data))
        print(f"DATA {symbol}: {len(data):,} candles; {datetime.fromtimestamp(data[0][0]/1000, timezone.utc)} -> {datetime.fromtimestamp(data[-1][0]/1000, timezone.utc)}", flush=True)

    events = sorted((row[0], symbol, i) for symbol, (data, _, _) in markets.items() for i, row in enumerate(data))
    cash = INITIAL_EQUITY
    positions = {}
    trades = []
    equity_peak = INITIAL_EQUITY
    max_dd = 0.0
    daily_start = {}
    daily_stopped = set()
    last_close = {}

    for ts, symbol, i in events:
        data, buy, sell = markets[symbol]
        if i + 1 >= len(data):
            continue
        row = data[i]
        open_, high, low, close = row[1:5]
        last_close[symbol] = close
        day = datetime.fromtimestamp(ts/1000, timezone.utc).strftime("%Y-%m-%d")
        marked = cash + sum(p["notional"] * last_close.get(s, p["entry"]) / p["entry"] for s,p in positions.items())
        daily_start.setdefault(day, marked)
        if day in daily_stopped:
            pass

        pos = positions.get(symbol)
        if pos:
            exit_px, reason = None, None
            # Existing protective stop is evaluated before new intrabar highs.
            if low <= pos["stop"]:
                exit_px, reason = pos["stop"], "protective_or_trailing_stop"
            else:
                age_min = (ts - pos["entry_ts"]) / 60000
                roi = 0.10 if age_min < 60 else 0.07 if age_min < 90 else 0.056 if age_min < 220 else 0.0
                target = pos["entry"] * (1 + roi)
                if high >= target:
                    exit_px, reason = target, "roi"
                elif sell[i]:
                    exit_px, reason = data[i+1][1], "sell_signal_next_open"
            if exit_px is not None:
                fill = cost_price(exit_px, "sell")
                gross = pos["quantity"] * (fill - pos["entry"])
                fee_out = pos["quantity"] * fill * FEE
                pnl = gross - pos["fee_in"] - fee_out
                cash += pos["notional"] + gross - fee_out
                trades.append({
                    "symbol": symbol, "entry_ts": pos["entry_ts"], "exit_ts": ts,
                    "entry": pos["entry"], "exit": fill, "reason": reason,
                    "net_pnl": pnl, "fees": pos["fee_in"] + fee_out,
                })
                del positions[symbol]

        # Mark-to-market and hard daily stop. If reached, block new entries that day.
        marked = cash + sum(p["notional"] * last_close.get(s, p["entry"]) / p["entry"] for s,p in positions.items())
        if marked <= daily_start[day] * 0.98:
            daily_stopped.add(day)
        equity_peak = max(equity_peak, marked)
        max_dd = max(max_dd, (equity_peak-marked)/equity_peak if equity_peak else 0)

        if (symbol not in positions and day not in daily_stopped and buy[i]
                and len(positions) < MAX_POSITIONS and marked > 0):
            # 0.5% equity risk with a 1% protective stop; max 1x notional.
            risk_cash = marked * RISK_FRACTION
            notional = min(risk_cash / STOP_DISTANCE, marked / MAX_POSITIONS, cash)
            if notional > 5:
                fill = cost_price(data[i+1][1], "buy")
                qty = notional / fill
                fee_in = notional * FEE
                total = notional + fee_in
                if total <= cash:
                    cash -= total
                    positions[symbol] = {
                        "entry": fill, "entry_ts": data[i+1][0],
                        "notional": notional, "quantity": qty, "fee_in": fee_in,
                        "stop": fill * (1-STOP_DISTANCE),
                        "peak": fill, "trail_active": False,
                    }

        # Trailing logic only arms after +5.1%; new stop applies from next candle.
        pos = positions.get(symbol)
        if pos:
            pos["peak"] = max(pos["peak"], high)
            if pos["peak"] >= pos["entry"] * 1.051:
                pos["trail_active"] = True
            if pos["trail_active"]:
                pos["stop"] = max(pos["stop"], pos["peak"] * 0.98)

    # Close remaining positions at final available close, with costs.
    for symbol, pos in list(positions.items()):
        data = markets[symbol][0]
        px = cost_price(data[-1][4], "sell")
        gross = pos["quantity"] * (px-pos["entry"])
        fee_out = pos["quantity"] * px * FEE
        pnl = gross-pos["fee_in"]-fee_out
        cash += pos["notional"]+gross-fee_out
        trades.append({"symbol":symbol,"entry_ts":pos["entry_ts"],"exit_ts":data[-1][0],
                       "entry":pos["entry"],"exit":px,"reason":"end_of_data",
                       "net_pnl":pnl,"fees":pos["fee_in"]+fee_out})

    OUT.mkdir(parents=True, exist_ok=True)
    trades.sort(key=lambda x:x["exit_ts"])
    with (OUT/"trades.csv").open("w", newline="") as f:
        writer=csv.DictWriter(f, fieldnames=list(trades[0]) if trades else ["symbol"])
        writer.writeheader(); writer.writerows(trades)
    ts=lambda s:int(datetime.strptime(s,"%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()*1000)
    report={
        "strategy":"Independent SMAOffsetOptV1 mechanics reproduction",
        "pairs":list(PAIRS),"timeframe":"5m","period":"2023-01-01 through 2026-08-31",
        "assumptions":{"fee_per_side":FEE,"spread_bps":2,"slippage_bps":1,
          "entry":"next candle open","signal_exit":"next candle open",
          "stop_priority":"protective stop before ROI if both touched",
          "trailing":"arms at +5.1%, trails 2%, updated for following candle",
          "roi_schedule_minutes":{"0":0.10,"60":0.07,"90":0.056,"220":0.0},
          "positions_max":MAX_POSITIONS,"risk_per_trade_pct":0.5,
          "protective_stop_pct":1.0,"daily_loss_stop_pct":2.0,
          "live_trading":False,"note":"Conservative approximation; no 1m detail replay, and reported exit-window P&L is trade-based rather than daily portfolio compounding."},
        "initial_equity":INITIAL_EQUITY,"ending_cash_after_liquidation":round(cash,4),
        "max_marked_drawdown_pct":round(100*max_dd,3),
        "full":summarize(trades,0,2**63-1,"full_2023_2026"),
        "development":summarize(trades,ts("2023-01-01"),ts("2025-01-01"),"2023-2024"),
        "untouched_holdout":summarize(trades,ts("2025-01-01"),ts("2026-09-01"),"2025-2026-08"),
        "trade_count":len(trades),
        "promotion_gate":"Reject unless holdout PF > 1.5, positive net P&L, adequate trade count, and portfolio drawdown <= 5%; this run is research only."
    }
    (OUT/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2),flush=True)

if __name__=="__main__":
    run()
