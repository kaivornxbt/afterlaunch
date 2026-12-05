# Data schema

All files live in `docs/data/` and are served at `https://kaivorn.xyz/long-tail-radar/data/`. Times are UTC ISO 8601. Money is USD. Files are rewritten every hourly run unless noted.

## latest.json

One run.

| field | type | meaning |
|---|---|---|
| `generated_at` | string | run start time |
| `network` | string | always `solana` |
| `launch_rate_per_hour` | number | pools/hour measured over the newest 200 launches in this run |
| `launch_rate_avg_24h` | number | mean of the last 24 runs' rates (`launch_rate_runs` of them) |
| `est_launches_24h` | int | `launch_rate_avg_24h × 24` |
| `window_hours` | [int, int] | survivor age window, `[6, 24]` |
| `min_liquidity_usd` | int | survivor liquidity floor, `10000` |
| `survivor_pools` | int | megafilter pools in the window above the floor |
| `survivors_amm` / `survivors_bonding_curve` | int | split by pool type (unique tokens) |
| `tokens_checked` | int | unique tokens scored |
| `rpc_checked` | int | mints read from Solana RPC |
| `passed` | int | AMM tokens that pass every check |
| `median_holders`, `median_holders_amm` | number | median Coingecko holder count |
| `risky_extension_tokens` | int | tokens with at least one risky Token-2022 extension |
| `checks[]` | object | `{id, label, source, passed, failed}` counted over AMM tokens |
| `by_dex[]` | object | `{dex, pool_type, survivors, passed}` |
| `coingecko_calls`, `token_info_errors`, `run_seconds` | int | run health |
| `tokens[]` | object | one row per token, below |

### tokens[]

| field | meaning |
|---|---|
| `pool`, `token` | pool address and token mint |
| `symbol`, `name`, `dex`, `dex_id` | labels from Coingecko |
| `pool_type` | `amm` or `bonding_curve` |
| `age_h` | pool age at run time |
| `liquidity_usd`, `volume_24h_usd` | pool reserve and 24h volume |
| `buyers_24h`, `sellers_24h`, `buys_24h`, `sells_24h` | 24h activity |
| `holders`, `top10_pct`, `dev_holding_pct` | Coingecko token info |
| `graduated`, `on_coingecko`, `gt_score` | Coingecko token info |
| `mint_authority`, `freeze_authority` | from Solana RPC, `null` means revoked |
| `token_program` | SPL Token or Token-2022 program id |
| `risky_extensions[]` | e.g. `transfer_fee_50bps`, `transfer_hook`, `permanent_delegate` |
| `checks` | `{check_id: bool}` |
| `passed` | `pool_type == "amm"` and every check true |

### check ids

| id | rule | source |
|---|---|---|
| `mint_revoked` | mint authority is null | Solana RPC |
| `freeze_revoked` | freeze authority is null | Solana RPC |
| `holders` | 100+ holders | Coingecko |
| `top10` | top 10 holders own 3% to 50% | Coingecko |
| `buyers` | 50+ unique buyers in 24h | Coingecko |
| `sellers` | 10+ unique sellers and at least 10% of buyers | Coingecko |
| `turnover` | 24h volume at least 5% of liquidity | Coingecko |
| `token2022` | no transfer fee, transfer hook, permanent delegate, default-frozen, non-transferable, pausable or mint close authority | Solana RPC |

## history.json / history.csv

One row per run, last 30 days: `generated_at, launch_rate_per_hour, est_launches_24h, survivor_pools, survivors_amm, tokens_checked, passed, median_holders`.

## cohorts_summary.json

One entry per UTC day: `{date, size, size_passed, alive}`. `alive["N"]` is `{checked_at, all, passed, failed, bonding_curve}`: how many of that day's pools still held $10K+ N days later. `failed` counts AMM pools that failed at least one check. `by_dex` and `by_hour` map a launchpad name or a 4-hour UTC launch bucket (`"0"`, `"4"`, … `"20"`) to `[still_alive, cohort_size]`. `cohorts.json` holds the same plus the pool lists.

## daily/YYYY-MM-DD.json and .csv

The first `latest.json` of each UTC day, frozen, plus the token rows as CSV. Daily JSON files are never rewritten, which is what makes the onchain anchor meaningful.

## onchain.json

`[{date, file, sha256, memo, signature, slot, signer}]`. `sha256` is computed over the published file with LF line endings. The same hash is in the Memo of `signature` on Solana mainnet.
