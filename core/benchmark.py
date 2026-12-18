"""Cached 3-year baseline backtest and incremental live benchmark curve builder."""

from datetime import datetime, timedelta
from typing import Any, Dict, List

from core.config import config_hash, primary_funds
from core.fees import calc_fifo_redemption
from core.store import Store
from core.strategy import compute_fund_metrics, evaluate_day


def _max_drawdown_pct(series: List[Dict[str, Any]], key: str) -> float:
    peak = -1e18
    mdd = 0.0
    for pt in series:
        r = 1.0 + pt[key] / 100.0
        if r > peak:
            peak = r
        if peak > 0:
            dd = (r / peak - 1.0) * 100.0
            if dd < mdd:
                mdd = dd
    return round(mdd, 2)


def _xirr_pct(cashflows: List[tuple]) -> float:
    """Compute annualized XIRR (%) from (datetime, cashflow) pairs (invest<0, final_val>0)."""
    if not cashflows or len(cashflows) < 2:
        return 0.0
    d0 = cashflows[0][0]
    days = [(dt - d0).days / 365.0 for dt, _ in cashflows]
    amts = [a for _, a in cashflows]
    if all(a >= 0 for a in amts) or all(a <= 0 for a in amts):
        return 0.0

    def npv(rate: float) -> float:
        return sum(a / ((1.0 + rate) ** t) for a, t in zip(amts, days))

    lo, hi = -0.95, 5.0
    f_lo = npv(lo)
    f_hi = npv(hi)
    if f_lo * f_hi > 0:
        return 0.0
    for _ in range(80):
        mid = (lo + hi) / 2.0
        f_mid = npv(mid)
        if abs(f_mid) < 1e-6:
            return round(mid * 100.0, 2)
        if f_lo * f_mid <= 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return round(((lo + hi) / 2.0) * 100.0, 2)


def run_or_load_backtest(
    store: Store,
    pool: Dict[str, Any],
    strategy_cfg: Dict[str, Any],
    force: bool = False,
) -> Dict[str, Any]:
    """
    Compute 3-year historical backtest using cached Fuyao NAV & indicators,
    reusing cached result unless config hash changes or new trading dates appear and force=True.
    """
    funds = primary_funds(pool)
    cfg_h = config_hash(pool, strategy_cfg)
    bench_code = pool["benchmark_primary"]["thscode"]

    # Fast cache check before loading thousands of NAV/indicator rows from SQLite
    cached = None if force else store.get_backtest_cache(cfg_h)
    if cached:
        bench_latest = store.latest_nav_date(bench_code)
        if bench_latest and cached["as_of_date"] == bench_latest:
            return cached

    navs = {f["thscode"]: store.load_nav_series(f["thscode"]) for f in funds}
    pe5ys = {f["thscode"]: store.load_pe5y_series(f["thscode"]) for f in funds}

    common_dates = sorted(set.intersection(*(set(navs[f["thscode"]].keys()) for f in funds)))
    if not common_dates:
        return {"summary": {}, "series": [], "as_of_date": ""}

    latest_date = common_dates[-1]
    if cached and cached["as_of_date"] == latest_date:
        return cached

    years = int(strategy_cfg.get("backtest_years", 3))
    ma_window = int(strategy_cfg.get("ma_window", 60))
    cutoff = (datetime.strptime(latest_date, "%Y-%m-%d") - timedelta(days=365 * years)).strftime("%Y-%m-%d")
    bt_dates = [d for d in common_dates if d >= cutoff]
    if len(bt_dates) < 10:
        bt_dates = common_dates[ma_window:]

    lots: Dict[str, List[Dict[str, Any]]] = {f["thscode"]: [] for f in funds}
    tiers_by_code = {f["thscode"]: f.get("redeem_tiers") for f in funds}
    settle_days_by_code = {f["thscode"]: int(f.get("redeem_settle_days", 2)) for f in funds}
    min_hold_days = int(strategy_cfg.get("rebalance_min_hold_days", 7))
    min_sell_amount = float(strategy_cfg.get("rebalance_min_sell_amount", 100.0))
    trim_ratio = float(strategy_cfg.get("rebalance_trim_ratio", 0.20))

    last_rebal_idx = {f["thscode"]: -999 for f in funds}
    pending_by_day: Dict[int, float] = {}
    pending_rebal_cash = 0.0
    invested_cum = 0.0
    total_redeem_fees = 0.0

    b_hs300_shares = 0.0
    b_hs300_cost = 0.0
    b_eq_shares = {f["thscode"]: 0.0 for f in funds}
    b_eq_cost = 0.0

    day_buckets = {"0": 0, "1": 0, "2": 0, "3": 0}
    piggybank_days = 0
    rebal_count = 0
    gold_rebal_count = 0
    piggy_reload_count = 0
    cashflows = []
    series = []

    for i, d in enumerate(bt_dates):
        pending_rebal_cash += pending_by_day.pop(i, 0.0)
        metrics_map = {}
        holdings_val = {}
        gap_days = {}
        elig_sell_val = {}
        fee_rate_est = {}
        for f in funds:
            c = f["thscode"]
            metrics_map[c] = compute_fund_metrics(
                navs[c],
                pe5ys[c],
                common_dates,
                d,
                ma_window=ma_window,
                use_pe5y=bool(f.get("has_pe5y", True)),
            )
            tot_sh = sum(float(lt["shares"]) for lt in lots[c])
            holdings_val[c] = tot_sh * navs[c][d]
            gap_days[c] = i - last_rebal_idx[c]
            preview = calc_fifo_redemption(
                lots=lots[c],
                target_amount=round(holdings_val[c] * trim_ratio, 2),
                nav=navs[c][d],
                redeem_tiers=tiers_by_code.get(c),
                min_hold_days=min_hold_days,
                min_sell_amount=min_sell_amount,
                as_of_date=d,
            )
            elig_sell_val[c] = preview["eligible_value"]
            fee_rate_est[c] = preview["effective_fee_rate"]

        dec = evaluate_day(
            trade_date=d,
            funds=funds,
            metrics_by_code=metrics_map,
            holdings_value=holdings_val,
            last_rebal_gap_days=gap_days,
            pending_rebal_cash=pending_rebal_cash,
            cfg=strategy_cfg,
            eligible_sell_value=elig_sell_val,
            expected_sell_fee_rates=fee_rate_est,
        )

        # Process sells with FIFO >= min_hold_days guard, tiered fees, and T+2/T+3 settlement
        for s in dec["sells"]:
            c = s["thscode"]
            res = calc_fifo_redemption(
                lots=lots[c],
                target_amount=s["sell_amount"],
                nav=navs[c][d],
                redeem_tiers=tiers_by_code.get(c),
                min_hold_days=min_hold_days,
                min_sell_amount=min_sell_amount,
                as_of_date=d,
            )
            if not res["can_sell"]:
                continue
            lots[c] = res["remaining_lots"]
            total_redeem_fees += res["fee_amount"]
            settle_idx = i + settle_days_by_code.get(c, 2)
            pending_by_day[settle_idx] = pending_by_day.get(settle_idx, 0.0) + res["net_amount"]
            last_rebal_idx[c] = i
            rebal_count += 1
            if s.get("asset_class") == "gold":
                gold_rebal_count += 1
            elif s.get("asset_class") == "short_bond":
                piggy_reload_count += 1

        # Process buys (daily budget + settled rebalance rotation)
        if any(b.get("is_piggybank") for b in dec["buys"]):
            piggybank_days += 1
        for b in dec["buys"]:
            c = b["thscode"]
            lots[c].append({"buy_date": d, "shares": b["amount"] / navs[c][d]})

        for rb in dec["rebalance_buys"]:
            c = rb["thscode"]
            lots[c].append({"buy_date": d, "shares": rb["amount"] / navs[c][d]})
            pending_rebal_cash -= rb["amount"]

        daily_new = float(dec["daily_new_cash"])
        invested_cum += daily_new
        day_buckets[str(min(3, int(dec["daily_buy_count"])))] += 1

        if daily_new > 0:
            cashflows.append((datetime.strptime(d, "%Y-%m-%d"), -daily_new))
            b_hs300_cost += daily_new
            b_hs300_shares += daily_new / navs[bench_code][d]
            b_eq_cost += daily_new
            per_fund = daily_new / float(len(funds))
            for f in funds:
                b_eq_shares[f["thscode"]] += per_fund / navs[f["thscode"]][d]

        in_transit_rebal = sum(pending_by_day.values())
        strat_val = (
            sum(sum(float(lt["shares"]) for lt in lots[f["thscode"]]) * navs[f["thscode"]][d] for f in funds)
            + pending_rebal_cash
            + in_transit_rebal
        )
        hs300_val = b_hs300_shares * navs[bench_code][d]
        eq_val = sum(b_eq_shares[f["thscode"]] * navs[f["thscode"]][d] for f in funds)

        strat_ret = ((strat_val / invested_cum - 1.0) * 100.0) if invested_cum > 0 else 0.0
        hs300_ret = ((hs300_val / b_hs300_cost - 1.0) * 100.0) if b_hs300_cost > 0 else 0.0
        eq_ret = ((eq_val / b_eq_cost - 1.0) * 100.0) if b_eq_cost > 0 else 0.0

        series.append(
            {
                "date": d,
                "invested": round(invested_cum, 2),
                "strategy_val": round(strat_val, 2),
                "strategy_ret": round(strat_ret, 2),
                "hs300_val": round(hs300_val, 2),
                "hs300_ret": round(hs300_ret, 2),
                "eq_val": round(eq_val, 2),
                "eq_ret": round(eq_ret, 2),
            }
        )

    last = series[-1] if series else {}
    strat_mdd = _max_drawdown_pct(series, "strategy_ret") if series else 0.0
    if bt_dates and last:
        cashflows.append((datetime.strptime(bt_dates[-1], "%Y-%m-%d"), float(last.get("strategy_val", 0.0))))
    strat_xirr = _xirr_pct(cashflows)
    calmar = round(strat_xirr / abs(strat_mdd), 2) if strat_mdd < 0 else 0.0
    summary = {
        "start_date": bt_dates[0] if bt_dates else "",
        "end_date": bt_dates[-1] if bt_dates else "",
        "trading_days": len(bt_dates),
        "pool_count": len(funds),
        "total_invested": last.get("invested", 0.0),
        "strategy_value": last.get("strategy_val", 0.0),
        "strategy_return_pct": last.get("strategy_ret", 0.0),
        "strategy_xirr_pct": strat_xirr,
        "strategy_mdd_pct": strat_mdd,
        "calmar_ratio": calmar,
        "hs300_value": last.get("hs300_val", 0.0),
        "hs300_return_pct": last.get("hs300_ret", 0.0),
        "hs300_mdd_pct": _max_drawdown_pct(series, "hs300_ret") if series else 0.0,
        "eq_value": last.get("eq_val", 0.0),
        "eq_return_pct": last.get("eq_ret", 0.0),
        "eq_mdd_pct": _max_drawdown_pct(series, "eq_ret") if series else 0.0,
        "alpha_vs_hs300_pct": round(last.get("strategy_ret", 0.0) - last.get("hs300_ret", 0.0), 2),
        "avg_daily_invest": round(last.get("invested", 0.0) / max(1, len(bt_dates)), 1),
        "day_buckets": day_buckets,
        "piggybank_days": piggybank_days,
        "rebalance_count": rebal_count,
        "gold_rebalance_count": gold_rebal_count,
        "piggybank_reload_count": piggy_reload_count,
        "total_redeem_fees": round(total_redeem_fees, 2),
    }
    store.save_backtest_cache(cfg_h, latest_date, summary, series)
    return {"cfg_hash": cfg_h, "as_of_date": latest_date, "summary": summary, "series": series}


def append_live_benchmark_point(
    store: Store,
    pool: Dict[str, Any],
    trade_date: str,
    daily_new_cash: float,
    real_portfolio_value: float,
    real_invested_cum: float,
) -> Dict[str, Any]:
    """Incrementally update live portfolio vs same-day-same-amount HS300 & Equal-Weight curve."""
    import json

    funds = primary_funds(pool)
    bench_code = pool["benchmark_primary"]["thscode"]
    navs = {f["thscode"]: store.load_nav_series(f["thscode"]) for f in funds}
    if bench_code not in navs:
        navs[bench_code] = store.load_nav_series(bench_code)

    def _price_on_or_before(series: Dict[str, float], target_date: str) -> float:
        if not series:
            return 1.0
        if target_date in series:
            return float(series[target_date])
        le_dates = [d for d in series.keys() if d <= target_date]
        if le_dates:
            return float(series[max(le_dates)])
        return float(series[min(series.keys())])

    # Primary path: idempotently replay confirmed live orders by exact order date NAV
    # so benchmark cost basis always matches broker-confirmed invested capital.
    all_orders = list(reversed(store.list_orders(limit=10000)))
    confirmed_orders = [
        o
        for o in all_orders
        if Store._is_valid_order_row(o)
        and Store._is_confirmed_order_row(o)
        and str(o.get("trade_date") or "") <= trade_date
        and float(o.get("amount") or 0.0) > 0.0
    ]

    used_order_replay = False
    bench_cost = 0.0
    hs300_shares = 0.0
    eq_shares: Dict[str, float] = {f["thscode"]: 0.0 for f in funds}

    if confirmed_orders:
        for o in confirmed_orders:
            od = str(o.get("trade_date") or trade_date)
            amt = float(o.get("amount") or 0.0)
            side = str(o.get("side") or "").upper()
            if side == "BUY":
                p_hs = _price_on_or_before(navs.get(bench_code, {}), od)
                if p_hs > 0:
                    hs300_shares += amt / p_hs
                per_f = amt / float(len(funds)) if funds else 0.0
                for f in funds:
                    c = f["thscode"]
                    p_c = _price_on_or_before(navs.get(c, {}), od)
                    if p_c > 0:
                        eq_shares[c] = float(eq_shares.get(c, 0.0)) + per_f / p_c
                bench_cost += amt
            elif side == "SELL":
                p_hs = _price_on_or_before(navs.get(bench_code, {}), od)
                cur_hs = hs300_shares * p_hs
                if cur_hs > 0:
                    ratio = max(0.0, 1.0 - min(amt, cur_hs) / cur_hs)
                    hs300_shares *= ratio
                cur_eq = sum(
                    float(eq_shares.get(f["thscode"], 0.0)) * _price_on_or_before(navs.get(f["thscode"], {}), od)
                    for f in funds
                )
                if cur_eq > 0:
                    ratio = max(0.0, 1.0 - min(amt, cur_eq) / cur_eq)
                    for f in funds:
                        c = f["thscode"]
                        eq_shares[c] = float(eq_shares.get(c, 0.0)) * ratio
                bench_cost = max(0.0, bench_cost - amt)
        if bench_cost > 0:
            used_order_replay = True

    if not used_order_replay:
        # Fallback path when no confirmed orders exist in store (e.g. direct unit tests):
        # ensure benchmark capital tracks real_invested_cum delta instead of partial daily_new_cash.
        prev = store.get_latest_live_curve_point()
        hs300_shares = float(prev["bench_hs300_shares"]) if prev else 0.0
        eq_shares = json.loads(prev["bench_eq_shares_json"]) if prev else {f["thscode"]: 0.0 for f in funds}

        if not prev:
            cash_in = max(0.0, float(real_invested_cum))
        elif prev["trade_date"] != trade_date:
            prev_inv = float(prev.get("invested_cum") or 0.0)
            cash_in = max(0.0, float(real_invested_cum) - prev_inv)
        else:
            cash_in = 0.0

        if cash_in > 0:
            p_hs = _price_on_or_before(navs.get(bench_code, {}), trade_date)
            if p_hs > 0:
                hs300_shares += cash_in / p_hs
            per_f = cash_in / float(len(funds)) if funds else 0.0
            for f in funds:
                c = f["thscode"]
                p_c = _price_on_or_before(navs.get(c, {}), trade_date)
                if p_c > 0:
                    eq_shares[c] = float(eq_shares.get(c, 0.0)) + per_f / p_c

    hs300_val = hs300_shares * _price_on_or_before(navs.get(bench_code, {}), trade_date)
    eq_val = sum(
        float(eq_shares.get(f["thscode"], 0.0)) * _price_on_or_before(navs.get(f["thscode"], {}), trade_date)
        for f in funds
    )

    ret_pct = ((real_portfolio_value / real_invested_cum - 1.0) * 100.0) if real_invested_cum > 0 else 0.0
    denom = bench_cost if used_order_replay and bench_cost > 0 else real_invested_cum
    hs300_ret = ((hs300_val / denom - 1.0) * 100.0) if denom > 0 else 0.0
    eq_ret = ((eq_val / denom - 1.0) * 100.0) if denom > 0 else 0.0

    pt = {
        "trade_date": trade_date,
        "invested_cum": round(real_invested_cum, 2),
        "portfolio_value": round(real_portfolio_value, 2),
        "return_pct": round(ret_pct, 2),
        "bench_hs300_value": round(hs300_val, 2),
        "bench_hs300_return_pct": round(hs300_ret, 2),
        "bench_eq_value": round(eq_val, 2),
        "bench_eq_return_pct": round(eq_ret, 2),
        "bench_hs300_shares": hs300_shares,
        "bench_eq_shares": eq_shares,
    }
    store.upsert_live_curve_point(pt)
    return pt
