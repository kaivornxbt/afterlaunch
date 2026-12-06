# Afterlaunch

[![tests](https://github.com/kaivornxbt/afterlaunch/actions/workflows/tests.yml/badge.svg)](https://github.com/kaivornxbt/afterlaunch/actions/workflows/tests.yml) [![radar](https://github.com/kaivornxbt/afterlaunch/actions/workflows/radar.yml/badge.svg)](https://github.com/kaivornxbt/afterlaunch/actions/workflows/radar.yml)

What happens to new Solana pools after launch: how many are still trading on day 1, 7 and 30, and do simple onchain checks predict which ones last?

Live page: https://kaivorn.xyz/afterlaunch/ (updates every hour)

Built for the **Long-Tail Solana Hackathon** by Coingecko API × Superteam, track: Analytics, Data & Media. Started from scratch during the hackathon: first commit on 2026-12-05, every change since is in the git history and [CHANGELOG.md](CHANGELOG.md).

On-chain data powered by [Coingecko API](https://www.coingecko.com/en/api?utm_source=afterlaunch&utm_medium=referral) and [GeckoTerminal](https://www.geckoterminal.com/?utm_source=afterlaunch&utm_medium=referral).

![Afterlaunch](docs/assets/screenshot.jpg)

| Check any token | 30 days, by launchpad | Verify on Solana |
|---|---|---|
| ![Live checker: 8 checks for any Solana mint, with a shareable card](docs/assets/shot-checker.jpg) | ![30-day curve: pools still trading at every age, by DEX and launchpad](docs/assets/shot-30d.jpg) | ![Verify page: the daily snapshot hashed in the browser and matched with the Solana memo](docs/assets/shot-verify.jpg) |

## What it does

Thousands of pools launch on Solana every hour. Most die within minutes. Some keep showing liquidity for a day, and that is where people start paying attention. Afterlaunch turns that slice into a funnel of plain numbers:

1. **Launch rate**: pools per hour from the newest 200 Solana launches; the 24h estimate averages the last 24 hourly runs.
2. **Day-one survivors**: Solana pools created 6 to 24 hours ago that still hold $10K+ liquidity.
3. **Pool type**: pools still on a launchpad bonding curve (Pump.fun, Meteora DBC, Raydium LaunchLab and similar) are counted apart, since their liquidity sits in the curve, not in a market anyone can exit through.
4. **Eight checks per AMM survivor token**:

| Check | Source |
|---|---|
| Mint authority revoked | Solana RPC (`getMultipleAccounts`, jsonParsed) |
| Freeze authority revoked | Solana RPC |
| 100+ holders | Coingecko token info |
| Top 10 holders own 3% to 50% | Coingecko token info |
| 50+ unique buyers in 24h | Coingecko pool data |
| 10+ unique sellers, at least 10% of buyers | Coingecko pool data |
| 24h volume is 5%+ of liquidity | Coingecko pool data |
| No risky Token-2022 extensions (transfer fee, transfer hook, permanent delegate, default-frozen, non-transferable, pausable, mint close authority) | Solana RPC |

5. **Survival cohorts**: the first run of each UTC day saves its survivors. For the next 7 days the radar rechecks which of them still hold $10K+, split by whether the token passed all checks on day 0. This answers the real question: do simple onchain checks predict which long-tail pools last?
6. **30-day age curve**: once a day, for every age from 0 to 30 days, how many pools still hold $10K+ and still trade $1K+ a day, by launchpad. Pools that keep a big reserve but never trade are counted apart, because many old pools look alive on liquidity alone.
7. **Check any token**: paste any Solana mint or pool address on the page and the same 8 checks run live in your browser, using the GeckoTerminal public API (by Coingecko) and a public Solana RPC node. No key, no server. Share a result with `kaivorn.xyz/afterlaunch/?t=<mint>`.
8. **Launchpad scoreboard**: for each DEX and launchpad, the share of new pools it creates and how many of them last: 1 in N still hold $10K+ after 6-24h, and 1 in N still trade on day 7 and day 30. Launch shares come from the newest-pools sample of the last 24 hourly runs.
9. **Embeddable widget**: `https://kaivorn.xyz/afterlaunch/embed.html` is a live card any writer can drop into a page with one iframe.
10. **Fact of the day**: one plain sentence built from the latest run, rotating every UTC day (for example "1 in 123 new Solana pools still holds $10K+ a day after launch"), with a button to post it on X.
11. **Copy any chart as an image**: the funnel, the 30-day curve and the launchpad scoreboard render to a PNG in the browser, with the source (Coingecko API + Solana RPC), the run time and the page address printed under the chart.
12. **Breakdowns**: survivors and pass rate per DEX or launchpad with DEX logos, dev wallet holdings, GT score.

The result is a JSON digest (`docs/data/latest.json`), an hourly history (`docs/data/history.json`) and a static page that reads them.

It is a risk filter, not a recommendation. Passing every check does not make a token safe, and failing one does not prove a scam. Not financial advice.

## How Coingecko API is used

Coingecko onchain data is the backbone: it decides which pools exist, which survived, who holds the token and whether the pool still trades. Endpoints:

- `GET /onchain/networks/solana/new_pools` (`include=dex`): launch rate and which DEX / launchpad each new pool came from
- `GET /onchain/pools/megafilter`: day-one survivors (`networks=solana`, `pool_created_hour_min=6`, `pool_created_hour_max=24`, `reserve_in_usd_min=10000`)
- `GET /onchain/networks/solana/tokens/{address}/info`: holder count and distribution, dev holding, launchpad status, GT score
- `GET /onchain/networks/solana/pools/multi/{addresses}`: daily cohort rechecks, 50 pools per call
- `GET /onchain/pools/megafilter` again, once a day, for the 30-day age curve: `pool_created_hour_min/max` in 24h steps back to 744h, `reserve_in_usd_min=10000`, with and without `h24_volume_usd_min=1000`

Five of the eight checks and every survival number come from Coingecko. The radar spends roughly 60 to 120 calls an hour, plus a once-a-day 30-day age curve.

## How it fits together

```mermaid
flowchart LR
  A[Coingecko new_pools] -->|launch rate| D[radar.py]
  B[Coingecko megafilter] -->|day-one survivors| D
  C[Coingecko token info] -->|holders, dev, GT score| D
  S[Solana RPC getMultipleAccounts] -->|mint and freeze authority| D
  M[Coingecko pools/multi] -->|cohort rechecks day 1-7| D
  D --> J[docs/data JSON + CSV]
  J -->|daily sha256| X[Solana Memo tx]
  J --> P[GitHub Pages dashboard]
  G[GitHub Action, hourly] --> D
```

## Open data

Everything the page shows is plain files, free to reuse:

| File | What |
|---|---|
| `docs/data/latest.json` | latest run: funnel, checks, per-token rows |
| `docs/data/history.json` / `history.csv` | one row per hourly run |
| `docs/data/cohorts_summary.json` | daily cohorts and their day 1-7 survival |
| `docs/data/daily/YYYY-MM-DD.json` / `.csv` | first snapshot of each day |
| `docs/data/age_curve.json` | once a day: pools still holding $10K+ and still trading at each age 0-30 days, by launchpad |
| `docs/data/launch_mix.json` | new pools per DEX / launchpad in the launch sample of each of the last 24 runs |
| `docs/data/onchain.json` | Solana Memo signatures for each daily snapshot |
| `reports/YYYY-MM-DD.md` | plain-language daily report |
| `reports/YYYY-MM-DD-post.txt` | draft X post with the day's numbers, reviewed by a human before posting |
| `docs/changelog.json` | build log shown on the page |

Field by field: [docs/SCHEMA.md](docs/SCHEMA.md).

## How Solana is used

Solana is both the subject and the audit trail: every pool tracked is a Solana pool, the token safety checks read Solana accounts directly, and each daily snapshot is anchored on Solana so anyone can check it was not edited.


Mint authority, freeze authority and Token-2022 extensions are read straight from the chain: one `getMultipleAccounts` call per 100 mints with `jsonParsed` encoding, which covers both SPL Token and Token-2022 mints.

**Onchain anchors.** Once a day `memo.py` writes the SHA-256 of that day's snapshot (`docs/data/daily/YYYY-MM-DD.json`) to Solana through the Memo program, signed by a small dedicated fee wallet, and logs the signature in `docs/data/onchain.json`. To verify a day:

```bash
curl -sO https://kaivorn.xyz/afterlaunch/data/daily/2026-12-06.json
sha256sum 2026-12-06.json   # compare with the memo in the tx listed in onchain.json
```

If the hashes match, the numbers were not edited after they were published.

Or let the page do it: [kaivorn.xyz/afterlaunch/verify.html](https://kaivorn.xyz/afterlaunch/verify.html) downloads the snapshot, hashes it in your browser, reads the memo from a public Solana RPC node and compares the two.

## Run it

Python 3.10+, standard library only.

```bash
# put your key in a local .env (gitignored), never in code
cp .env.example .env   # then fill in CG_PRO_API_KEY
python radar.py
python -m http.server -d docs 8000   # open http://localhost:8000
```

Optional: `SOLANA_RPC_URL` for your own RPC endpoint (defaults to public mainnet). For anchors: `pip install solders`, set `SOLANA_MEMO_KEY` (base58 secret of a fee wallet with a little SOL), run `python memo.py`.

## Tests

```bash
python -m unittest discover -s tests -v
```

Offline, no key needed: check logic, Token-2022 parsing, pool types, cohort bookkeeping. CI runs them plus `ruff` on every push.

## Hourly updates

`.github/workflows/radar.yml` runs the scan every hour and commits the new digest. Set `CG_PRO_API_KEY`, `SOLANA_MEMO_KEY` (and optionally `SOLANA_RPC_URL`) in **Settings → Secrets and variables → Actions**. GitHub Pages serves `/docs`.

## Limits

- Thresholds are heuristics, not a model; every one is listed above and in the data.
- Holder data comes from Coingecko (beta) and can lag for very new tokens.
- LP lock or burn status is not checked yet: each DEX stores LP differently.
- The public Solana RPC is rate limited; set `SOLANA_RPC_URL` for heavy use.

## License

MIT
