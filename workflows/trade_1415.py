"""14:15 Decision, execution, dashboard refresh, and optional writer handoff."""

import json
import os
import urllib.request
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from core.benchmark import run_or_load_backtest
from core.broker_ths import (
    BrokerError,
    check_health,
    fetch_subaccount_holdings,
    preflight_sell_check,
    refresh_pending_order_statuses,
    resolve_buy_orders_with_backups,
    submit_live_buys,
    submit_live_sells,
)
from core.config import DATA_DIR, load_local, load_pool, load_strategy, primary_funds
from core.dashboard_builder import build_and_write_outputs
from core.data_provider import create_data_client, sync_incremental
from core.notifier import send_wechat_notice
from core.store import Store
from core.strategy import compute_fund_metrics, evaluate_day


def _notify_writer_conversation(conversation_id: str, report_path: str, trade_date: str, headline: str) -> Dict[str, Any]:
    """Wake up the dedicated writer conversation via local Antigravity ConversationService if available."""
    ls_addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not ls_addr or not csrf or not conversation_id:
        return {"triggered": False, "reason": "no ConversationService env or conversation_id"}

    prompt_text = (
        f"今天（{trade_date}）的实盘决策与看板已刷新，请自动接力准备今日内容与配图：\n"
        f"- 核心结论：{headline}\n"
        f"- 结构化日报 JSON：{report_path}\n"
        f"- 看板地址：http://127.0.0.1:8230（如未启动可运行 python3 workflows/cli.py serve）\n"
        f"请按你的专栏定位自主规划标题、截图标注与成稿，保持贴近用户的活人感、彻底去 AI 味。"
    )
    body = json.dumps({"conversationId": conversation_id, "prompt": [{"text": prompt_text}]}, ensure_ascii=False).encode(
        "utf-8"
    )
    req = urllib.request.Request(
        f"http://{ls_addr}/product.v1.ConversationService/SendMessage",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": csrf,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return {"triggered": True, "status": resp.status}
    except Exception as exc:
        return {"triggered": False, "reason": str(exc)}


def run_trade_pipeline(
    dry_run: bool = True,
    force_non_trading_day: bool = False,
    notify_writer: bool = False,
    allow_duplicate: bool = False,
) -> Dict[str, Any]:
    local = load_local()
    pool = load_pool()
    strategy_cfg = load_strategy()
    funds = primary_funds(pool)

    # Safety lock: never submit real orders unless BOTH CLI flag dry_run=False AND local.json live_enabled=True
    effective_dry_run = dry_run or (not bool(local.get("live_enabled", False)))
    mode = "dry-run" if effective_dry_run else "live"

    today_str = date.today().strftime("%Y-%m-%d")
    dash_path = DATA_DIR / "dashboard.json"
    rep_path = DATA_DIR / "daily_reports" / f"{today_str}.json"

    with Store(DATA_DIR / "fund230.db") as store:
        today_orders = [
            o
            for o in store.list_orders(limit=50)
            if o.get("trade_date") == today_str
            and str(o.get("status") or "").upper() != "FAILED"
            and "失败" not in str(o.get("status") or "")
            and "撤单" not in str(o.get("status") or "")
        ]
        today_live_dec = next(
            (
                d
                for d in store.list_decisions(limit=10)
                if d.get("trade_date") == today_str and (d.get("_meta") or {}).get("mode") == "live"
            ),
            None,
        )

        # Idempotent guard: prevent duplicate live orders on the same trading day
        if not effective_dry_run and not allow_duplicate and (today_orders or today_live_dec):
            return {
                "ok": True,
                "already_executed": True,
                "trade_date": today_str,
                "eval_data_date": (today_live_dec or {}).get("eval_data_date", today_str),
                "mode": "live",
                "decision": today_live_dec or {},
                "order_results": [
                    {
                        "fund_code": o["fund_code"],
                        "fund_name": o["fund_name"],
                        "amount": float(o["amount"]),
                        "status": o["status"],
                        "order_id": o.get("order_id", ""),
                    }
                    for o in reversed(today_orders)
                ],
                "outputs": {
                    "dashboard": str(dash_path),
                    "daily_report": str(rep_path),
                },
                "writer_handoff": {"triggered": False},
            }

        client = create_data_client()
        is_td = client.is_trading_day(today_str)
        if not is_td and not force_non_trading_day and effective_dry_run is False:
            return {"skipped": True, "reason": f"{today_str} 非 A 股交易日，自动跳过实盘执行"}

        sync_stats = sync_incremental(client, pool, store)
        bt = run_or_load_backtest(store, pool, strategy_cfg)

        navs = {f["thscode"]: store.load_nav_series(f["thscode"]) for f in funds}
        pe5ys = {f["thscode"]: store.load_pe5y_series(f["thscode"]) for f in funds}
        bench_code = pool["benchmark_primary"]["thscode"]
        bench_dates = sorted(navs.get(bench_code, {}).keys())
        common_dates = sorted(set.intersection(*(set(navs[f["thscode"]].keys()) for f in funds)))
        ref_dates = bench_dates or common_dates
        if not ref_dates:
            raise RuntimeError("本地净值缓存为空，请先执行 python3 workflows/cli.py init")

        eval_date = today_str if today_str in ref_dates else ref_dates[-1]

        # Intraday index snapshot (14:15 real-time context for equity tracks)
        idx_codes = [f["index_thscode"] for f in funds if f.get("index_thscode")]
        snapshots: Dict[str, Dict[str, Any]] = {}
        try:
            snapshots = client.fetch_index_snapshots(idx_codes)
        except Exception:
            snapshots = {}

        # Use cached subaccount_id & T+1 holdings (populated by 13:55 precheck & 09:00 reconcile)
        # to eliminate redundant serial aijijin subprocess cold starts at 14:15.
        sub_name = local.get("subaccount_name", "")
        acct_cache = store.get_meta("broker_account_cache") or {}
        cached_holdings = store.get_meta("cached_holdings")
        cached_holdings_date = store.get_meta("cached_holdings_date")
        subaccount_id = ""
        live_holdings: List[Dict[str, Any]] = []

        if (
            acct_cache.get("subaccount_name") == sub_name
            and acct_cache.get("subaccount_id")
            and cached_holdings is not None
            and cached_holdings_date == today_str
        ):
            subaccount_id = str(acct_cache["subaccount_id"])
            live_holdings = list(cached_holdings)
        else:
            try:
                if acct_cache.get("subaccount_name") == sub_name and acct_cache.get("subaccount_id"):
                    subaccount_id = str(acct_cache["subaccount_id"])
                else:
                    bh = check_health(
                        subaccount_name=sub_name,
                        sample_fund_code=pool["benchmark_primary"]["code"],
                        min_wallet_balance=float(local.get("min_wallet_balance", 300.0)),
                    )
                    subaccount_id = bh.get("subaccount_id", "")
                    if bh.get("subaccount_found") and subaccount_id:
                        store.set_meta(
                            "broker_account_cache",
                            {
                                "subaccount_name": sub_name,
                                "subaccount_id": subaccount_id,
                                "general_trade_id": bh.get("general_trade_id", ""),
                            },
                        )
                h_res = fetch_subaccount_holdings(sub_name, subaccount_id=subaccount_id)
                live_holdings = h_res.get("holdings") or []
                store.set_meta("cached_holdings", live_holdings)
                store.set_meta("cached_holdings_date", today_str)
            except BrokerError:
                live_holdings = list(cached_holdings) if cached_holdings is not None else []

        if not effective_dry_run:
            try:
                pending_prev = [
                    o for o in store.list_pending_orders() if o.get("trade_date") != today_str
                ]
                if pending_prev:
                    status_map = refresh_pending_order_statuses([o["order_id"] for o in pending_prev])
                    for oid, new_status in status_map.items():
                        store.update_order_status(oid, new_status)
            except Exception:
                pass

        holdings_val = {
            h["thscode"]: float(h.get("total_amount") or h.get("market_value") or 0.0)
            for h in live_holdings
        }

        # Compute rebalance cooldown days
        last_rebal_map = store.last_rebalance_dates()
        last_gap = {}
        for f in funds:
            last_d = last_rebal_map.get(f["code"])
            if last_d and last_d in ref_dates:
                last_gap[f["thscode"]] = max(0, ref_dates.index(eval_date) - ref_dates.index(last_d))
            else:
                last_gap[f["thscode"]] = 999

        ma_window = int(strategy_cfg.get("ma_window", 60))
        metrics_by_code = {}
        for f in funds:
            c = f["thscode"]
            idx_c = f.get("index_thscode")
            intraday_pct = None
            if idx_c and idx_c in snapshots:
                intraday_pct = snapshots[idx_c].get("price_change_ratio_pct")
            f_dates = sorted(navs[c].keys())
            f_eligible_dates = [d for d in f_dates if d <= eval_date]
            f_target_date = f_eligible_dates[-1] if f_eligible_dates else eval_date
            metrics_by_code[c] = compute_fund_metrics(
                navs[c],
                pe5ys[c],
                f_dates,
                f_target_date,
                ma_window=ma_window,
                intraday_pct=intraday_pct,
                use_pe5y=bool(f.get("has_pe5y", True)),
                pe5y_jump_alert=float(strategy_cfg.get("pe5y_jump_alert_pct", 15.0)),
            )

        tiers_by_code = {f["thscode"]: f.get("redeem_tiers") for f in funds}
        settle_days_by_code = {f["thscode"]: int(f.get("redeem_settle_days", 2)) for f in funds}
        min_hold_days = int(strategy_cfg.get("rebalance_min_hold_days", 7))
        min_sell_amt = float(strategy_cfg.get("rebalance_min_sell_amount", 100.0))
        min_reb_val = float(strategy_cfg.get("rebalance_min_holding_val", 1000.0))
        trim_ratio = float(strategy_cfg.get("rebalance_trim_ratio", 0.20))
        cooldown_days = int(strategy_cfg.get("rebalance_cooldown_days", 15))
        gold_rebal = bool(strategy_cfg.get("enable_gold_rebalance", False))
        piggy_reload = bool(strategy_cfg.get("enable_piggybank_reload", False))
        piggy_min_val = float(strategy_cfg.get("piggybank_reload_min_val", 200.0))
        piggy_cool = int(strategy_cfg.get("piggybank_reload_cooldown_days", 5))
        piggy_ratio = float(strategy_cfg.get("piggybank_reload_ratio", 0.25))

        fallback_lots = store.confirmed_buy_lots_by_code(navs)
        eligible_sell_val: Dict[str, float] = {}
        expected_sell_fee_rates: Dict[str, float] = {}
        for f in funds:
            cls = f["asset_class"]
            c = f["thscode"]
            val = holdings_val.get(c, 0.0)
            if not subaccount_id:
                continue
            if cls == "equity" or (cls == "gold" and gold_rebal):
                if val < min_reb_val or last_gap.get(c, 999) < cooldown_days:
                    continue
                target_sell = round(val * trim_ratio, 2)
            elif cls == "short_bond" and piggy_reload:
                if val < piggy_min_val or last_gap.get(c, 999) < piggy_cool:
                    continue
                target_sell = round(val * piggy_ratio, 2)
            else:
                continue
            try:
                pf_sell = preflight_sell_check(
                    fund_code=f["code"],
                    target_amount=target_sell,
                    subaccount_id=subaccount_id,
                    redeem_tiers=tiers_by_code.get(c),
                    min_hold_days=min_hold_days,
                    min_sell_amount=min_sell_amt,
                    fallback_lots=fallback_lots.get(c),
                    as_of_date=today_str,
                )
                eligible_sell_val[c] = pf_sell["eligible_value"]
                expected_sell_fee_rates[c] = pf_sell["est_fee_rate"]
            except BrokerError:
                pass

        pending_rebal_cash = store.available_settled_rebalance_cash(
            as_of_date=today_str,
            settle_days_by_code=settle_days_by_code,
            trading_dates=ref_dates,
        )

        decision = evaluate_day(
            trade_date=today_str,
            funds=funds,
            metrics_by_code=metrics_by_code,
            holdings_value=holdings_val,
            last_rebal_gap_days=last_gap,
            pending_rebal_cash=pending_rebal_cash,
            cfg=strategy_cfg,
            eligible_sell_value=eligible_sell_val or None,
            expected_sell_fee_rates=expected_sell_fee_rates or None,
        )
        decision["eval_data_date"] = eval_date

        # Execute or dry-run orders (sells first, then buys; aborts entire day on ANY error)
        order_results: List[Dict[str, Any]] = []
        sell_results: List[Dict[str, Any]] = []
        if decision["sells"]:
            try:
                sell_results = submit_live_sells(
                    decision["sells"],
                    subaccount_id=subaccount_id,
                    dry_run=effective_dry_run,
                    redeem_tiers_by_code=tiers_by_code,
                    min_hold_days=min_hold_days,
                    min_sell_amount=min_sell_amt,
                    fallback_lots_by_code=fallback_lots,
                    as_of_date=today_str,
                )
                for res in sell_results:
                    if not effective_dry_run and res.get("order_id"):
                        store.record_order(
                            trade_date=today_str,
                            fund_code=res["fund_code"],
                            fund_name=res["fund_name"],
                            side="SELL",
                            amount=res["amount"],
                            status=res["status"],
                            order_id=res.get("order_id", ""),
                            raw_obj=res,
                        )
            except BrokerError as exc:
                err_msg = f"当日赎回校验/提交中止：{exc}"
                send_wechat_notice(f"【赎回异常中止】{today_str}", err_msg, local.get("notifier") or {})
                raise

        all_buys = decision["buys"] + decision["rebalance_buys"]
        quota_fallback_notes: List[Dict[str, Any]] = []
        if all_buys:
            try:
                try:
                    resolved_buys, quota_fallback_notes = resolve_buy_orders_with_backups(
                        all_buys,
                        pool=pool,
                        unit_amount=float(strategy_cfg.get("unit_amount", 100.0)),
                    )
                except BrokerError:
                    if effective_dry_run:
                        resolved_buys, quota_fallback_notes = all_buys, []
                    else:
                        raise
                if quota_fallback_notes:
                    decision["quota_fallback_notes"] = quota_fallback_notes
                order_results = submit_live_buys(resolved_buys, subaccount_id=subaccount_id, dry_run=effective_dry_run)
                for res in order_results:
                    if not effective_dry_run:
                        store.record_order(
                            trade_date=today_str,
                            fund_code=res["fund_code"],
                            fund_name=res["fund_name"],
                            side="BUY",
                            amount=res["amount"],
                            status=res["status"],
                            order_id=res.get("order_id", ""),
                            raw_obj=res,
                        )
            except BrokerError as exc:
                err_msg = f"当日下单校验/提交中止：{exc}"
                send_wechat_notice(f"【下单异常中止】{today_str}", err_msg, local.get("notifier") or {})
                raise
        order_results = sell_results + order_results

        # Never let a dry-run overwrite today's recorded live decision or dashboard outputs
        if effective_dry_run and today_live_dec is not None:
            return {
                "ok": True,
                "preserved_live_record": True,
                "trade_date": today_str,
                "eval_data_date": eval_date,
                "mode": mode,
                "sync_stats": sync_stats,
                "decision": decision,
                "order_results": order_results,
                "outputs": {
                    "dashboard": str(dash_path),
                    "daily_report": str(rep_path),
                },
                "writer_handoff": {"triggered": False},
            }

        store.save_decision(
            trade_date=today_str,
            mode=mode,
            summary=decision["headline"],
            total_buy=decision["total_buy_amount"],
            decision=decision,
        )

        out_paths = build_and_write_outputs(
            store=store,
            pool=pool,
            strategy_cfg=strategy_cfg,
            backtest_data=bt,
            latest_decision=decision,
            live_holdings=live_holdings,
            mode=mode,
        )

        if not effective_dry_run:
            send_wechat_notice(
                f"【14:18 实盘完成】{decision['headline']}",
                "\n".join(f"- {b['name']}({b['code']}): {int(b['amount'])}元 — {b['reason']}" for b in all_buys)
                or decision["headline"],
                local.get("notifier") or {},
            )

        writer_res = {"triggered": False}
        if notify_writer and (local.get("writer_handoff") or {}).get("enabled"):
            writer_res = _notify_writer_conversation(
                conversation_id=local["writer_handoff"].get("conversation_id", ""),
                report_path=str(out_paths.get("daily_report", "")),
                trade_date=today_str,
                headline=decision["headline"],
            )

        return {
            "trade_date": today_str,
            "eval_data_date": eval_date,
            "mode": mode,
            "sync_stats": sync_stats,
            "decision": decision,
            "order_results": order_results,
            "outputs": {k: str(v) for k, v in out_paths.items()},
            "writer_handoff": writer_res,
        }
