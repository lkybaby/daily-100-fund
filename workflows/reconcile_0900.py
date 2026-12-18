"""Next-day 09:00 T+1 reconciliation workflow."""

from datetime import date
from typing import Any, Dict

from core.benchmark import append_live_benchmark_point, run_or_load_backtest
from core.broker_ths import (
    BrokerError,
    check_health,
    fetch_subaccount_holdings,
    refresh_pending_order_statuses,
)
from core.config import DATA_DIR, load_local, load_pool, load_strategy
from core.dashboard_builder import build_and_write_outputs
from core.data_provider import create_data_client, sync_incremental
from core.store import Store


def run_reconcile(target_date: str = "") -> Dict[str, Any]:
    local = load_local()
    pool = load_pool()
    strategy_cfg = load_strategy()
    client = create_data_client()

    with Store(DATA_DIR / "fund230.db") as store:
        sync_stats = sync_incremental(client, pool, store)
        bt = run_or_load_backtest(store, pool, strategy_cfg)

        holdings = []
        try:
            bh = check_health(
                subaccount_name=local.get("subaccount_name", ""),
                sample_fund_code=pool["benchmark_primary"]["code"],
                min_wallet_balance=float(local.get("min_wallet_balance", 300.0)),
            )
            if bh.get("subaccount_found") and bh.get("subaccount_id"):
                store.set_meta(
                    "broker_account_cache",
                    {
                        "subaccount_name": bh.get("subaccount_name", ""),
                        "subaccount_id": bh.get("subaccount_id", ""),
                        "general_trade_id": bh.get("general_trade_id", ""),
                    },
                )
            h_res = fetch_subaccount_holdings(local.get("subaccount_name", ""), subaccount_id=bh.get("subaccount_id", ""))
            holdings = h_res.get("holdings") or []
            store.set_meta("cached_holdings", holdings)
            store.set_meta("cached_holdings_date", date.today().strftime("%Y-%m-%d"))
        except BrokerError:
            holdings = store.get_meta("cached_holdings", [])

        try:
            pending_orders = store.list_pending_orders()
            if pending_orders:
                status_map = refresh_pending_order_statuses([o["order_id"] for o in pending_orders])
                for oid, new_status in status_map.items():
                    store.update_order_status(oid, new_status)
        except Exception:
            pass

        decisions = store.list_decisions(limit=5)
        recent_live = [d for d in decisions if (d.get("_meta") or {}).get("mode") == "live"]

        live_point = None
        if recent_live:
            last_dec = recent_live[0]
            d_str = target_date or last_dec["trade_date"]
            total_mv = sum(float(h.get("market_value") or 0.0) for h in holdings)
            total_profit = sum(float(h.get("profit") or 0.0) for h in holdings)
            invested = max(0.0, total_mv - total_profit)
            if invested > 0:
                live_point = append_live_benchmark_point(
                    store=store,
                    pool=pool,
                    trade_date=d_str,
                    daily_new_cash=float(last_dec.get("daily_new_cash") or 0.0),
                    real_portfolio_value=total_mv,
                    real_invested_cum=invested,
                )

        out_paths = build_and_write_outputs(
            store=store,
            pool=pool,
            strategy_cfg=strategy_cfg,
            backtest_data=bt,
            live_holdings=holdings,
            mode="live" if local.get("live_enabled") else "dry-run",
        )

        return {
            "reconcile_date": target_date or date.today().strftime("%Y-%m-%d"),
            "sync_stats": sync_stats,
            "holdings_count": len(holdings),
            "live_point": live_point,
            "outputs": {k: str(v) for k, v in out_paths.items()},
        }
