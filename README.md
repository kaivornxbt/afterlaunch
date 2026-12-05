# Long Tail Radar

How many new Solana pools survive their first day, and how many of the survivors pass basic onchain checks?

Live page: https://kaivornxbt.github.io/long-tail-radar/ (updates every hour)

Built for the **Long-Tail Solana Hackathon** by Coingecko API × Superteam, track: Analytics, Data & Media.

## What it does

Thousands of pools launch on Solana every hour. Most die within minutes. Some keep showing liquidity for a day, and that is where people start paying attention. Long Tail Radar turns that slice into a funnel of plain numbers:

1. **Launch rate**: pools per hour from the newest Solana launches, scaled to a 24h estimate.
2. **Day-one survivors**: Solana pools created 6 to 24 hours ago that still hold $10K+ liquidity.
3. **Seven checks per survivor token**:

| Check | Source |
|---|---|
| Mint authority revoked | Solana RPC (`getMultipleAccounts`, jsonParsed) |
| Freeze authority revoked | Solana RPC |
| 100+ holders | Coingecko token info |
| Top 10 holders own 3% to 50% | Coingecko token info |
| 50+ unique buyers in 24h | Coingecko pool data |
| 10+ unique sellers, at least 10% of buyers | Coingecko pool data |
| 24h volume is 5%+ of liquidity | Coingecko pool data |

The result is a JSON digest (`docs/data/latest.json`), an hourly history (`docs/data/history.json`) and a static page that reads them.

It is a risk filter, not a recommendation. Passing every check does not make a token safe, and failing one does not prove a scam. Not financial advice.

## Coingecko endpoints used

- `GET /onchain/networks/solana/new_pools`: launch rate
- `GET /onchain/pools/megafilter`: day-one survivors (`networks=solana`, `pool_created_hour_min=6`, `pool_created_hour_max=24`, `reserve_in_usd_min=10000`)
- `GET /onchain/networks/solana/tokens/{address}/info`: holder count and distribution

The Coingecko data drives every stage: which pools count as survivors, who holds the token, and whether the pool actually trades.

## Solana integration

Mint and freeze authority are read straight from the chain: one `getMultipleAccounts` call per 100 mints with `jsonParsed` encoding, which works for both SPL Token and Token-2022 mints.

## Run it

Python 3.10+, standard library only.

```bash
# put your key in a local .env (gitignored), never in code
echo "CG_PRO_API_KEY=your_key" > .env
python radar.py
python -m http.server -d docs 8000   # open http://localhost:8000
```

Optional: `SOLANA_RPC_URL` for your own RPC endpoint (defaults to public mainnet).

## Hourly updates

`.github/workflows/radar.yml` runs the scan every hour and commits the new digest. Set `CG_PRO_API_KEY` (and optionally `SOLANA_RPC_URL`) in **Settings → Secrets and variables → Actions**. GitHub Pages serves `/docs`.

## License

MIT
