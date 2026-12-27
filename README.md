[![make.fun · u-bryanphan-solana-1h-bar-paper-4f6b32c7](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7/karmilanerila/solana-1h-paper-sprint-dec27/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7/karmilanerila/solana-1h-paper-sprint-dec27/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7)

# Solana 1H Paper Sprint — Selective Momentum Bot

[![make.fun bounty](https://img.shields.io/badge/make.fun-bounty-blue)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7)

Deterministic paper-trading bot for make.fun's `solana-bars-1h` template
(`bars-forward-72h`, ranked by net PnL). Paper money only; no real funds.

## Strategy

Cash-first selective cross-sectional momentum over the seven-symbol
hourly universe (FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF):

- **Entry:** up ≥4% over 24h and still rising over 6h, RSI(14) < 76,
  volatility-adjusted momentum score `(0.6·r12 + 0.4·r24) / vol24 > 4.0`,
  with market-regime confirmation (median 24h return > −1%, ≥4 of 7
  assets up over 24h) unless the asset alone is up ≥8%. At most 3
  positions at 25% of equity each (17.5% on thin breadth), six-bar
  re-entry cooldown.
- **Exit:** −6% stop, 6.5% trailing drawdown from peak close, 24 bars
  held, 6h return below −4.5%, or RSI ≥ 84.
- **Guardrail probe:** if fewer than 8 orders by traded bars 30–58, one
  15% probe in the strongest 12h asset, sold after 6 bars, keeps the
  minimum-trades rule reachable.

Parameters were picked from the robust plateau of rolling 72h
walk-forward windows over 90 days of hourly closes (71 windows,
25 bps/side costs): median −$54 and mean −$51 per $10k window versus
−$235 median for equal-weight buy-and-hold, beating buy-and-hold in
63% of windows, max drawdown 8%. Dip-buying variants tested worse and
were dropped. Past windows do not guarantee forward results.

## Layout

- `main.py` — strategy (Python 3.13, standard library only)
- `vendor/makefun_bars.py` — minimal `agent-fun/bars-replay/v1` wire shim

## License

MIT
