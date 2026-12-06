#!/usr/bin/env python3
"""Read-only Polymarket Data API v2 wallet performance audit."""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://data-api.polymarket.com/v2"
USER_AGENT = "polymarket-wallet-audit/0.2 (read-only research)"
PAGE_SIZE = 500
MAX_PAGES = 2000
DEFAULT_WALLETS = {
    "rn1": "0x2005d16a84ceefa912d4e380cd32e7ff827875ea",
    "sovereign": "0xee613b3fc183ee44f9da9c05f53e2da107e3debf",
    "swisstony": "0x204f72f35326db932158cba6adff0b9a1da95e14",
}


def get_json(path: str, params: dict) -> dict:
    url = f"{BASE}{path}?{urlencode(params)}"
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(req, timeout=45) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"GET {path} failed: {exc}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError(f"Unexpected response from {path}: expected v2 JSON envelope")
    return payload


def fetch_pages(path: str, params: dict) -> list[dict]:
    rows, cursor = [], None
    for page in range(MAX_PAGES):
        query = dict(params)
        query["limit"] = PAGE_SIZE
        if cursor:
            query["cursor"] = cursor
        payload = get_json(path, query)
        data = payload.get("data")
        if not isinstance(data, list):
            raise RuntimeError(f"Unexpected {path} response: missing data list")
        rows.extend(row for row in data if isinstance(row, dict))
        pagination = payload.get("pagination") or {}
        cursor = pagination.get("next_cursor")
        if not cursor or not pagination.get("has_more", bool(cursor)):
            return rows
        time.sleep(0.15)
    raise RuntimeError(f"{path} exceeded safety page cap ({MAX_PAGES}); refusing partial results")


def n(row: dict, *keys: str) -> float | None:
    for key in keys:
        value = row.get(key)
        if value is not None:
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
    return None


def audit(name: str, wallet: str) -> dict:
    wallet = wallet.strip().lower()
    if not wallet.startswith("0x") or len(wallet) != 42:
        raise ValueError(f"Expected full 42-character 0x wallet address, got {wallet!r}")

    closed = fetch_pages("/positions", {"user": wallet, "status": "CLOSED", "sort_by": "REALIZED_PNL", "sort_direction": "DESC"})
    open_positions = fetch_pages("/positions", {"user": wallet, "status": "OPEN", "sort_by": "CURRENT_VALUE", "sort_direction": "DESC"})
    pnl_payload = get_json("/user-pnl", {"user": wallet, "interval": "all", "fidelity": "1d"})
    pnl_data = pnl_payload.get("data") or {}
    points = pnl_data.get("points") or []
    if not isinstance(points, list):
        raise RuntimeError("/user-pnl response did not contain a points list")

    realized_values = [n(p, "realized_pnl") for p in closed]
    realized_values = [v for v in realized_values if v is not None]
    total_realized = sum(realized_values)
    winners = sum(v > 0 for v in realized_values)
    losers = sum(v < 0 for v in realized_values)
    closed_cost = sum(n(p, "total_cost_usdc", "entry_cost_usdc") or 0.0 for p in closed)
    roi = total_realized / closed_cost if closed_cost > 0 else None

    valid_points = [p for p in points if isinstance(p, dict) and n(p, "economic_pnl", "realized_pnl") is not None]
    valid_points.sort(key=lambda p: n(p, "timestamp") or 0)
    series_key = "economic_pnl" if any(n(p, "economic_pnl") is not None for p in valid_points) else "realized_pnl"
    series = [(n(p, series_key), n(p, "timestamp")) for p in valid_points]
    series = [(v, ts) for v, ts in series if v is not None]
    peak = None
    max_dd_usd = 0.0
    max_dd_pct = 0.0
    for value, _ in series:
        peak = value if peak is None else max(peak, value)
        dd = peak - value
        max_dd_usd = max(max_dd_usd, dd)
        if peak > 0:
            max_dd_pct = max(max_dd_pct, dd / peak)

    final_pnl = n(valid_points[-1], series_key) if valid_points else None
    latest_point = valid_points[-1] if valid_points else {}
    return {
        "wallet_name": name,
        "wallet": wallet,
        "closed_positions_count": len(closed),
        "winning_closed_positions": winners,
        "losing_closed_positions": losers,
        "closed_position_win_rate": winners / len(realized_values) if realized_values else None,
        "closed_positions_realized_pnl_usd_sum": total_realized,
        "closed_positions_cost_basis_usd": closed_cost,
        "closed_positions_roi_on_cost_basis": roi,
        "open_positions_count": len(open_positions),
        "open_positions_current_value_usd": sum(n(p, "current_value") or 0.0 for p in open_positions),
        "official_user_pnl_final_usd": final_pnl,
        "official_user_pnl_component": series_key,
        "official_user_pnl_last_point": latest_point,
        "official_user_pnl_points": len(valid_points),
        "official_user_pnl_max_drawdown_usd": max_dd_usd if series else None,
        "official_user_pnl_max_drawdown_pct_of_prior_peak": max_dd_pct if series else None,
        "pnl_series_first_timestamp": valid_points[0].get("timestamp") if valid_points else None,
        "pnl_series_last_timestamp": latest_point.get("timestamp") if valid_points else None,
        "interpretation_note": "Closed-position aggregates and official cumulative PnL series are separate views; do not add them. Position win rate is position-count weighted, not stake weighted. API PnL components can be null when unavailable.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wallet", action="append", help="Full 0x wallet address; repeat for multiple wallets")
    parser.add_argument("--out", default="polymarket_wallet_audit.json")
    args = parser.parse_args()
    selected = args.wallet or list(DEFAULT_WALLETS.items())
    results, errors = [], []
    for item in selected:
        if isinstance(item, tuple):
            name, wallet = item
        else:
            name, wallet = item[:10], item
        try:
            results.append(audit(name, wallet))
        except Exception as exc:
            errors.append({"wallet_name": name, "wallet": wallet, "error": str(exc)})
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "READ_ONLY",
        "data_api": "Polymarket Data API v2",
        "wallets": results,
        "errors": errors,
        "limitations": [
            "Historical copy-delay execution tests are not included; they require timestamped historical order-book depth and realistic queue/fill modelling.",
            "Wallet PnL is reported by Polymarket's official PnL endpoint; attribution of specific strategy edge still requires trade-level reconstruction.",
            "Closed-position win rate counts positions equally regardless of stake size.",
            "Open-position value is a current snapshot and is not added to realized PnL.",
        ],
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))
    return 1 if errors and not results else 0


if __name__ == "__main__":
    sys.exit(main())
