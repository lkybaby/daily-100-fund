"""Unit tests for strategy rules, incremental store caching, and benchmark math."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.benchmark import append_live_benchmark_point, run_or_load_backtest
from core.broker_ths import (
    BrokerError,
    _parse_holding_item,
    preflight_sell_check,
    resolve_buy_orders_with_backups,
)
from core.config import load_pool, load_strategy, primary_funds
from core.fees import calc_fifo_redemption, parse_broker_hold_lots, parse_broker_step_rates
from core.dashboard_builder import (
    _build_calendar_days,
    _compute_market_pulse,
    _compute_returns_summary,
    _short_fund_name,
    build_and_write_outputs,
)
from core.store import Store
from core.strategy import compute_fund_metrics, evaluate_day


class StrategyAndCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pool = load_pool()
        self.cfg = load_strategy()
        self.funds = primary_funds(self.pool)

    def _base_metrics(self, pe=60.0, bias=1.0):
        out = {}
        for f in self.funds:
            out[f["thscode"]] = {
                "last_nav": 1.0,
                "est_nav": 1.0,
                "ma60": 1.0,
                "bias60_pct": bias,
                "pe5y": pe if f["asset_class"] == "equity" else None,
                "intraday_pct": 0.0,
            }
        return out

    def test_buys_respect_300_cap_and_multipliers(self):
        # Case 1: Deep cheap kc50 (-9% -> 2.0x = 200) + cheap cyb (PE 30% -> 1.5x truncated to 100 under 300 cap)
        m = self._base_metrics(pe=65.0, bias=0.5)
        m["011614.OF"]["bias60_pct"] = -9.0
        m["110026.OF"]["pe5y"] = 30.0
        dec = evaluate_day(
            trade_date="2026-12-11",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(dec["daily_buy_count"], 2)
        self.assertEqual(dec["daily_new_cash"], 300.0)
        by_code = {b["code"]: b for b in dec["buys"]}
        self.assertEqual(by_code["011614"]["amount"], 200.0)
        self.assertEqual(by_code["011614"]["multiplier"], 2.0)
        self.assertEqual(by_code["110026"]["amount"], 100.0)

        # Case 2: Mild cheap equity (1.0x=100) + low defense -> buys equity 100 + defense 100 = 200
        m2 = self._base_metrics(pe=65.0, bias=0.5)
        m2["110026.OF"]["pe5y"] = 42.0
        dec2 = evaluate_day(
            trade_date="2026-12-11",
            funds=self.funds,
            metrics_by_code=m2,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(dec2["daily_buy_count"], 2)
        self.assertEqual(dec2["daily_new_cash"], 200.0)
        self.assertIn("110026", [b["code"] for b in dec2["buys"]])

    def test_piggybank_save_when_all_expensive_and_skip_when_full(self):
        m = self._base_metrics(pe=78.0, bias=6.5)
        # Holdings: equity+defensive high, short_bond = 0 (< 30% cap) -> saves 100 RMB into short_bond piggybank
        holdings = {f["thscode"]: 500.0 for f in self.funds}
        holdings["070009.OF"] = 0.0
        dec_save = evaluate_day(
            trade_date="2026-12-11",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(dec_save["daily_buy_count"], 1)
        self.assertEqual(dec_save["daily_new_cash"], 100.0)
        self.assertEqual(dec_save["buys"][0]["code"], "070009")
        self.assertTrue(dec_save["buys"][0]["is_piggybank"])
        self.assertIn("存钱罐", dec_save["headline"])

        # When short_bond already >= 30% weight -> 0 RMB skip
        holdings_full = {f["thscode"]: 500.0 for f in self.funds}
        holdings_full["070009.OF"] = 3000.0  # > 30%
        dec_skip = evaluate_day(
            trade_date="2026-12-11",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value=holdings_full,
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(dec_skip["daily_buy_count"], 0)
        self.assertEqual(dec_skip["daily_new_cash"], 0.0)
        self.assertIn("观望", dec_skip["headline"])

    def test_rebalance_sell_and_cooldown(self):
        m = self._base_metrics(pe=30.0, bias=2.5)
        m["460300.OF"]["pe5y"] = 82.0
        holdings = {f["thscode"]: 1000.0 for f in self.funds}
        holdings["460300.OF"] = 2000.0
        holdings["070009.OF"] = 0.0

        dec_trigger = evaluate_day(
            trade_date="2026-12-11",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 20 for f in self.funds},
            pending_rebal_cash=250.0,
            cfg=self.cfg,
        )
        self.assertEqual(len(dec_trigger["sells"]), 1)
        self.assertEqual(dec_trigger["sells"][0]["code"], "460300")
        self.assertEqual(dec_trigger["sells"][0]["sell_amount"], 400.0)
        self.assertEqual(dec_trigger["rebalance_cash_used"], 200.0)

        # Cooldown < 15 days blocks sell
        dec_cool = evaluate_day(
            trade_date="2026-12-11",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value=holdings,
            last_rebal_gap_days={"460300.OF": 5},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(len(dec_cool["sells"]), 0)

    def test_incremental_store_and_backtest_cache(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.db"
            with Store(db_path) as store:
                dates = [f"2026-01-{d:02d}" for d in range(1, 29)] + [f"2026-02-{d:02d}" for d in range(1, 29)] + [
                    f"2026-03-{d:02d}" for d in range(1, 20)
                ]
                for idx_f, f in enumerate(self.funds):
                    nav_rows = [(d, 1.0 + 0.001 * i + 0.01 * idx_f) for i, d in enumerate(dates)]
                    ind_rows = [(d, 25.0 if f["asset_class"] == "equity" else None, 40.0, 0.0) for d in dates]
                    store.upsert_nav_rows(f["thscode"], nav_rows)
                    store.upsert_indicator_rows(f["thscode"], ind_rows)

                bt1 = run_or_load_backtest(store, self.pool, self.cfg)
                self.assertTrue(bt1["series"])
                # Cache hit on same as_of_date
                bt2 = run_or_load_backtest(store, self.pool, self.cfg)
                self.assertEqual(bt1["cfg_hash"], bt2["cfg_hash"])
                self.assertEqual(bt1["summary"], bt2["summary"])

                pt = append_live_benchmark_point(
                    store=store,
                    pool=self.pool,
                    trade_date=dates[-1],
                    daily_new_cash=200.0,
                    real_portfolio_value=210.0,
                    real_invested_cum=200.0,
                )
                self.assertEqual(pt["return_pct"], 5.0)
                self.assertEqual(len(store.load_live_curve()), 1)

    def test_dashboard_metrics_helpers_and_cli_import(self):
        import workflows.cli as cli_mod

        self.assertTrue(callable(cli_mod.cmd_daily))
        self.assertEqual(_short_fund_name("011614", "工银瑞信上证科创板50成份ETF联接A"), "工银瑞信科创50")
        pulse = _compute_market_pulse(
            [{"asset_class": "equity", "pe5y": 20.0, "status_label": "很便宜"}],
            "2026-12-14",
        )
        self.assertEqual(pulse["equity_avg_pe5y"], 20.0)
        self.assertEqual(pulse["weekday_cn"], "周一")
        rs = _compute_returns_summary(
            [
                {
                    "trade_date": "2026-12-14",
                    "invested_cum": 300.0,
                    "portfolio_value": 309.0,
                    "return_pct": 3.0,
                    "bench_hs300_return_pct": 1.0,
                    "bench_eq_return_pct": 1.5,
                }
            ],
            [{"code": "011614", "short_name": "工银瑞信科创50", "profit": 9.0, "profit_pct": 3.0, "market_value": 309.0}],
            9.0,
            3.0,
        )
        self.assertTrue(rs["has_data"])
        self.assertEqual(rs["daily_profit"], 9.0)
        self.assertEqual(rs["alpha_vs_hs300_pct"], 2.0)

    def test_pending_orders_and_cross_day_in_transit_dashboard(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            db_path = td_path / "test_orders.db"
            with Store(db_path) as store:
                store.record_order("2026-12-14", "011614", "工银科创50", "BUY", 100.0, "已受理，待基金公司确认", "oid-1")
                store.record_order("2026-12-14", "110026", "易方达创业板", "BUY", 100.0, "已受理，待基金公司确认", "oid-2")
                store.record_order("2026-12-14", "002610", "博时黄金", "BUY", 100.0, "基金公司确认成功", "oid-3")
                store.record_order("2026-12-14", "460300", "沪深300", "BUY", 100.0, "已撤单", "oid-4")
                store.record_order("2026-12-14", "001052", "中证500", "BUY", 100.0, "订单失败：余额不足", "oid-5")
                store.record_order("2026-12-15", "110026", "易方达创业板", "BUY", 100.0, "订单处理中", "oid-6")
                store.record_order("2026-12-15", "002610", "博时黄金", "BUY", 100.0, "DRY_RUN_READY", "oid-7")

                pending = store.list_pending_orders()
                self.assertEqual([o["order_id"] for o in pending], ["oid-1", "oid-2", "oid-6"])

                store.update_order_status("oid-2", "基金公司确认成功")
                pending_after = store.list_pending_orders()
                self.assertEqual([o["order_id"] for o in pending_after], ["oid-1", "oid-6"])

                with mock.patch("core.dashboard_builder.DATA_DIR", td_path):
                    out = build_and_write_outputs(
                        store=store,
                        pool=self.pool,
                        strategy_cfg=self.cfg,
                        backtest_data={"summary": {}, "series": []},
                        live_holdings=[],
                        mode="live",
                    )
                dash = json.loads(out["dashboard"].read_text(encoding="utf-8"))
                self.assertEqual(dash["kpis"]["confirmed_invested"], 200.0)
                self.assertEqual(dash["kpis"]["in_transit_amount"], 200.0)
                self.assertEqual(dash["kpis"]["total_invested"], 400.0)
                self.assertEqual(dash["kpis"]["live_order_count"], 4)
                self.assertEqual(len(dash["allocation"]["in_transit_orders"]), 2)
                self.assertEqual(
                    {o["trade_date"] for o in dash["allocation"]["in_transit_orders"]},
                    {"2026-12-14", "2026-12-15"},
                )

    def test_holding_split_and_no_double_counting(self):
        gold = _parse_holding_item(
            {
                "shareValue": 100.01,
                "buyAmount": 100.0,
                "totalAmount": 200.01,
                "holdVol": 38.56,
                "holdIncome": 0.0,
                "holdIncomeRate": 0.0,
            },
            "002610",
            "博时黄金ETF联接A",
        )
        self.assertEqual(gold["market_value"], 100.01)
        self.assertEqual(gold["in_transit_buy"], 100.0)
        self.assertEqual(gold["total_amount"], 200.01)

        cyb = _parse_holding_item(
            {"shareValue": 0.0, "buyAmount": 200.0, "totalAmount": 200.0, "holdVol": 0.0},
            "110026",
            "易方达创业板ETF联接A",
        )
        self.assertEqual(cyb["market_value"], 0.0)
        self.assertEqual(cyb["in_transit_buy"], 200.0)
        self.assertEqual(cyb["total_amount"], 200.0)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            with Store(td_path / "test_dedup.db") as store:
                store.record_order("2026-12-14", "011614", "工银科创50", "BUY", 100.0, "已受理，待基金公司确认", "o-1")
                store.record_order("2026-12-14", "110026", "易方达创业板", "BUY", 100.0, "已受理，待基金公司确认", "o-2")
                store.record_order("2026-12-14", "002610", "博时黄金", "BUY", 100.0, "基金公司确认成功", "o-3")
                store.record_order("2026-12-15", "110026", "易方达创业板", "BUY", 100.0, "已受理，待基金公司确认", "o-4")
                store.record_order("2026-12-15", "002610", "博时黄金", "BUY", 100.0, "已受理，待基金公司确认", "o-5")

                with mock.patch("core.dashboard_builder.DATA_DIR", td_path):
                    out = build_and_write_outputs(
                        store=store,
                        pool=self.pool,
                        strategy_cfg=self.cfg,
                        backtest_data={"summary": {}, "series": []},
                        live_holdings=[gold, cyb],
                        mode="live",
                    )
                dash = json.loads(out["dashboard"].read_text(encoding="utf-8"))
                self.assertEqual(len(dash["holdings"]), 1)
                self.assertEqual(dash["holdings"][0]["code"], "002610")
                self.assertEqual(dash["kpis"]["confirmed_invested"], 100.0)
                self.assertEqual(dash["kpis"]["in_transit_amount"], 400.0)
                self.assertEqual(dash["kpis"]["total_invested"], 500.0)
                self.assertEqual(dash["kpis"]["total_assets"], 500.01)

    def test_invested_sell_deduction_and_no_order_fallback(self):
        gold = _parse_holding_item(
            {"shareValue": 105.0, "buyAmount": 0.0, "totalAmount": 105.0, "holdVol": 40.0, "holdIncome": 5.0},
            "002610",
            "博时黄金ETF联接A",
        )
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # Case 1: No valid live orders -> falls back to (total_mv - total_profit)
            with Store(td_path / "fallback.db") as store:
                store.record_order("2026-12-14", "002610", "博时黄金", "BUY", 100.0, "DRY_RUN_READY", "d-1")
                store.record_order("2026-12-14", "002610", "博时黄金", "BUY", 100.0, "订单失败：余额不足", "d-2")
                with mock.patch("core.dashboard_builder.DATA_DIR", td_path):
                    out = build_and_write_outputs(
                        store=store,
                        pool=self.pool,
                        strategy_cfg=self.cfg,
                        backtest_data={"summary": {}, "series": []},
                        live_holdings=[gold],
                        mode="live",
                    )
                dash_fb = json.loads(out["dashboard"].read_text(encoding="utf-8"))
                self.assertEqual(dash_fb["kpis"]["confirmed_invested"], 100.0)
                self.assertEqual(dash_fb["kpis"]["total_invested"], 100.0)
                self.assertEqual(dash_fb["kpis"]["live_order_count"], 0)

            # Case 2: Confirmed BUY minus confirmed SELL gives net invested
            with Store(td_path / "net_sell.db") as store:
                store.record_order("2026-12-14", "011614", "工银科创50", "BUY", 500.0, "基金公司确认成功", "s-1")
                store.record_order("2026-12-15", "011614", "工银科创50", "SELL", 100.0, "基金公司确认成功", "s-2")
                store.record_order("2026-12-15", "002610", "博时黄金", "BUY", 100.0, "已受理，待基金公司确认", "s-3")
                with mock.patch("core.dashboard_builder.DATA_DIR", td_path):
                    out = build_and_write_outputs(
                        store=store,
                        pool=self.pool,
                        strategy_cfg=self.cfg,
                        backtest_data={"summary": {}, "series": []},
                        live_holdings=[gold],
                        mode="live",
                    )
                dash_net = json.loads(out["dashboard"].read_text(encoding="utf-8"))
                self.assertEqual(dash_net["kpis"]["confirmed_invested"], 400.0)
                self.assertEqual(dash_net["kpis"]["in_transit_amount"], 100.0)
                self.assertEqual(dash_net["kpis"]["total_invested"], 500.0)

    def test_kc50_uses_bias60_instead_of_pe5y(self):
        dates = [f"2026-01-{d:02d}" for d in range(1, 31)] + [f"2026-02-{d:02d}" for d in range(1, 29)] + [
            f"2026-03-{d:02d}" for d in range(1, 15)
        ]
        nav_s = {d: 1.0 for d in dates}
        pe_s = {d: 0.2 for d in dates}
        m_kc = compute_fund_metrics(nav_s, pe_s, dates, dates[-1], ma_window=60, use_pe5y=False)
        self.assertIsNotNone(m_kc)
        self.assertIsNone(m_kc["pe5y"])

        # Case 1: bias60 = -2.0% -> 中等, NOT bought even if pe5y is 0.2
        m_mid = self._base_metrics(pe=65.0, bias=0.5)
        m_mid["011614.OF"]["pe5y"] = 0.2
        m_mid["011614.OF"]["bias60_pct"] = -2.0
        dec_mid = evaluate_day(
            trade_date="2026-12-15",
            funds=self.funds,
            metrics_by_code=m_mid,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        kc_board_mid = next(r for r in dec_mid["board"] if r["code"] == "011614")
        self.assertIsNone(kc_board_mid["pe5y"])
        self.assertEqual(kc_board_mid["valuation_mode"], "bias60")
        self.assertEqual(kc_board_mid["status_label"], "中等")
        self.assertNotIn("011614", [b["code"] for b in dec_mid["buys"]])

        # Case 2: bias60 = -7.0% -> 很便宜, bought with 60-day bias reason
        m_cheap = self._base_metrics(pe=65.0, bias=0.5)
        m_cheap["011614.OF"]["pe5y"] = None
        m_cheap["011614.OF"]["bias60_pct"] = -7.0
        dec_cheap = evaluate_day(
            trade_date="2026-12-15",
            funds=self.funds,
            metrics_by_code=m_cheap,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        kc_board_cheap = next(r for r in dec_cheap["board"] if r["code"] == "011614")
        self.assertEqual(kc_board_cheap["status_label"], "很便宜")
        kc_buy = next(b for b in dec_cheap["buys"] if b["code"] == "011614")
        self.assertIn("60日均线偏离-7.00%", kc_buy["reason"])

        # Case 3: bias60 = +11.0% and holding >= 1000 -> triggers 20% trim sell
        m_high = self._base_metrics(pe=60.0, bias=0.5)
        m_high["011614.OF"]["pe5y"] = None
        m_high["011614.OF"]["bias60_pct"] = 11.0
        holdings = {f["thscode"]: 500.0 for f in self.funds}
        holdings["011614.OF"] = 1500.0
        dec_high = evaluate_day(
            trade_date="2026-12-15",
            funds=self.funds,
            metrics_by_code=m_high,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 20 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(len(dec_high["sells"]), 1)
        self.assertEqual(dec_high["sells"][0]["code"], "011614")
        self.assertEqual(dec_high["sells"][0]["sell_amount"], 300.0)
        self.assertIn("60日均线偏离升至+11.0%", dec_high["sells"][0]["reason"])

    def test_fifo_redemption_fee_guard_and_tiers(self):
        tiers = [
            {"min_days": 0, "max_days": 7, "rate": 0.015},
            {"min_days": 7, "max_days": 30, "rate": 0.005},
            {"min_days": 30, "max_days": 180, "rate": 0.001},
            {"min_days": 180, "max_days": None, "rate": 0.0},
        ]
        lots = [
            {"age_days": 3, "shares": 500.0},
            {"age_days": 20, "shares": 100.0},
            {"age_days": 90, "shares": 200.0},
        ]
        # Target 250 RMB at NAV=1.0: FIFO consumes 90d lot (200*0.1%=0.2) + 20d lot (50*0.5%=0.25) -> 0.45 fee
        res = calc_fifo_redemption(lots, target_amount=250.0, nav=1.0, redeem_tiers=tiers, min_hold_days=7, min_sell_amount=100.0)
        self.assertTrue(res["can_sell"])
        self.assertEqual(res["gross_amount"], 250.0)
        self.assertEqual(res["fee_amount"], 0.45)
        self.assertEqual(res["net_amount"], 249.55)
        self.assertEqual(res["penalty_protected_shares"], 500.0)

        # When only <7d lots exist, sell is blocked to prevent 1.5% penalty fee
        immature = calc_fifo_redemption([{"age_days": 4, "shares": 1200.0}], target_amount=240.0, nav=1.0, redeem_tiers=tiers)
        self.assertFalse(immature["can_sell"])
        self.assertIn("避免1.5%", immature["blocked_reason"])

    def test_strategy_fee_guard_blocks_immature_sell_and_caps_eligible_sell(self):
        m_high = self._base_metrics(pe=82.0, bias=4.0)
        holdings = {f["thscode"]: 500.0 for f in self.funds}
        holdings["460300.OF"] = 1500.0  # raw 20% = 300.0

        # Blocked when eligible >=7d is < 100 RMB
        dec_block = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m_high,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 20 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
            eligible_sell_value={"460300.OF": 60.0},
            expected_sell_fee_rates={"460300.OF": 0.005},
        )
        self.assertEqual(len(dec_block["sells"]), 0)
        self.assertEqual(len(dec_block["blocked_sells"]), 1)

        # Capped to eligible >=7d (180 RMB) when partial lots are mature
        dec_cap = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m_high,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 20 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
            eligible_sell_value={"460300.OF": 180.0},
            expected_sell_fee_rates={"460300.OF": 0.005},
        )
        self.assertEqual(len(dec_cap["sells"]), 1)
        self.assertEqual(dec_cap["sells"][0]["sell_amount"], 180.0)
        self.assertEqual(dec_cap["sells"][0]["est_fee"], 0.9)
        self.assertTrue(dec_cap["sells"][0]["fee_guard_applied"])

    def test_preflight_sell_check_and_settled_rebalance_cash(self):
        mock_render = {
            "ok": True,
            "data": {
                "data": {
                    "fundInfo": {
                        "nav": "2.0000",
                        "canRedeemToWallet": "1",
                        "minRedemptionVol": "1.00",
                        "maxRedemptionVol": "999999",
                        "minAccountBalance": "1.00",
                        "stepRates": [
                            {"lwLimit": "0.0000", "upLimit": "7.0000", "rate": "0.0150"},
                            {"lwLimit": "7.0000", "upLimit": "30.0000", "rate": "0.0050"},
                            {"lwLimit": "30.0000", "upLimit": None, "rate": "0.0000"},
                        ],
                    },
                    "walletInfo": {"usable": "1"},
                    "shareList": [{"totalUsableVolText": "600.00"}],
                    "shareHoldTimeList": [
                        {"vol": "400.00", "day": 3},
                        {"vol": "200.00", "day": 45},
                    ],
                }
            },
        }
        with mock.patch("core.broker_ths._run_cli", return_value=mock_render):
            pf = preflight_sell_check("110026", target_amount=500.0, subaccount_id="subacct-demo-001")
        self.assertTrue(pf["can_sell"])
        self.assertEqual(pf["eligible_shares"], 200.0)
        self.assertEqual(pf["penalty_protected_shares"], 400.0)
        self.assertEqual(pf["share_vol"], 200.0)
        self.assertEqual(pf["est_fee"], 0.0)
        self.assertEqual(pf["est_net_amount"], 400.0)

        with tempfile.TemporaryDirectory() as td:
            with Store(Path(td) / "test.db") as store:
                store.record_order(
                    "2026-12-10", "110026", "易方达创业板", "SELL", 200.0, "基金公司确认成功", "S1",
                    {"est_net_amount": 199.0, "share_vol": 80.0},
                )
                store.record_order(
                    "2026-12-15", "011614", "工银科创50", "SELL", 300.0, "基金公司确认成功", "S2",
                    {"est_net_amount": 298.5, "share_vol": 280.0},
                )
                store.record_order(
                    "2026-12-14", "460300", "沪深300", "BUY", 100.0, "基金公司确认成功", "B1",
                    {"source": "rebalance_rotation"},
                )
                avail = store.available_settled_rebalance_cash(
                    as_of_date="2026-12-16",
                    settle_days_by_code={"110026.OF": 2, "011614.OF": 3},
                    trading_dates=["2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16"],
                )
                # S1 (199.0, 4 trading days old >= 2) settled; S2 (1 trading day old < 3) NOT settled; B1 (-100.0) spent
                self.assertEqual(avail, 99.0)

    def test_intraday_anti_chase_guard_and_dip_priority(self):
        # 1) Intraday surge > +2.0% blocks an otherwise cheap equity fund
        m = self._base_metrics(pe=65.0, bias=0.5)
        m["110026.OF"]["pe5y"] = 20.0
        m["110026.OF"]["intraday_pct"] = 2.6  # > 2.0% guard
        dec = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        buy_codes = [b["code"] for b in dec["buys"]]
        self.assertNotIn("110026", buy_codes)
        self.assertEqual(len(dec["intraday_blocked"]), 1)
        self.assertEqual(dec["intraday_blocked"][0]["code"], "110026")
        row_110026 = next(r for r in dec["board"] if r["code"] == "110026")
        self.assertTrue(row_110026["intraday_blocked"])
        self.assertEqual(row_110026["today_action"], "盘中急拉跳过")

        # 2) Intraday dip <= -1.5% ranks ahead of flat fund with slightly lower PE5Y
        m2 = self._base_metrics(pe=65.0, bias=0.5)
        m2["110026.OF"]["pe5y"] = 38.0
        m2["110026.OF"]["intraday_pct"] = 0.0
        m2["460300.OF"]["pe5y"] = 41.0
        m2["460300.OF"]["intraday_pct"] = -2.0  # gets -5.0 rank bonus -> 36.0 < 38.0
        dec2 = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m2,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        eq_buys = [b["code"] for b in dec2["buys"] if b["asset_class"] == "equity"]
        self.assertEqual(eq_buys, ["460300"])

    def test_pe5y_single_day_jump_alert(self):
        dates = [f"2026-01-{d:02d}" for d in range(1, 29)] + [f"2026-02-{d:02d}" for d in range(1, 29)] + [
            f"2026-03-{d:02d}" for d in range(1, 10)
        ]
        navs = {d: 1.0 for d in dates}
        pe_up = {d: 32.0 for d in dates[:-1]}
        pe_up[dates[-1]] = 54.0  # +22.0pct > 15.0%
        m_up = compute_fund_metrics(navs, pe_up, dates, dates[-1], ma_window=60, pe5y_jump_alert=15.0)
        self.assertTrue(m_up["pe5y_jump_alert"])
        self.assertEqual(m_up["pe5y_delta"], 22.0)

        pe_dn = {d: 50.0 for d in dates[:-1]}
        pe_dn[dates[-1]] = 32.0  # -18.0pct > 15.0%
        m_dn = compute_fund_metrics(navs, pe_dn, dates, dates[-1], ma_window=60, pe5y_jump_alert=15.0)
        self.assertTrue(m_dn["pe5y_jump_alert"])
        self.assertEqual(m_dn["pe5y_delta"], -18.0)

        metrics = self._base_metrics(pe=60.0, bias=0.5)
        metrics["110026.OF"] = m_up
        dec = evaluate_day(
            trade_date=dates[-1],
            funds=self.funds,
            metrics_by_code=metrics,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(len(dec["valuation_alerts"]), 1)
        self.assertEqual(dec["valuation_alerts"][0]["code"], "110026")
        self.assertEqual(dec["valuation_alerts"][0]["severity"], "WARNING")

    def test_gold_overbought_trim_and_piggybank_reload_and_sp500_overrides(self):
        # 1) Gold bias60 >= +8% trims 20% with FIFO guard
        m = self._base_metrics(pe=60.0, bias=0.5)
        m["002610.OF"]["bias60_pct"] = 9.2
        holdings = {f["thscode"]: 500.0 for f in self.funds}
        holdings["002610.OF"] = 1500.0
        dec_gold = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 20 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
            eligible_sell_value={"002610.OF": 1000.0},
            expected_sell_fee_rates={"002610.OF": 0.001},
        )
        self.assertEqual(len(dec_gold["sells"]), 1)
        self.assertEqual(dec_gold["sells"][0]["code"], "002610")
        self.assertEqual(dec_gold["sells"][0]["sell_kind"], "gold_rebalance")
        self.assertEqual(dec_gold["sells"][0]["sell_amount"], 300.0)

        # 2) Short-bond piggybank reloads 25% (100-RMB multiples) when equity enters deep discount (<35%)
        m_dip = self._base_metrics(pe=65.0, bias=0.5)
        m_dip["110026.OF"]["pe5y"] = 25.0
        holdings_p = {f["thscode"]: 500.0 for f in self.funds}
        holdings_p["070009.OF"] = 1200.0
        dec_reload = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m_dip,
            holdings_value=holdings_p,
            last_rebal_gap_days={f["thscode"]: 10 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
            eligible_sell_value={"070009.OF": 1000.0},
            expected_sell_fee_rates={"070009.OF": 0.0},
        )
        reload_sells = [s for s in dec_reload["sells"] if s["code"] == "070009"]
        self.assertEqual(len(reload_sells), 1)
        self.assertEqual(reload_sells[0]["sell_kind"], "piggybank_reload")
        self.assertEqual(reload_sells[0]["sell_amount"], 300.0)

        # 3) S&P500 uses per-fund bias overrides: -1.5% is cheap (< 0%), -5.0% is strong (< -4%) -> 1.5x/2.0x
        m_sp = self._base_metrics(pe=65.0, bias=0.5)
        m_sp["050025.OF"]["bias60_pct"] = -1.5
        dec_sp = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m_sp,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        sp_row = next(r for r in dec_sp["board"] if r["code"] == "050025")
        self.assertEqual(sp_row["status_label"], "偏便宜")
        self.assertIn("050025", [b["code"] for b in dec_sp["buys"]])

    def test_qdii_backup_switch_stepdown_and_piggybank_fallback(self):
        planned = [
            {
                "thscode": "050025.OF",
                "code": "050025",
                "name": "博时标普500ETF联接A",
                "track_name": "标普500",
                "asset_class": "equity",
                "amount": 150.0,
                "multiplier": 1.5,
            }
        ]

        # Case 1: Primary 050025 blocked, backup 519981 accepts 150 RMB -> seamless backup switch
        def fake_pf_switch(code, amt):
            if code == "050025":
                raise BrokerError("当前基金状态不允许发起该业务")
            if code == "519981" and amt <= 500.0:
                return {"fund_code": code, "min_buy": 1.0, "max_buy": 500.0}
            raise BrokerError("limit")

        res1, notes1 = resolve_buy_orders_with_backups(planned, self.pool, preflight_fn=fake_pf_switch)
        self.assertEqual(res1[0]["code"], "519981")
        self.assertEqual(res1[0]["amount"], 150.0)
        self.assertEqual(notes1[0]["action"], "backup_switch")

        # Case 2: All S&P500 candidates capped at 100 RMB -> step down 150 -> 100
        def fake_pf_stepdown(code, amt):
            if code == "519981" and amt <= 100.0:
                return {"fund_code": code, "min_buy": 1.0, "max_buy": 100.0}
            raise BrokerError("单日限购 100 元")

        res2, notes2 = resolve_buy_orders_with_backups(planned, self.pool, preflight_fn=fake_pf_stepdown)
        self.assertEqual(res2[0]["code"], "519981")
        self.assertEqual(res2[0]["amount"], 100.0)
        self.assertEqual(notes2[0]["action"], "quota_stepdown")

        # Case 3: Entire S&P500 track suspended -> fallback 100 RMB into short_bond piggybank 070009
        def fake_pf_fallback(code, amt):
            if code == "070009":
                return {"fund_code": code, "min_buy": 100.0, "max_buy": 1e8}
            raise BrokerError("全线暂停")

        res3, notes3 = resolve_buy_orders_with_backups(planned, self.pool, preflight_fn=fake_pf_fallback)
        self.assertEqual(res3[0]["code"], "070009")
        self.assertEqual(res3[0]["amount"], 100.0)
        self.assertEqual(notes3[0]["action"], "piggybank_fallback")

    def test_holdings_profit_pct_normalization_and_track_name(self):
        cyb = _parse_holding_item(
            {
                "shareValue": 202.46,
                "buyAmount": 100.0,
                "totalAmount": 302.46,
                "holdVol": 81.57,
                "holdIncome": 2.46,
                "holdIncomeRate": 0.012324,  # Broker ratio (1.23%), must normalize to percentage points
            },
            "110026",
            "易方达创业板ETF联接A",
        )
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            with Store(td_path / "test_pct.db") as store:
                with mock.patch("core.dashboard_builder.DATA_DIR", td_path):
                    out = build_and_write_outputs(
                        store=store,
                        pool=self.pool,
                        strategy_cfg=self.cfg,
                        backtest_data={"summary": {}, "series": []},
                        live_holdings=[cyb],
                        mode="live",
                    )
                dash = json.loads(out["dashboard"].read_text(encoding="utf-8"))
                h0 = dash["holdings"][0]
                self.assertEqual(h0["track_name"], "创业板指")
                self.assertAlmostEqual(h0["profit_pct"], 1.23, places=2)
                fc0 = dash["returns_summary"]["fund_contributions"][0]
                self.assertEqual(fc0["track_name"], "创业板指")
                self.assertAlmostEqual(fc0["profit_pct"], 1.23, places=2)

    def test_live_benchmark_replays_confirmed_orders_without_alpha_spike(self):
        with tempfile.TemporaryDirectory() as td:
            with Store(Path(td) / "bench_replay.db") as store:
                for f in self.funds:
                    c = f["thscode"]
                    if c == self.pool["benchmark_primary"]["thscode"]:
                        store.upsert_nav_rows(
                            c, [("2026-12-14", 2.0754), ("2026-12-15", 2.0722), ("2026-12-16", 2.0744)]
                        )
                    else:
                        store.upsert_nav_rows(
                            c, [("2026-12-14", 1.00), ("2026-12-15", 1.00), ("2026-12-16", 1.00)]
                        )
                # Confirmed: Day 1 300 RMB + Day 2 200 RMB; Day 3 100 RMB still pending
                store.record_order("2026-12-14", "110026", "创业板", "BUY", 300.0, "基金公司确认成功", "B1", {})
                store.record_order("2026-12-15", "002610", "黄金", "BUY", 200.0, "基金公司确认成功", "B2", {})
                store.record_order("2026-12-16", "110026", "创业板", "BUY", 100.0, "已受理，待基金公司确认", "B3", {})

                pt = append_live_benchmark_point(
                    store=store,
                    pool=self.pool,
                    trade_date="2026-12-16",
                    daily_new_cash=100.0,
                    real_portfolio_value=502.71,
                    real_invested_cum=500.0,
                )
                self.assertAlmostEqual(pt["return_pct"], 0.54, places=2)
                self.assertAlmostEqual(pt["bench_hs300_return_pct"], 0.01, places=2)
                self.assertAlmostEqual(pt["bench_eq_return_pct"], 0.00, places=2)
                self.assertAlmostEqual(pt["bench_hs300_value"], 500.07, places=1)

    def test_live_benchmark_fallback_uses_real_invested_cum_on_first_point(self):
        with tempfile.TemporaryDirectory() as td:
            with Store(Path(td) / "bench_fallback.db") as store:
                for f in self.funds:
                    store.upsert_nav_rows(f["thscode"], [("2026-12-16", 2.0)])
                pt = append_live_benchmark_point(
                    store=store,
                    pool=self.pool,
                    trade_date="2026-12-16",
                    daily_new_cash=100.0,
                    real_portfolio_value=502.71,
                    real_invested_cum=500.0,
                )
                self.assertAlmostEqual(pt["bench_hs300_return_pct"], 0.0, places=2)
                self.assertAlmostEqual(pt["bench_eq_return_pct"], 0.0, places=2)
                self.assertAlmostEqual(pt["bench_hs300_value"], 500.0, places=2)

    def test_calendar_action_badge_shows_exact_buy_amount(self):
        decisions = [
            {
                "trade_date": "2026-12-16",
                "_meta": {"mode": "live"},
                "daily_buy_count": 1,
                "total_buy_amount": 100.0,
                "buys": [{"code": "110026", "track_name": "创业板指", "amount": 100.0}],
                "rebalance_buys": [],
                "sells": [],
                "intraday_blocked": [],
            },
            {
                "trade_date": "2026-12-15",
                "_meta": {"mode": "live"},
                "daily_buy_count": 2,
                "total_buy_amount": 200.0,
                "buys": [
                    {"code": "110026", "track_name": "创业板指", "amount": 100.0},
                    {"code": "002610", "track_name": "黄金", "amount": 100.0},
                ],
                "rebalance_buys": [],
                "sells": [],
                "intraday_blocked": [],
            },
            {
                "trade_date": "2026-12-14",
                "_meta": {"mode": "live"},
                "daily_buy_count": 3,
                "total_buy_amount": 300.0,
                "buys": [
                    {"code": "011614", "track_name": "科创50", "amount": 100.0},
                    {"code": "110026", "track_name": "创业板指", "amount": 100.0},
                    {"code": "002610", "track_name": "黄金", "amount": 100.0},
                ],
                "rebalance_buys": [],
                "sells": [],
                "intraday_blocked": [],
            },
        ]
        cal = _build_calendar_days([], decisions, {"110026": "创业板指", "002610": "黄金", "011614": "科创50"})
        by_date = {x["date"]: x["action_badge"] for x in cal}
        self.assertEqual(by_date["2026-12-14"], "买300")
        self.assertEqual(by_date["2026-12-15"], "买200")
        self.assertEqual(by_date["2026-12-16"], "买100")

    def test_ytd_pct_same_year_inception_and_cross_year(self):
        same_year_curve = [
            {
                "trade_date": "2026-12-16",
                "invested_cum": 500.0,
                "portfolio_value": 502.71,
                "return_pct": 0.54,
                "bench_hs300_return_pct": 0.01,
                "bench_eq_return_pct": 0.09,
            }
        ]
        res_same = _compute_returns_summary(same_year_curve, [], 2.71, 0.54)
        self.assertAlmostEqual(res_same["periods"]["ytd_pct"], 0.54, places=2)
        self.assertAlmostEqual(res_same["periods"]["since_inception_pct"], 0.54, places=2)

        cross_year_curve = [
            {
                "trade_date": "2025-12-31",
                "invested_cum": 1000.0,
                "portfolio_value": 1100.0,
                "return_pct": 10.0,
                "bench_hs300_return_pct": 5.0,
                "bench_eq_return_pct": 6.0,
            },
            {
                "trade_date": "2026-01-05",
                "invested_cum": 1100.0,
                "portfolio_value": 1237.5,
                "return_pct": 12.5,
                "bench_hs300_return_pct": 6.0,
                "bench_eq_return_pct": 7.0,
            },
        ]
        res_cross = _compute_returns_summary(cross_year_curve, [], 137.5, 12.5)
        self.assertAlmostEqual(res_cross["periods"]["ytd_pct"], 2.5, places=2)
        self.assertAlmostEqual(res_cross["periods"]["since_inception_pct"], 12.5, places=2)


if __name__ == "__main__":
    unittest.main()
