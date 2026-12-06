# Polymarket wallet audit (read-only)

This is an isolated research utility. It does not connect to a signer, submit orders, or touch the existing crypto/forex paper portfolio.

## Run

Python 3.11+, standard library only:

```bash
python research/polymarket_wallet_audit.py --wallet 0xFULL_WALLET_ADDRESS --out reports/wallet_audit.json
```

Repeat `--wallet` to compare wallets. Use full addresses, not shortened leaderboard labels.

## What it measures

- Closed-position realized PnL from Polymarket's public Data API.
- Win/loss counts and a clearly labelled cost-basis ROI estimate.
- Trade activity counts, side mix, and approximate turnover.
- A rough realized-PnL drawdown proxy.

## Important limitations

This is a first-pass wallet accounting audit, not proof of a tradable strategy. Cost-basis ROI is not account ROI: deposits, withdrawals, transfers, open positions, and capital timing are not represented. The drawdown proxy is not full equity drawdown. Activity turnover is not profit.

A valid delayed-copy test needs historical order-book ticks at each wallet entry time plus executable bid/ask depth. Wallet activity alone cannot tell us what price a follower could have obtained 1, 5, or 30 minutes later. Do not enable live trading based on this report.

Public endpoint: https://data-api.polymarket.com
