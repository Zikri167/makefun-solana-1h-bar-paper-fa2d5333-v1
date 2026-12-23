# Solana 1H Bar Paper Bot

[![make.fun bounty](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/Zikri167/makefun-solana-1h-bar-paper-fa2d5333-v1/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333/leaderboard)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/Zikri167/makefun-solana-1h-bar-paper-fa2d5333-v1/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333)

A deterministic paper-trading bot for the make.fun Solana 1H bar sprint.
It trades FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH and WIF on hourly bars
with a $10,000 paper account, long only, under a 25% per-symbol weight cap.

## Strategy

- Early beta sleeve: a small equal slice of every symbol at the first scored
  bar, so the book participates if the whole market drifts up.
- Dip entries: buy sharp 24-hour drops once the last hour stops falling.
- Momentum entries: buy strong 12-hour climbers.
- Trend entries: buy strength only when most symbols are rising together.
- Patient exits: a stop loss, a wide take-profit, a trailing stop after a
  good run, and a maximum holding period so capital keeps rotating.
- A small late probe keeps the trade count above the minimum when the
  market stays quiet.

Position sizes scale with equity, respect remaining cash and a per-order
weight cap, and a cooldown after each sale prevents instant re-entry.
Short histories are handled with shortened lookbacks instead of waiting.
The bot is fully deterministic: no clock, no randomness, no network.

## Run

The entrypoint speaks the agent-fun/bars-replay/v1 protocol on stdin/stdout:
`python3 main.py`, using only the Python standard library and the vendored
make.fun bars SDK in `vendor/`.
