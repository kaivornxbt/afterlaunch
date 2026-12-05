"""Offline tests: no network, no API key. Run with `python -m unittest`."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import radar  # noqa: E402

NOW = dt.datetime(2026, 12, 5, 18, 0, tzinfo=dt.timezone.utc)


def pool(liq=50_000, vol=20_000, buyers=400, sellers=150, created="2026-12-05T06:00:00Z", addr="P1"):
    return {"attributes": {
        "address": addr, "name": "TEST / SOL", "reserve_in_usd": str(liq),
        "volume_usd": {"h24": str(vol)}, "pool_created_at": created,
        "transactions": {"h24": {"buys": buyers * 2, "sells": sellers * 2, "buyers": buyers, "sellers": sellers}},
    }}


def info(holders=800, top10="30.5", dev="1.2"):
    return {"holders": {"count": holders, "distribution_percentage": {"top_10": top10}},
            "developer_holding_percentage": dev, "gt_score": 71.4,
            "launchpad_details": {"completed": True}, "coingecko_coin_id": None}


CLEAN_MINT = {"program": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "mint_authority": None, "freeze_authority": None}


class Evaluate(unittest.TestCase):
    def ev(self, p=None, mint=CLEAN_MINT, i=None):
        return radar.evaluate(p or pool(), "MINT", {"symbol": "TEST"}, "PumpSwap", mint, info() if i is None else i, NOW)

    def test_clean_token_passes_all(self):
        r = self.ev()
        self.assertTrue(r["passed"], r["checks"])
        self.assertEqual(r["age_h"], 12.0)
        self.assertTrue(r["graduated"])
        self.assertEqual(r["dev_holding_pct"], 1.2)

    def test_live_mint_authority_fails(self):
        r = self.ev(mint=dict(CLEAN_MINT, mint_authority="Auth111"))
        self.assertFalse(r["checks"]["mint_revoked"])
        self.assertFalse(r["passed"])

    def test_rpc_missing_fails_authority_checks(self):
        r = self.ev(mint=None)
        self.assertFalse(r["checks"]["mint_revoked"])
        self.assertFalse(r["checks"]["freeze_revoked"])
        self.assertFalse(r["rpc_ok"])

    def test_dust_farmed_holders_fail_top10(self):
        self.assertFalse(self.ev(i=info(top10="0.6"))["checks"]["top10"])
        self.assertFalse(self.ev(i=info(top10="72"))["checks"]["top10"])

    def test_one_way_flow_fails_sellers(self):
        r = self.ev(p=pool(buyers=2000, sellers=40))
        self.assertFalse(r["checks"]["sellers"])

    def test_idle_liquidity_fails_turnover(self):
        r = self.ev(p=pool(liq=1_000_000, vol=10_000))
        self.assertFalse(r["checks"]["turnover"])

    def test_missing_holder_data_fails(self):
        r = self.ev(i={})
        self.assertFalse(r["checks"]["holders"])
        self.assertFalse(r["checks"]["top10"])


class Cohorts(unittest.TestCase):
    rows = [{"pool": "A", "passed": True}, {"pool": "B", "passed": False}, {"pool": "C", "passed": False},
            {"pool": "D", "passed": False, "pool_type": "bonding_curve"}]

    def test_first_run_of_day_saves_cohort_once(self):
        c, new = radar.update_cohorts([], self.rows, NOW, lambda a: set())
        self.assertTrue(new)
        self.assertEqual((c[0]["size"], c[0]["size_passed"], c[0]["size_amm"]), (4, 1, 3))
        c, new = radar.update_cohorts(c, self.rows, NOW + dt.timedelta(hours=1), lambda a: set())
        self.assertFalse(new)
        self.assertEqual(len(c), 1)

    def test_recheck_on_following_days_splits_passed_and_failed(self):
        c, _ = radar.update_cohorts([], self.rows, NOW, lambda a: set())
        calls = []

        def alive(addrs):
            calls.append(addrs)
            return {"A", "C", "D"}

        c, _ = radar.update_cohorts(c, self.rows, NOW + dt.timedelta(days=1), alive)
        self.assertEqual(c[0]["alive"]["1"]["all"], 3)
        self.assertEqual(c[0]["alive"]["1"]["bonding_curve"], 1)
        self.assertEqual(c[0]["alive"]["1"]["passed"], 1)
        self.assertEqual(c[0]["alive"]["1"]["failed"], 1)
        # same day again: no second recheck
        radar.update_cohorts(c, self.rows, NOW + dt.timedelta(days=1, hours=2), alive)
        self.assertEqual(len(calls), 1)

    def test_cohort_stops_after_a_week(self):
        c, _ = radar.update_cohorts([], self.rows, NOW, lambda a: set())
        c, _ = radar.update_cohorts(c, self.rows, NOW + dt.timedelta(days=radar.COHORT_DAYS + 1), lambda a: {"A"})
        self.assertEqual(c[0]["alive"], {})


class Groups(unittest.TestCase):
    def test_launch_bucket(self):
        self.assertEqual(radar.launch_bucket(NOW, 12.0), 4)   # 18:00 - 12h = 06:00 -> bucket 4
        self.assertEqual(radar.launch_bucket(NOW, 19.5), 20)  # previous day 22:30 -> bucket 20
        self.assertIsNone(radar.launch_bucket(NOW, None))

    def test_survival_by_dex_and_hour(self):
        rows = [dict(r, dex=dx, age_h=12.0) for r, dx in zip(Cohorts.rows, ["PumpSwap", "PumpSwap", "Raydium", "Pump.fun"], strict=True)]
        c, _ = radar.update_cohorts([], rows, NOW, lambda a: set())
        c, _ = radar.update_cohorts(c, rows, NOW + dt.timedelta(days=1), lambda a: {"A", "C"})
        a = c[0]["alive"]["1"]
        self.assertEqual(a["by_dex"], {"PumpSwap": [1, 2], "Raydium": [1, 1], "Pump.fun": [0, 1]})
        self.assertEqual(a["by_hour"], {"4": [2, 4]})

    def test_post_draft_has_numbers_and_no_em_dash(self):
        import tempfile
        d = {"generated_at": "2026-12-06T00:17:00+00:00", "est_launches_24h": 49_620, "survivor_pools": 455,
             "min_liquidity_usd": 10_000, "passed": 14, "survivors_amm": 273, "survivors_bonding_curve": 178,
             "median_holders": 4, "risky_extension_tokens": 5,
             "checks": [{"id": "freeze_revoked", "failed": 14}] + [{"id": f"c{i}", "failed": 0} for i in range(7)]}
        cohorts = [{"date": "2026-12-05", "size": 4, "size_passed": 1, "size_amm": 3,
                    "alive": {"1": {"all": 2, "passed": 1, "failed": 1, "bonding_curve": 0}}}]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "post.txt")
            radar.write_post(path, d, cohorts)
            text = open(path, encoding="utf-8").read()
        self.assertIn("About 50,000 new Solana pools", text)
        self.assertIn("1 day later: 50% still hold", text)
        self.assertIn("pass all 8 checks", text)
        self.assertEqual(text.count("→"), 5)
        self.assertNotIn("—", text)


class AgeCurve(unittest.TestCase):
    class FakeCG:
        """Megafilter stand-in: 25 pools per window, 7 of them trading, paged 20 at a time."""
        def __init__(self):
            self.queries = []

        def get(self, path):
            self.queries.append(path)
            total = 7 if "h24_volume_usd_min" in path else 25
            page = int(path.rsplit("page=", 1)[1])
            n = max(0, min(20, total - 20 * (page - 1)))
            dex = [{"type": "dex", "id": "pump-fun", "attributes": {"name": "Pump.fun"}}]
            rows = [{"relationships": {"dex": {"data": {"id": "pump-fun" if i % 2 else "raydium"}}}} for i in range(n)]
            return {"data": rows, "included": dex}

    def test_counts_held_and_active_per_age(self):
        cg = self.FakeCG()
        days = radar.age_curve(cg, days=2)
        self.assertEqual([d["day"] for d in days], [0, 1, 2])
        self.assertEqual(days[0]["window_hours"], radar.AGE_MAX_H - radar.AGE_MIN_H)
        self.assertEqual(days[1]["window_hours"], 24)
        for d in days:
            self.assertEqual((d["held"], d["active"], d["capped"]), (25, 7, False))
            self.assertEqual(sum(d["active_by_dex"].values()), 7)
            self.assertEqual(d["active_by_dex"]["Pump.fun"], 3)
            self.assertEqual(d["active_bonding_curve"], 3)
        self.assertTrue(any("pool_created_hour_min=24&pool_created_hour_max=48" in q for q in cg.queries))
        self.assertTrue(any(f"h24_volume_usd_min={radar.ACTIVE_VOL_USD}" in q for q in cg.queries))


class Scoreboard(unittest.TestCase):
    def test_rates_per_launchpad(self):
        runs = [{"mix": {"Pump.fun": 90, "PumpSwap": 30}}, {"mix": {"Pump.fun": 90, "PumpSwap": 30, "Orca": 5}}]
        by_dex_rows = [{"dex": "Pump.fun", "pool_type": "bonding_curve", "survivors": 30},
                       {"dex": "PumpSwap", "pool_type": "amm", "survivors": 60}]
        curve = {"days": [{"day": d, "active": 1, "active_by_dex": {"PumpSwap": 10}} for d in range(0, 31)]}
        sb = radar.scoreboard(runs, 24_500, by_dex_rows, curve)
        self.assertEqual(sb["sample_pools"], 245)
        names = [r["dex"] for r in sb["rows"]]
        self.assertEqual(names, ["Pump.fun", "PumpSwap"])  # Orca has 5 sampled pools, below the floor
        ps = sb["rows"][1]
        self.assertEqual(ps["pools_per_day"], 6000)       # 60 of 245 sampled pools
        self.assertAlmostEqual(ps["day1_rate"], 60 / (6000 * 18 / 24), places=5)
        self.assertAlmostEqual(ps["day7_rate"], 10 / 6000, places=5)
        self.assertEqual(sb["rows"][0]["day7_active"], 0)

    def test_empty_without_launch_estimate(self):
        self.assertEqual(radar.scoreboard([{"mix": {"Pump.fun": 50}}], None, [], None)["rows"], [])


class Helpers(unittest.TestCase):
    def test_median(self):
        self.assertEqual(radar.median([3, None, 1, 2]), 2)
        self.assertEqual(radar.median([1, 2, 3, 4]), 2.5)
        self.assertIsNone(radar.median([None]))

    def test_pick_token_skips_quote_assets(self):
        p = {"relationships": {
            "base_token": {"data": {"id": "solana_So11111111111111111111111111111111111111112"}},
            "quote_token": {"data": {"id": "solana_MEME111"}}}}
        self.assertEqual(radar.pick_token(p, {})[0], "MEME111")

    def test_by_dex(self):
        rows = [{"dex": "PumpSwap", "passed": True}, {"dex": "PumpSwap", "passed": False}, {"dex": "Raydium", "passed": False}]
        self.assertEqual(radar.by_dex(rows)[0], {"dex": "PumpSwap", "pool_type": "amm", "survivors": 2, "passed": 1})


class Memo(unittest.TestCase):
    def test_memo_text_fits_and_names_file(self):
        try:
            import memo
        except ImportError:
            self.skipTest("memo deps")
        t = memo.memo_text("2026-12-06", "a" * 64)
        self.assertIn("daily/2026-12-06.json", t)
        self.assertIn("sha256:" + "a" * 64, t)
        self.assertLess(len(t.encode()), 566)  # Memo program size limit


class SolanaChecks(unittest.TestCase):
    def test_risky_extensions(self):
        exts = [
            {"extension": "metadataPointer", "state": {}},
            {"extension": "transferFeeConfig", "state": {"newerTransferFee": {"transferFeeBasisPoints": 50},
                                                         "olderTransferFee": {"transferFeeBasisPoints": 50}}},
            {"extension": "permanentDelegate", "state": {"delegate": "D111"}},
            {"extension": "transferHook", "state": {"programId": None}},
            {"extension": "defaultAccountState", "state": {"accountState": "frozen"}},
        ]
        self.assertEqual(radar.risky_extensions(exts), ["transfer_fee_50bps", "permanent_delegate", "default_frozen"])
        self.assertEqual(radar.risky_extensions([{"extension": "tokenMetadata", "state": {}}]), [])

    def test_token2022_check_fails_on_risky_extension(self):
        mint = dict(CLEAN_MINT, extensions=[{"extension": "transferHook", "state": {"programId": "H111"}}])
        r = radar.evaluate(pool(), "MINT", {}, "PumpSwap", mint, info(), NOW, "pumpswap")
        self.assertFalse(r["checks"]["token2022"])
        self.assertEqual(r["risky_extensions"], ["transfer_hook"])

    def test_bonding_curve_never_passes(self):
        r = radar.evaluate(pool(), "MINT", {}, "Pump.fun", CLEAN_MINT, info(), NOW, "pump-fun")
        self.assertEqual(r["pool_type"], "bonding_curve")
        self.assertTrue(all(r["checks"].values()))
        self.assertFalse(r["passed"])

    def test_unfinished_launchpad_is_bonding_curve(self):
        i = dict(info(), launchpad_details={"completed": False})
        self.assertEqual(radar.pool_type("some-new-dex", i), "bonding_curve")
        self.assertEqual(radar.pool_type("pumpswap", info()), "amm")


if __name__ == "__main__":
    unittest.main()
