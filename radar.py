#!/usr/bin/env python3
"""Long Tail Radar: how many new Solana pools survive their first day,
and how many of the survivors pass basic onchain checks.

Pipeline
  1. Launch rate     Coingecko new_pools: pools per hour from the newest launches
  2. Survivors       Coingecko megafilter: Solana pools created 6-24h ago that
                     still hold >= $10K liquidity
  3. Deep checks     per survivor token
                       Solana RPC (getMultipleAccounts, jsonParsed): mint and freeze authority
                       Coingecko token info: holder count, top-10 holder share
                       pool data: unique buyers/sellers, 24h volume vs liquidity
  4. Digest          docs/data/latest.json + history.json for the web page

Keys come from the environment or a local, gitignored .env (never commit them):
  CG_PRO_API_KEY   Coingecko paid plan key (megafilter needs Analyst or above)
  SOLANA_RPC_URL   optional, defaults to the public mainnet endpoint

Stdlib only. Usage: python radar.py [--max-pages 50] [--out docs/data]
"""
import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UA = "long-tail-radar/0.2"
CG = "https://pro-api.coingecko.com/api/v3/onchain"
QUOTES = {
    "So11111111111111111111111111111111111111112",   # wSOL
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
}

AGE_MIN_H, AGE_MAX_H = 6, 24
MIN_LIQ_USD = 10_000
MIN_HOLDERS = 100
MAX_TOP10_PCT = 50.0
MIN_TOP10_PCT = 3.0   # below this a day-old token's holders look airdrop-farmed
MIN_SELL_RATIO = 0.10  # unique sellers / unique buyers
MIN_BUYERS_24H = 50
MIN_SELLERS_24H = 10
MIN_TURNOVER = 0.05  # 24h volume / liquidity

CHECKS = [
    ("mint_revoked", "Mint authority revoked", "Solana RPC"),
    ("freeze_revoked", "Freeze authority revoked", "Solana RPC"),
    ("holders", f"{MIN_HOLDERS}+ holders", "Coingecko token info"),
    ("top10", f"Top 10 holders own {MIN_TOP10_PCT:.0f}-{MAX_TOP10_PCT:.0f}%", "Coingecko token info"),
    ("buyers", f"{MIN_BUYERS_24H}+ unique buyers in 24h", "Coingecko pool data"),
    ("sellers", f"{MIN_SELLERS_24H}+ unique sellers, at least {MIN_SELL_RATIO:.0%} of buyers", "Coingecko pool data"),
    ("turnover", f"24h volume is {MIN_TURNOVER:.0%}+ of liquidity", "Coingecko pool data"),
]


def load_dotenv():
    """Read KEY=VALUE lines from a local .env without printing them."""
    path = os.path.join(HERE, ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip() and not os.environ.get(k.strip()):
                    os.environ[k.strip()] = v.strip().strip('"').strip("'")


def http_json(url, headers=None, body=None, tries=4):
    data = json.dumps(body).encode() if body is not None else None
    h = {"accept": "application/json", "user-agent": UA}
    if data is not None:
        h["content-type"] = "application/json"
    h.update(headers or {})
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=h)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < tries - 1:
                time.sleep(4 * (attempt + 1))
                continue
            raise
        except urllib.error.URLError:
            if attempt < tries - 1:
                time.sleep(3)
                continue
            raise


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_time(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


class Coingecko:
    def __init__(self, key, pause=0.13):
        self.h = {"x-cg-pro-api-key": key}
        self.pause = pause
        self.calls = 0

    def get(self, path):
        self.calls += 1
        d = http_json(CG + path, self.h)
        time.sleep(self.pause)
        return d


def launch_rate(cg, pages=5):
    """Pools per hour, measured over the newest launches on Solana."""
    times = []
    for p in range(1, pages + 1):
        d = cg.get(f"/networks/solana/new_pools?page={p}")
        times += [parse_time(x["attributes"].get("pool_created_at")) for x in d.get("data", [])]
    times = [t for t in times if t]
    if len(times) < 2:
        return None, len(times)
    span_h = (max(times) - min(times)).total_seconds() / 3600
    return (len(times) / span_h if span_h > 0 else None), len(times)


def survivors(cg, max_pages):
    pools, meta, pages = [], {}, 0
    q = (f"/pools/megafilter?networks=solana&pool_created_hour_min={AGE_MIN_H}"
         f"&pool_created_hour_max={AGE_MAX_H}&reserve_in_usd_min={MIN_LIQ_USD}"
         f"&sort=reserve_in_usd_desc&include=base_token,quote_token,dex")
    for p in range(1, max_pages + 1):
        d = cg.get(q + f"&page={p}")
        pages = p
        for inc in d.get("included", []):
            meta[inc["id"]] = inc.get("attributes", {})
        batch = d.get("data", [])
        pools += batch
        if len(batch) < 20:
            break
    return pools, meta, pages == max_pages


def pick_token(pool, meta):
    rel = pool.get("relationships", {})
    for side in ("base_token", "quote_token"):
        tid = rel.get(side, {}).get("data", {}).get("id", "")
        addr = tid.split("_", 1)[-1]
        if addr and addr not in QUOTES:
            return addr, meta.get(tid, {})
    return None, {}


def rpc_mints(addresses, rpc):
    out = {}
    for i in range(0, len(addresses), 100):
        chunk = addresses[i:i + 100]
        r = http_json(rpc, body={"jsonrpc": "2.0", "id": 1, "method": "getMultipleAccounts",
                                 "params": [chunk, {"encoding": "jsonParsed"}]})
        for addr, acc in zip(chunk, (r.get("result") or {}).get("value") or []):
            info = None
            if isinstance(acc, dict):
                info = ((acc.get("data") or {}).get("parsed") or {}).get("info") if isinstance(acc.get("data"), dict) else None
            out[addr] = None if not isinstance(info, dict) else {
                "program": acc.get("owner"),
                "mint_authority": info.get("mintAuthority"),
                "freeze_authority": info.get("freezeAuthority"),
            }
        time.sleep(0.5)
    return out


def evaluate(pool, addr, tmeta, dex, mint, info, now):
    a = pool["attributes"]
    tx = (a.get("transactions") or {}).get("h24") or {}
    liq = num(a.get("reserve_in_usd")) or 0
    vol = num((a.get("volume_usd") or {}).get("h24")) or 0
    created = parse_time(a.get("pool_created_at"))
    holders = info.get("holders") or {}
    top10 = num((holders.get("distribution_percentage") or {}).get("top_10"))
    hcount = holders.get("count")
    c = {
        "mint_revoked": mint is not None and mint["mint_authority"] is None,
        "freeze_revoked": mint is not None and mint["freeze_authority"] is None,
        "holders": hcount is not None and hcount >= MIN_HOLDERS,
        "top10": top10 is not None and MIN_TOP10_PCT <= top10 <= MAX_TOP10_PCT,
        "buyers": (tx.get("buyers") or 0) >= MIN_BUYERS_24H,
        "sellers": (tx.get("sellers") or 0) >= max(MIN_SELLERS_24H, MIN_SELL_RATIO * (tx.get("buyers") or 0)),
        "turnover": liq > 0 and vol / liq >= MIN_TURNOVER,
    }
    return {
        "pool": a.get("address"),
        "name": a.get("name"),
        "token": addr,
        "symbol": tmeta.get("symbol"),
        "dex": dex,
        "age_h": round((now - created).total_seconds() / 3600, 1) if created else None,
        "liquidity_usd": round(liq),
        "volume_24h_usd": round(vol),
        "buyers_24h": tx.get("buyers"),
        "sellers_24h": tx.get("sellers"),
        "holders": hcount,
        "sells_24h": tx.get("sells"),
        "buys_24h": tx.get("buys"),
        "top10_pct": top10,
        "gt_score": None if num(info.get("gt_score")) is None else round(num(info.get("gt_score")), 1),
        "mint_authority": None if mint is None else mint["mint_authority"],
        "freeze_authority": None if mint is None else mint["freeze_authority"],
        "rpc_ok": mint is not None,
        "checks": c,
        "passed": all(c.values()),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-pages", type=int, default=50, help="megafilter pages, 20 pools each")
    ap.add_argument("--out", default=os.path.join(HERE, "docs", "data"))
    args = ap.parse_args()

    load_dotenv()
    key = os.environ.get("CG_PRO_API_KEY", "").strip()
    if not key:
        sys.exit("CG_PRO_API_KEY is not set (env or .env)")
    cg = Coingecko(key)
    rpc = os.environ.get("SOLANA_RPC_URL") or "https://api.mainnet-beta.solana.com"
    now = dt.datetime.now(dt.timezone.utc)

    rate, sample = launch_rate(cg)
    pools, meta, capped = survivors(cg, args.max_pages)
    print(f"launch rate {rate and round(rate)} pools/h (sample {sample}); survivors {len(pools)}"
          f"{' (capped)' if capped else ''}", file=sys.stderr)

    seen, picked = set(), []
    for p in pools:
        addr, tmeta = pick_token(p, meta)
        if not addr or addr in seen:
            continue
        seen.add(addr)
        dex_id = p.get("relationships", {}).get("dex", {}).get("data", {}).get("id", "")
        picked.append((p, addr, tmeta, (meta.get(dex_id) or {}).get("name") or dex_id))

    mints = rpc_mints([x[1] for x in picked], rpc)
    rows = []
    for i, (p, addr, tmeta, dex) in enumerate(picked, 1):
        try:
            info = cg.get(f"/networks/solana/tokens/{addr}/info").get("data", {}).get("attributes", {})
        except urllib.error.HTTPError:
            info = {}
        rows.append(evaluate(p, addr, tmeta, dex, mints.get(addr), info, now))
        if i % 50 == 0:
            print(f"  checked {i}/{len(picked)}", file=sys.stderr)

    fails = {k: sum(1 for r in rows if not r["checks"][k]) for k, *_ in CHECKS}
    passed = sum(r["passed"] for r in rows)
    digest = {
        "generated_at": now.isoformat(timespec="seconds"),
        "network": "solana",
        "launch_rate_per_hour": None if rate is None else round(rate, 1),
        "launch_rate_sample": sample,
        "est_launches_24h": None if rate is None else round(rate * 24),
        "window_hours": [AGE_MIN_H, AGE_MAX_H],
        "min_liquidity_usd": MIN_LIQ_USD,
        "survivor_pools": len(pools),
        "survivors_capped": capped,
        "tokens_checked": len(rows),
        "rpc_checked": sum(r["rpc_ok"] for r in rows),
        "passed": passed,
        "median_holders": sorted(r["holders"] for r in rows if r["holders"] is not None)[len([r for r in rows if r["holders"] is not None]) // 2] if rows else None,
        "checks": [{"id": k, "label": lbl, "source": src, "failed": fails[k],
                    "passed": len(rows) - fails[k]} for k, lbl, src in CHECKS],
        "coingecko_calls": cg.calls,
        "tokens": sorted(rows, key=lambda r: (-sum(r["checks"].values()), -r["volume_24h_usd"])),
    }

    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(digest, f, indent=1)

    hist_path = os.path.join(args.out, "history.json")
    try:
        with open(hist_path, encoding="utf-8") as f:
            hist = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        hist = []
    hist = [h for h in hist if "survivor_pools" in h]
    hist.append({k: digest[k] for k in ("generated_at", "launch_rate_per_hour", "est_launches_24h",
                                        "survivor_pools", "tokens_checked", "passed")})
    with open(hist_path, "w", encoding="utf-8") as f:
        json.dump(hist[-24 * 30:], f, indent=1)

    print(f"checked {len(rows)} tokens, passed all checks: {passed}, coingecko calls: {cg.calls}",
          file=sys.stderr)
    for k, lbl, _ in CHECKS:
        print(f"  failed {fails[k]:>4}  {lbl}", file=sys.stderr)


if __name__ == "__main__":
    main()
