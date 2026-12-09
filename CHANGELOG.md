# Changelog

## v0.8.1 (2026-12-09)

- Fix: the in-browser verify step 3 failed with "Access forbidden". api.mainnet-beta.solana.com now returns 403 to browser origins and publicnode returns null for these transactions, so verify (and the live checker fallback) now try a CORS-friendly public gateway with full history first

## v0.8.0 (2026-12-06)

- Fact of the day: a sentence from the latest run, rotating by UTC day, with "next fact" and "post on X"
- Copy as image for the funnel, the 30-day curve and the launchpad scoreboard, with source and run time under the chart
- DEX and launchpad logos in every table, the token list and the token popup
- Afterlaunch mark: spinning orbit in the header, favicon, footer and link preview card
- Loading skeleton, table row hover, mobile fix for long API paths

## v0.7.0 (2026-12-06)

- Launchpad scoreboard: share of new pools per DEX / launchpad and 1-in-N survival at 6-24h, day 7 and day 30
- `new_pools` now read with `include=dex`; the last 24 launch samples are kept in `docs/data/launch_mix.json`
- Embeddable live widget (`embed.html`) with copy-paste iframe code on the page

## v0.6.0 (2026-12-05)

- 30-day age curve (`docs/data/age_curve.json`, once a day): for each age 0-30 days, Solana pools that still hold $10K+ (`held`) and that also trade $1K+ a day (`active`), by DEX and launchpad
- Pools with a large reserve but no trading are reported apart instead of counted as alive
- Coingecko API / GeckoTerminal attribution next to the data, `.env.example`
- Renamed from Long Tail Radar to Afterlaunch; new home kaivorn.xyz/afterlaunch (the old URL redirects)
- "How it works" as an expandable list, plus a short questions section
- Live token checker: any Solana mint or pool address gets the 8 checks in the browser (GeckoTerminal public API + Solana RPC), shareable with `?t=<mint>`
- Share a check: "copy image" draws a 1200x675 card, "post on X" opens a prefilled post with the check link
- Fix: failed checks in the token popup showed no red mark (the close button style hid them)

## v0.5.0 (2026-12-05)

- Cohort survival broken down by launchpad and by UTC launch hour (`by_dex`, `by_hour` in each recheck)
- Daily post draft generated from the data in `reports/YYYY-MM-DD-post.txt`
- `verify.html`: hashes a daily snapshot in the browser and compares it with the memo read from Solana RPC
- Build log on the page

## v0.4.0 (2026-12-05)

- Live launch stream, connected funnel with drop-off rates, dark mode
- Token and check popups, sortable token table, survival countdown
- Link preview card regenerated daily by the Action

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
