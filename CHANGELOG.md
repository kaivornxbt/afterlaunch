# Changelog

## v0.3.0 (2026-12-05)

- Pools on launchpad bonding curves are counted separately; checks score AMM pools only
- New check: risky Token-2022 extensions (transfer fee, transfer hook, permanent delegate, default-frozen, non-transferable, pausable, mint close authority), read from Solana RPC
- Daily markdown report in `reports/`
- Page: four-stage funnel, token lookup by mint, pool or symbol, stale-data banner, run health, link previews
- Data schema documented in `docs/SCHEMA.md`; lint in CI

## v0.2.0 (2026-12-05)

- Daily snapshots anchored on Solana: SHA-256 written with the Memo program, logged in `onchain.json`
- 7-day survival cohorts, split by whether a token passed all checks on day 0
- Survivors by DEX, dev wallet holding, GT score
- Open dataset: hourly history CSV, daily JSON and CSV snapshots
- Offline unit tests and CI

## v0.1.0 (2026-12-05)

- Hourly funnel: Solana launch rate, day-one survivors with $10K+ liquidity, seven checks per token
- Coingecko `new_pools`, `megafilter`, token info; Solana RPC mint and freeze authority
- GitHub Pages dashboard, hourly GitHub Action
