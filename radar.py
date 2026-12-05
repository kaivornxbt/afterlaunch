#!/usr/bin/env python3
"""Afterlaunch: how many new Solana pools survive their first day,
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
UA = "afterlaunch/0.7"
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
COHORT_DAYS = 7      # follow each daily cohort of survivors for a week

# launchpad bonding curves: their "liquidity" sits in the curve, not in a tradable AMM pool
BONDING_CURVE_DEXES = {"pump-fun", "meteora-dbc", "raydium-launchlab", "bags-fm", "moonshot",
                       "boop-fun", "believe", "letsbonk", "heaven", "jupiter-studio"}

# Token-2022 extensions that let an authority tax, block, seize or run code on transfers
RISKY_EXTENSIONS = "transfer fee, transfer hook, permanent delegate, default-frozen, non-transferable, pausable, mint close authority"

CHECKS = [
    ("mint_revoked", "Mint authority revoked", "Solana RPC"),
    ("freeze_revoked", "Freeze authority revoked", "Solana RPC"),
    ("holders", f"{MIN_HOLDERS}+ holders", "Coingecko token info"),
    ("top10", f"Top 10 holders own {MIN_TOP10_PCT:.0f}-{MAX_TOP10_PCT:.0f}%", "Coingecko token info"),
    ("buyers", f"{MIN_BUYERS_24H}+ unique buyers in 24h", "Coingecko pool data"),
    ("sellers", f"{MIN_SELLERS_24H}+ unique sellers, at least {MIN_SELL_RATIO:.0%} of buyers", "Coingecko pool data"),
    ("turnover", f"24h volume is {MIN_TURNOVER:.0%}+ of liquidity", "Coingecko pool data"),
    ("token2022", "No risky Token-2022 extensions", "Solana RPC"),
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


CURVE_NAMES = {"Pump.fun", "Meteora DBC", "Raydium Launchlab"}  # display names of bonding-curve DEXes, extended at runtime


def launch_rate(cg, pages=10):
    """Pools per hour over the newest Solana launches, plus how many of them each DEX / launchpad created."""
    times, mix = [], {}
    for p in range(1, pages + 1):
        d = cg.get(f"/networks/solana/new_pools?page={p}&include=dex")
        names = {inc["id"]: (inc.get("attributes") or {}).get("name") for inc in d.get("included", [])}
        for x in d.get("data", []):
            times.append(parse_time(x["attributes"].get("pool_created_at")))
            dex_id = x.get("relationships", {}).get("dex", {}).get("data", {}).get("id", "")
            name = names.get(dex_id) or dex_id or "unknown"
            mix[name] = mix.get(name, 0) + 1
            if dex_id in BONDING_CURVE_DEXES:
                CURVE_NAMES.add(name)
    times = [t for t in times if t]
    if len(times) < 2:
        return None, len(times), mix
    span_h = (max(times) - min(times)).total_seconds() / 3600
    return (len(times) / span_h if span_h > 0 else None), len(times), mix


def scoreboard(mix_runs, est_24h, by_dex_rows, curve, min_sampled=30):
    """Survival rate per DEX / launchpad: survivors divided by the pools that DEX creates.

    Launch counts come from the newest-pools sample of each hourly run (last 24 runs pooled), scaled
    to the 24h launch estimate. Day-one survivors are pools 6-24h old (an 18h window) holding $10K+,
    so they are compared with 18 hours of launches. Day 7 and day 30 use the daily age curve
    (pools still holding $10K+ and trading $1K+), averaged over days 5-9 and 26-30 to damp noise.
    A DEX needs min_sampled pools in the launch sample before it gets a row: below that the rate is noise.
    """
    total, counts = 0, {}
    for run in mix_runs:
        for name, n in (run.get("mix") or {}).items():
            counts[name] = counts.get(name, 0) + n
            total += n
    if not total or not est_24h:
        return {"runs": len(mix_runs), "sample_pools": total, "rows": []}
    surv = {r["dex"]: r for r in by_dex_rows}
    days = {d["day"]: d.get("active_by_dex") or {} for d in (curve or {}).get("days", []) if d.get("active") is not None}

    def active(name, lo, hi):
        got = [days[d].get(name, 0) for d in range(lo, hi + 1) if d in days]
        return sum(got) / len(got) if got else None

    rows = []
    for name, sampled in counts.items():
        if sampled < min_sampled:
            continue
        share = sampled / total
        r = surv.get(name, {})
        per_day = est_24h * share
        d7, d30 = active(name, 5, 9), active(name, 26, 30)
        rows.append({
            "dex": name,
            "pool_type": r.get("pool_type") or ("bonding_curve" if name in CURVE_NAMES else "amm"),
            "sampled": sampled,
            "share": round(share, 4),
            "pools_per_day": round(per_day),
            "day1_survivors": r.get("survivors", 0),
            "day1_rate": None if per_day < 1 else round(r.get("survivors", 0) / (per_day * 18 / 24), 5),
            "day7_active": None if d7 is None else round(d7, 1),
            "day7_rate": None if d7 is None or per_day < 1 else round(d7 / per_day, 5),
            "day30_active": None if d30 is None else round(d30, 1),
            "day30_rate": None if d30 is None or per_day < 1 else round(d30 / per_day, 5),
        })
    rows.sort(key=lambda x: -x["pools_per_day"])
    return {"runs": len(mix_runs), "sample_pools": total, "rows": rows}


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


CURVE_DAYS = 30
ACTIVE_VOL_USD = 1_000  # a pool counts as active if it also traded this much in the last 24h


def _count_window(cg, lo, hi, extra="", max_pages=60):
    q = (f"/pools/megafilter?networks=solana&pool_created_hour_min={lo}&pool_created_hour_max={hi}"
         f"&reserve_in_usd_min={MIN_LIQ_USD}{extra}&sort=reserve_in_usd_desc&include=dex")
    n, dexes, curve = 0, {}, 0
    for p in range(1, max_pages + 1):
        r = cg.get(q + f"&page={p}")
        meta = {inc["id"]: inc.get("attributes", {}) for inc in r.get("included", [])}
        batch = r.get("data", [])
        for pool in batch:
            dex_id = pool.get("relationships", {}).get("dex", {}).get("data", {}).get("id", "")
            name = (meta.get(dex_id) or {}).get("name") or dex_id or "unknown"
            dexes[name] = dexes.get(name, 0) + 1
            curve += dex_id in BONDING_CURVE_DEXES
        n += len(batch)
        if len(batch) < 20:
            return n, dexes, curve, False
    return n, dexes, curve, True


def age_curve(cg, days=CURVE_DAYS):
    """Pools still holding MIN_LIQ_USD+ at each age, day 0..days, from megafilter by creation time.

    `held` counts pools with the liquidity floor only; `active` also requires ACTIVE_VOL_USD+ of
    24h volume, because many old pools keep a large reserve that nobody trades. Day 0 is the
    6-24h window the funnel uses (18 hours wide), every other day a full 24 hours. Read across
    ages this is a survival curve available on day one; it assumes launch volume was roughly
    steady over the month, and the page says so.
    """
    out = []
    for d in range(0, days + 1):
        lo, hi = (AGE_MIN_H, AGE_MAX_H) if d == 0 else (24 * d, 24 * (d + 1))
        held, _, _, cap1 = _count_window(cg, lo, hi)
        active, dexes, curve, cap2 = _count_window(cg, lo, hi, f"&h24_volume_usd_min={ACTIVE_VOL_USD}")
        out.append({"day": d, "window_hours": hi - lo, "held": held, "active": active,
                    "active_bonding_curve": curve, "capped": cap1 or cap2,
                    "active_by_dex": dict(sorted(dexes.items(), key=lambda x: -x[1]))})
    return out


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
        for addr, acc in zip(chunk, (r.get("result") or {}).get("value") or [], strict=False):
            info = None
            if isinstance(acc, dict):
                info = ((acc.get("data") or {}).get("parsed") or {}).get("info") if isinstance(acc.get("data"), dict) else None
            out[addr] = None if not isinstance(info, dict) else {
                "program": acc.get("owner"),
                "mint_authority": info.get("mintAuthority"),
                "freeze_authority": info.get("freezeAuthority"),
                "extensions": info.get("extensions") or [],
            }
        time.sleep(0.5)
    return out


def risky_extensions(exts):
    """Names of Token-2022 extensions that give someone power over holders' transfers."""
    out = []
    for e in exts or []:
        name, st = e.get("extension"), e.get("state") or {}
        if name == "transferFeeConfig":
            bps = max((st.get("newerTransferFee") or {}).get("transferFeeBasisPoints") or 0,
                      (st.get("olderTransferFee") or {}).get("transferFeeBasisPoints") or 0)
            if bps > 0 or st.get("transferFeeConfigAuthority"):
                out.append(f"transfer_fee_{bps}bps")
        elif name == "transferHook" and st.get("programId"):
            out.append("transfer_hook")
        elif name == "permanentDelegate" and st.get("delegate"):
            out.append("permanent_delegate")
        elif name == "defaultAccountState" and st.get("accountState") == "frozen":
            out.append("default_frozen")
        elif name == "nonTransferable":
            out.append("non_transferable")
        elif name == "pausableConfig" and st.get("authority"):
            out.append("pausable")
        elif name == "mintCloseAuthority" and st.get("closeAuthority"):
            out.append("mint_close_authority")
    return out


def pool_type(dex_id, info):
    launch = info.get("launchpad_details") or {}
    if (dex_id or "") in BONDING_CURVE_DEXES or (launch and launch.get("completed") is False):
        return "bonding_curve"
    return "amm"


def evaluate(pool, addr, tmeta, dex, mint, info, now, dex_id=""):
    a = pool["attributes"]
    tx = (a.get("transactions") or {}).get("h24") or {}
    liq = num(a.get("reserve_in_usd")) or 0
    vol = num((a.get("volume_usd") or {}).get("h24")) or 0
    created = parse_time(a.get("pool_created_at"))
    holders = info.get("holders") or {}
    top10 = num((holders.get("distribution_percentage") or {}).get("top_10"))
    hcount = holders.get("count")
    launch = info.get("launchpad_details") or {}
    c = {
        "mint_revoked": mint is not None and mint["mint_authority"] is None,
        "freeze_revoked": mint is not None and mint["freeze_authority"] is None,
        "holders": hcount is not None and hcount >= MIN_HOLDERS,
        "top10": top10 is not None and MIN_TOP10_PCT <= top10 <= MAX_TOP10_PCT,
        "buyers": (tx.get("buyers") or 0) >= MIN_BUYERS_24H,
        "sellers": (tx.get("sellers") or 0) >= max(MIN_SELLERS_24H, MIN_SELL_RATIO * (tx.get("buyers") or 0)),
        "turnover": liq > 0 and vol / liq >= MIN_TURNOVER,
        "token2022": mint is not None and not risky_extensions(mint.get("extensions")),
    }
    ptype = pool_type(dex_id, info)
    gt = num(info.get("gt_score"))
    return {
        "pool": a.get("address"),
        "name": a.get("name"),
        "token": addr,
        "symbol": tmeta.get("symbol"),
        "dex": dex,
        "dex_id": dex_id,
        "pool_type": ptype,
        "age_h": round((now - created).total_seconds() / 3600, 1) if created else None,
        "liquidity_usd": round(liq),
        "volume_24h_usd": round(vol),
        "buyers_24h": tx.get("buyers"),
        "sellers_24h": tx.get("sellers"),
        "buys_24h": tx.get("buys"),
        "sells_24h": tx.get("sells"),
        "holders": hcount,
        "top10_pct": top10,
        "dev_holding_pct": num(info.get("developer_holding_percentage")),
        "graduated": bool(launch.get("completed")) if launch else None,
        "on_coingecko": bool(info.get("coingecko_coin_id")),
        "gt_score": None if gt is None else round(gt, 1),
        "mint_authority": None if mint is None else mint["mint_authority"],
        "freeze_authority": None if mint is None else mint["freeze_authority"],
        "token_program": None if mint is None else mint.get("program"),
        "risky_extensions": [] if mint is None else risky_extensions(mint.get("extensions")),
        "rpc_ok": mint is not None,
        "checks": c,
        "passed": ptype == "amm" and all(c.values()),
    }


def median(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2


def by_dex(rows):
    out = {}
    for r in rows:
        d = out.setdefault(r["dex"] or "unknown", {"dex": r["dex"] or "unknown", "pool_type": r.get("pool_type", "amm"),
                                                   "survivors": 0, "passed": 0})
        d["survivors"] += 1
        d["passed"] += r["passed"]
    return sorted(out.values(), key=lambda d: -d["survivors"])


def alive_pools(cg, addresses):
    """Pool addresses that still hold MIN_LIQ_USD+ liquidity (Coingecko pools/multi, 50 per call)."""
    alive = set()
    for i in range(0, len(addresses), 50):
        chunk = addresses[i:i + 50]
        try:
            d = cg.get("/networks/solana/pools/multi/" + ",".join(chunk))
        except urllib.error.HTTPError:
            continue
        for p in d.get("data", []):
            a = p.get("attributes", {})
            if (num(a.get("reserve_in_usd")) or 0) >= MIN_LIQ_USD:
                alive.add(a.get("address"))
    return alive


def launch_bucket(now, age_h, width=4):
    """UTC launch hour of a pool, rounded down to a `width`-hour bucket (0, 4, 8, ...)."""
    if age_h is None:
        return None
    return (now - dt.timedelta(hours=age_h)).hour // width * width


def survival_groups(pools, alive, key):
    """{group: [still_alive, cohort_size]} for pools that carry `key`."""
    out = {}
    for p in pools:
        k = p.get(key)
        if k is None:
            continue
        a = out.setdefault(str(k), [0, 0])
        a[1] += 1
        a[0] += p["pool"] in alive
    return out


def update_cohorts(cohorts, rows, now, check_alive):
    """Daily survivor cohorts.

    The first run of each UTC day saves that run's survivors as a cohort.
    On day 1..COHORT_DAYS after a cohort was saved, the first run of the day
    rechecks which of its pools still hold MIN_LIQ_USD+, split by whether the
    token passed all checks on day 0. Returns (cohorts, created_today).
    """
    today = now.date()
    created = False
    if not any(c["date"] == today.isoformat() for c in cohorts):
        cohorts.append({
            "date": today.isoformat(),
            "saved_at": now.isoformat(timespec="seconds"),
            "size": len(rows),
            "size_passed": sum(r["passed"] for r in rows),
            "size_amm": sum(r.get("pool_type", "amm") == "amm" for r in rows),
            "pools": [{"pool": r["pool"], "passed": r["passed"], "amm": r.get("pool_type", "amm") == "amm",
                       "dex": r.get("dex"), "hour": launch_bucket(now, r.get("age_h"))}
                      for r in rows if r["pool"]],
            "alive": {},
        })
        created = True
    for c in cohorts:
        age = (today - dt.date.fromisoformat(c["date"])).days
        if not 1 <= age <= COHORT_DAYS or str(age) in c["alive"]:
            continue
        alive = check_alive([p["pool"] for p in c["pools"]])
        c["alive"][str(age)] = {
            "checked_at": now.isoformat(timespec="seconds"),
            "all": sum(p["pool"] in alive for p in c["pools"]),
            "passed": sum(p["pool"] in alive for p in c["pools"] if p["passed"]),
            "failed": sum(p["pool"] in alive for p in c["pools"] if not p["passed"] and p.get("amm", True)),
            "bonding_curve": sum(p["pool"] in alive for p in c["pools"] if not p.get("amm", True)),
            "by_dex": survival_groups(c["pools"], alive, "dex"),
            "by_hour": survival_groups(c["pools"], alive, "hour"),
        }
    return cohorts[-30:], created


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path, obj, indent=1):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, indent=indent)


def write_csv(path, rows, cols):
    import csv
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            w.writerow([r.get(c) for c in cols])


def write_report(path, d, cohorts, hist):
    """Plain-language daily report, committed to reports/ next to the data."""
    day = d["generated_at"][:10]
    prev = [h for h in hist if h["generated_at"][:10] < day]
    prev = prev[-1] if prev else None

    def delta(k):
        if not prev or prev.get(k) in (None, 0) or d.get(k) is None:
            return ""
        ch = 100 * (d[k] - prev[k]) / prev[k]
        return f" ({ch:+.0f}% vs {prev['generated_at'][:10]})"

    amm = d["survivors_amm"]
    lines = [
        f"# Afterlaunch, {day}",
        "",
        f"Snapshot taken {d['generated_at']} UTC. Live page: https://kaivorn.xyz/afterlaunch/",
        "",
        "## Funnel",
        "",
        f"- ~{d['est_launches_24h']:,} new Solana pools in 24h (avg {d['launch_rate_avg_24h']:,.0f}/hour over {d['launch_rate_runs']} runs){delta('est_launches_24h')}",
        f"- {d['survivor_pools']:,} pools created {d['window_hours'][0]}-{d['window_hours'][1]}h earlier still hold ${d['min_liquidity_usd']:,}+{delta('survivor_pools')}",
        f"- {amm:,} of them trade in AMM pools, {d['survivors_bonding_curve']:,} still sit on launchpad bonding curves",
        f"- {d['passed']:,} pass all {len(d['checks'])} checks ({100 * d['passed'] / amm if amm else 0:.1f}% of AMM survivors){delta('passed')}",
        f"- median holders: {d['median_holders']:g} across all survivors, {d['median_holders_amm']:g} in AMM pools",
        "",
        "## Checks (AMM survivors)",
        "",
        "| check | pass | source |",
        "|---|---|---|",
    ]
    lines += [f"| {c['label']} | {c['passed']:,} / {amm:,} | {c['source']} |" for c in d["checks"]]
    measured = [c for c in cohorts if c.get("alive")]
    if measured:
        lines += ["", "## Survival cohorts", "", "| cohort | day | passed alive | failed alive |", "|---|---|---|---|"]
        for c in measured[-7:]:
            failed_n = c.get("size_amm", c["size"]) - c["size_passed"]
            for day_n, a in sorted(c["alive"].items(), key=lambda x: int(x[0])):
                pa = 100 * a["passed"] / c["size_passed"] if c["size_passed"] else 0
                fa = 100 * a["failed"] / failed_n if failed_n else 0
                lines.append(f"| {c['date']} | {day_n} | {pa:.0f}% | {fa:.0f}% |")
    lines += ["", "Anchored on Solana: see `docs/data/onchain.json` once the day's memo lands.",
              "", "Risk filter, not a recommendation. Not financial advice.", ""]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))


CLOSERS = [
    "Launching is free. Staying is not",
    "Most of Solana's long tail is one day long",
    "The curve is crowded. The exit door is not",
    "A week of survival is the one metric nobody can fake",
    "Same chain, same day, very different outcomes",
    "Liquidity is easy to fake. Holders are harder",
    "Day one is the real filter",
]


def write_post(path, d, cohorts):
    """Draft X post with the day's numbers, in Kaivorn's format. A human reviews it before posting."""
    day = d["generated_at"][:10]
    amm, nchecks = d["survivors_amm"], len(d["checks"])
    fails = {c["id"]: c["failed"] for c in d["checks"]}
    lines = [f"About {round(d['est_launches_24h'], -3):,} new Solana pools launched in the last 24 hours. "
             f"Of the ones created 6 to 24h earlier, {d['survivor_pools']:,} still hold ${d['min_liquidity_usd']:,}+. "
             f"{d['passed']:,} pass all {nchecks} checks.", ""]
    measured = [c for c in cohorts if c.get("alive") and c["date"] < day]
    if measured:
        c = measured[-1]
        n, a = max(((int(k), v) for k, v in c["alive"].items()), key=lambda x: x[0])
        failed_n = c.get("size_amm", c["size"]) - c["size_passed"]
        pa = 100 * a["passed"] / c["size_passed"] if c["size_passed"] else 0
        fa = 100 * a["failed"] / failed_n if failed_n else 0
        lines += [f"The {c['date']} survivors, {n} day{'s' if n > 1 else ''} later: {100 * a['all'] / c['size']:.0f}% still hold $10K+. "
                  f"Passed every check on day 0: {pa:.0f}% alive. Failed at least one: {fa:.0f}%.", ""]
    lines += [
        "Today's run:",
        f"→ {amm:,} trade in AMM pools, {d['survivors_bonding_curve']:,} still sit on launchpad bonding curves",
        f"→ median holder count across survivors: {d['median_holders']:g}",
        f"→ {fails.get('freeze_revoked', 0):,} AMM tokens still have a live freeze authority",
        f"→ {d.get('risky_extension_tokens', 0):,} carry risky Token-2022 extensions",
        "→ the daily snapshot's hash goes onchain with a Solana Memo",
        "",
        "Data: @coingecko_api onchain endpoints + Solana RPC. Live: kaivorn.xyz/afterlaunch",
        "",
        CLOSERS[dt.date.fromisoformat(day).toordinal() % len(CLOSERS)],
        "",
    ]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))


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
    t0 = time.time()

    rate, sample, mix = launch_rate(cg)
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
        picked.append((p, addr, tmeta, (meta.get(dex_id) or {}).get("name") or dex_id, dex_id))

    mints = rpc_mints([x[1] for x in picked], rpc)
    rows = []
    errors = 0
    for i, (p, addr, tmeta, dex, dex_id) in enumerate(picked, 1):
        try:
            info = cg.get(f"/networks/solana/tokens/{addr}/info").get("data", {}).get("attributes", {})
        except urllib.error.HTTPError:
            info = {}
            errors += 1
        rows.append(evaluate(p, addr, tmeta, dex, mints.get(addr), info, now, dex_id))
        if i % 100 == 0:
            print(f"  checked {i}/{len(picked)}", file=sys.stderr)

    out = args.out
    mix_runs = read_json(os.path.join(out, "launch_mix.json"), [])[-23:]
    if mix:
        mix_runs.append({"generated_at": now.isoformat(timespec="seconds"), "mix": mix})
    write_json(os.path.join(out, "launch_mix.json"), mix_runs)
    hist = [h for h in read_json(os.path.join(out, "history.json"), []) if "survivor_pools" in h]
    rates = [h["launch_rate_per_hour"] for h in hist[-23:] if h.get("launch_rate_per_hour")]
    if rate:
        rates.append(rate)
    avg_rate = sum(rates) / len(rates) if rates else None

    cohorts, new_day = update_cohorts(read_json(os.path.join(out, "cohorts.json"), []), rows, now,
                                      lambda addrs: alive_pools(cg, addrs))

    amm = [r for r in rows if r["pool_type"] == "amm"]
    fails = {k: sum(1 for r in amm if not r["checks"][k]) for k, *_ in CHECKS}
    passed = sum(r["passed"] for r in rows)
    digest = {
        "generated_at": now.isoformat(timespec="seconds"),
        "network": "solana",
        "launch_rate_per_hour": None if rate is None else round(rate, 1),
        "launch_rate_sample": sample,
        "launch_rate_avg_24h": None if avg_rate is None else round(avg_rate, 1),
        "launch_rate_runs": len(rates),
        "est_launches_24h": None if avg_rate is None else round(avg_rate * 24),
        "window_hours": [AGE_MIN_H, AGE_MAX_H],
        "min_liquidity_usd": MIN_LIQ_USD,
        "survivor_pools": len(pools),
        "survivors_capped": capped,
        "tokens_checked": len(rows),
        "rpc_checked": sum(r["rpc_ok"] for r in rows),
        "passed": passed,
        "median_holders": median(r["holders"] for r in rows),
        "survivors_amm": len(amm),
        "survivors_bonding_curve": len(rows) - len(amm),
        "median_holders_amm": median(r["holders"] for r in amm),
        "risky_extension_tokens": sum(1 for r in rows if r["risky_extensions"]),
        "graduated_share": None if not rows else round(sum(1 for r in rows if r["graduated"]) / len(rows), 3),
        "checks": [{"id": k, "label": lbl, "source": src, "failed": fails[k],
                    "passed": len(amm) - fails[k]} for k, lbl, src in CHECKS],
        "checks_scope": "AMM pools only (bonding-curve pools are counted separately)",
        "by_dex": by_dex(rows),
        "launchpads": scoreboard(mix_runs, None if avg_rate is None else avg_rate * 24, by_dex(rows),
                                 read_json(os.path.join(out, "age_curve.json"), None)),
        "coingecko_calls": cg.calls,
        "token_info_errors": errors,
        "run_seconds": None,
        "tokens": sorted(rows, key=lambda r: (-sum(r["checks"].values()), -r["volume_24h_usd"])),
    }

    digest["run_seconds"] = round(time.time() - t0)
    write_json(os.path.join(out, "latest.json"), digest)
    HCOLS = ["generated_at", "launch_rate_per_hour", "est_launches_24h", "survivor_pools", "survivors_amm",
             "tokens_checked", "passed", "median_holders"]
    hist.append({k: digest.get(k) for k in HCOLS})
    hist = hist[-24 * 30:]
    write_json(os.path.join(out, "history.json"), hist)
    write_csv(os.path.join(out, "history.csv"), hist, HCOLS)
    # cohorts.json keeps pool lists; the page reads the lighter summary
    write_json(os.path.join(out, "cohorts.json"), cohorts, indent=None)
    write_json(os.path.join(out, "cohorts_summary.json"),
               [{k: c[k] for k in ("date", "size", "size_passed", "alive")} for c in cohorts])
    curve_path = os.path.join(out, "age_curve.json")
    curve = read_json(curve_path, None)
    if new_day or not curve or curve.get("date") != now.date().isoformat() or "active_volume_usd" not in curve:
        try:
            days = age_curve(cg)
            write_json(curve_path, {"date": now.date().isoformat(), "generated_at": now.isoformat(timespec="seconds"),
                                    "min_liquidity_usd": MIN_LIQ_USD, "active_volume_usd": ACTIVE_VOL_USD,
                                    "launches_per_day": digest["est_launches_24h"], "days": days})
        except urllib.error.HTTPError as e:
            print(f"age curve skipped: {e}", file=sys.stderr)
    if new_day:
        day = now.date().isoformat()
        write_json(os.path.join(out, "daily", f"{day}.json"), digest)
        write_report(os.path.join(HERE, "reports", f"{day}.md"), digest, cohorts, hist)
        write_post(os.path.join(HERE, "reports", f"{day}-post.txt"), digest, cohorts)
        cols = ["pool", "token", "symbol", "dex", "pool_type", "age_h", "liquidity_usd", "volume_24h_usd", "buyers_24h",
                "sellers_24h", "holders", "top10_pct", "dev_holding_pct", "graduated", "on_coingecko", "gt_score",
                "mint_authority", "freeze_authority", "risky_extensions", "passed"]
        write_csv(os.path.join(out, "daily", f"{day}.csv"), digest["tokens"], cols)

    print(f"checked {len(rows)} tokens, passed all checks: {passed}, coingecko calls: {cg.calls}"
          f"{', new daily cohort' if new_day else ''}", file=sys.stderr)
    for k, lbl, _ in CHECKS:
        print(f"  failed {fails[k]:>4}  {lbl}", file=sys.stderr)


if __name__ == "__main__":
    main()
