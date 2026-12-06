#!/usr/bin/env python3
"""Read-only Polymarket wallet audit. No signing keys, orders, or trading endpoints."""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://data-api.polymarket.com"
USER_AGENT = "polymarket-wallet-audit/0.1 (read-only research)"
PAGE_SIZE = 500
MAX_PAGES = 20
DEFAULT_WALLETS = {
    "rn1": "0x2005d16a84ceefa912d4e380cd32e7ff827875ea",
    "sovereign": "0xee613b3fc183ee44f9da9c05f53e2da107e3debf",
    "swisstony": "0x204f72f35326db932158cba6adff0b9a1da95e14",
}


def get_json(path: str, params: dict) -> list:
    url = f"{BASE}{path}?{urlencode(params)}"
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(req, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"GET {path} failed: {exc}") from exc
    if not isinstance(payload, list):
        raise RuntimeError(f"Unexpected response from {path}: expected JSON list")
    return payload


def paginate(path: str, wallet: str, *, extra: dict | None = None) -> list:
    rows, seen = [], set()
    for page in range(MAX_PAGES):
        params = {"user": wallet, "limit": PAGE_SIZE, "offset": page * PAGE_SIZE}
        params.update(extra or {})
        batch = get_json(path, params)
        if not batch:
            break
        fresh = []
        for row in batch:
            key = json.dumps(row, sort_keys=True, separators=(",", ":"))
            if key not in seen:
                seen.add(key)
                fresh.append(row)
        rows.extend(fresh)
        if len(batch) < PAGE_SIZE:
            break
        time.sleep(0.15)
    return rows


def num(row: dict, *keys: str) -> float:
    for key in keys:
        try:
            value = row.get(key)
            if value is not None:
                return float(value)
        except (TypeError, ValueError):
            pass
    return 0.0


def iso(ts: float) -> str:
    if not ts:
        return ""
    try:
        return datetime.fromtimestamp(ts, timezone.utc).isoformat()
    except (ValueError, OverflowError, OSError):
        return ""


def audit(wallet: str) -> dict:
    wallet = wallet.strip().lower()
    if not wallet.startswith("0x") or len(wallet) != 42:
        raise ValueError(f"Expected full 42-character 0x wallet address, got {wallet!r}")

    closed = paginate("/closed-positions", wallet)
    activity = paginate("/activity", wallet, extra={"type": "TRADE"})

    # Closed-position endpoint is the settlement source. Activity is descriptive;
    # summing trade notional is turnover, not profit or capital invested.
    realized = [num(p, "realizedPnl", "realizedPNL") for p in closed]
    total_pnl = sum(realized)
    total_bought = sum(num(p, "totalBought", "total_bought") for p in closed)
    winners = sum(1 for p in realized if p > 0)
    losers = sum(1 for p in realized if p < 0)
    closed_n = len(closed)
    win_rate = winners / closed_n if closed_n else None
    roi_on_closed_cost = total_pnl / total_bought if total_bought > 0 else None

    # A rough settlement-order drawdown proxy; API order is not guaranteed to be
    # a complete chronological equity curve and is labelled accordingly.
    ordered = sorted(closed, key=lambda p: num(p, "timestamp", "endDate", "closedAt"))
    equity, peak, max_dd = 0.0, 0.0, 0.0
    for p in ordered:
        equity += num(p, "realizedPnl", "realizedPNL")
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, (peak - equity) / peak)

    sides = defaultdict(int)
    activity_volume = 0.0
    for row in activity:
        sides[str(row.get("side", "UNKNOWN")).upper()] += 1
        activity_volume += num(row, "usdcSize", "usdc_size", "size") if row.get("usdcSize") is not None else num(row, "size") * num(row, "price")

    return {
        "wallet": wallet,
        "closed_positions": closed_n,
        "winning_positions": winners,
        "losing_positions": losers,
        "win_rate": win_rate,
        "realized_pnl_usd": total_pnl,
        "closed_position_cost_basis_usd": total_bought,
        "roi_on_closed_cost_basis": roi_on_closed_cost,
        "max_drawdown_proxy": max_dd if closed_n else None,
        "drawdown_note": "Proxy from cumulative realized PnL in API settlement-time order; not full account equity drawdown.",
        "trade_activity_rows": len(activity),
        "activity_sides": dict(sides),
        "activity_turnover_usd_approx": activity_volume,
        "data_note": "Closed positions provide realized settlement PnL. Activity turnover is not profit. Open positions, deposits, withdrawals, and wallet transfers are not included in ROI.",
        "first_closed_timestamp_utc": iso(min((num(p, "timestamp", "endDate", "closedAt") for p in closed), default=0)),
        "last_closed_timestamp_utc": iso(max((num(p, "timestamp", "endDate", "closedAt") for p in closed), default=0)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wallet", action="append", help="Full 0x wallet address; repeat for multiple wallets (defaults to the three researched wallets)")
    parser.add_argument("--out", default="polymarket_wallet_audit.json")
    args = parser.parse_args()
    results, errors = [], []
    for wallet in (args.wallet or list(DEFAULT_WALLETS.values())):
        try:
            results.append(audit(wallet))
        except Exception as exc:
            errors.append({"wallet": wallet, "error": str(exc)})
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "READ_ONLY",
        "wallets": results,
        "errors": errors,
        "limitations": [
            "This report does not infer strategy edge from wallet size or trade count.",
            "Copy-delay tests require timestamped historical order-book data; wallet activity alone cannot establish executable delayed prices.",
            "ROI denominator is closed-position cost basis, not deposits or average account equity.",
            "API pagination is capped at 10,000 rows per endpoint in this starter audit; increase only after checking endpoint limits.",
            "Wallet histories can include transfers, redemptions, partial closes, and data revisions; reconcile before treating metrics as investment evidence."
        ]
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))
    return 1 if errors and not results else 0


if __name__ == "__main__":
    sys.exit(main())
