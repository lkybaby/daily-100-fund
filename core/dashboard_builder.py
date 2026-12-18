"""Export sanitized dashboard JSON and daily structured handoff reports."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.config import DATA_DIR, primary_funds
from core.store import Store
from core.strategy import _valuation_label, compute_fund_metrics

SHORT_FUND_NAMES = {
    "460300": "华泰柏瑞沪深300",
    "001052": "华夏中证500",
    "011860": "南方中证1000",
    "110026": "易方达创业板",
    "011614": "工银瑞信科创50",
    "012643": "招商中证红利",
    "050025": "博时标普500",
    "519981": "长信标普100",
    "096001": "大成标普500等权",
    "017641": "摩根标普500",
    "002610": "博时黄金",
    "003376": "广发国开债",
    "070009": "嘉实超短债",
    "006662": "易方达安悦超短债",
    "005992": "光大超短债",
}

WEEKDAYS_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _short_fund_name(code: str, full_name: str = "") -> str:
    clean_code = str(code or "").split(".")[0].strip()
    if clean_code in SHORT_FUND_NAMES:
        return SHORT_FUND_NAMES[clean_code]
    name = str(full_name or "").strip()
    for suffix in ("ETF联接A", "联接指数A", "指数A", "ETF联接", "联接A"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name or clean_code


def _weekday_cn(date_str: str) -> str:
    try:
        dt = datetime.strptime(str(date_str or "")[:10], "%Y-%m-%d")
        return WEEKDAYS_CN[dt.weekday()]
    except ValueError:
        return WEEKDAYS_CN[datetime.now().weekday()]


def _reconcile_current_pool_board(
    store: Store,
    pool: Dict[str, Any],
    strategy_cfg: Dict[str, Any],
    latest_decision: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Ensure the displayed valuation radar always reflects the active pool.json assets (e.g. V2.0 9 assets).

    If latest_decision was recorded under an earlier pool (such as V1.0 8-fund pool before upgrading),
    preserve today's real trade actions & intraday flags by fund code while computing fresh valuation
    metrics for all active pool funds from local SQLite NAV/PE caches.
    """
    funds = primary_funds(pool)
    existing_board = list((latest_decision or {}).get("board") or [])
    active_codes = [str(f["code"]) for f in funds]
    existing_codes = [str(r.get("code") or "") for r in existing_board]

    if existing_board and existing_codes == active_codes:
        return existing_board

    old_by_code = {str(r.get("code") or ""): r for r in existing_board if r.get("code")}
    buys_by_code: Dict[str, Dict[str, Any]] = {}
    for b in list((latest_decision or {}).get("buys") or []) + list((latest_decision or {}).get("rebalance_buys") or []):
        if b.get("code"):
            buys_by_code[str(b["code"])] = b
    sells_by_code = {
        str(s["code"]): s
        for s in ((latest_decision or {}).get("sells") or [])
        if s.get("code")
    }

    navs = {f["thscode"]: store.load_nav_series(f["thscode"]) for f in funds}
    pe5ys = {f["thscode"]: store.load_pe5y_series(f["thscode"]) for f in funds}
    bench_code = (pool.get("benchmark_primary") or {}).get("thscode", "")
    bench_dates = sorted(navs.get(bench_code, {}).keys())
    eval_date = (latest_decision or {}).get("eval_data_date") or (
        bench_dates[-1] if bench_dates else (latest_decision or {}).get("trade_date") or datetime.now().strftime("%Y-%m-%d")
    )
    ma_window = int(strategy_cfg.get("ma_window", 60))
    jump_alert = float(strategy_cfg.get("pe5y_jump_alert_pct", 15.0))

    rebuilt: List[Dict[str, Any]] = []
    for f in funds:
        code = str(f["code"])
        thscode = f["thscode"]
        old_row = old_by_code.get(code)
        f_dates = sorted(navs.get(thscode, {}).keys())
        f_eligible = [d for d in f_dates if d <= eval_date]
        f_target = f_eligible[-1] if f_eligible else (f_dates[-1] if f_dates else eval_date)

        if f_dates and f_target in navs[thscode]:
            intraday_pct = old_row.get("intraday_pct") if old_row else None
            m = compute_fund_metrics(
                navs[thscode],
                pe5ys.get(thscode, {}),
                f_dates,
                f_target,
                ma_window=ma_window,
                intraday_pct=intraday_pct,
                use_pe5y=bool(f.get("has_pe5y", True)),
                pe5y_jump_alert=jump_alert,
            )
            status_label = _valuation_label(
                f["asset_class"],
                m["pe5y"],
                m["bias60_pct"],
                strategy_cfg,
                use_pe5y=bool(f.get("has_pe5y", True)),
                fund=f,
            )
        elif old_row:
            m = {
                "nav": old_row.get("nav"),
                "pe5y": old_row.get("pe5y"),
                "bias60_pct": old_row.get("bias60_pct", 0.0),
                "intraday_pct": old_row.get("intraday_pct"),
                "pe5y_jump_alert": old_row.get("pe5y_jump_alert", False),
            }
            status_label = old_row.get("status_label", "合理")
        else:
            m = {"nav": None, "pe5y": None, "bias60_pct": 0.0, "intraday_pct": None, "pe5y_jump_alert": False}
            status_label = "存钱罐" if f["asset_class"] == "short_bond" else "合理"

        buy_item = buys_by_code.get(code)
        sell_item = sells_by_code.get(code)
        if old_row and old_row.get("today_action"):
            today_action = old_row["today_action"]
            buy_amount = old_row.get("buy_amount")
            multiplier = old_row.get("multiplier")
            intraday_blocked = bool(old_row.get("intraday_blocked"))
        elif buy_item:
            amt = float(buy_item.get("amount", 100.0))
            mult = float(buy_item.get("multiplier", 1.0))
            today_action = f"存入 {amt:.0f}元" if buy_item.get("is_piggybank") else f"买入 {amt:.0f}元"
            buy_amount = amt
            multiplier = mult
            intraday_blocked = False
        elif sell_item:
            today_action = "抽弹药" if sell_item.get("sell_kind") == "piggybank_reload" else "减仓20%"
            buy_amount = None
            multiplier = None
            intraday_blocked = False
        else:
            today_action = "观望"
            buy_amount = None
            multiplier = None
            intraday_blocked = False

        rebuilt.append(
            {
                "thscode": thscode,
                "code": code,
                "name": f["name"],
                "track_name": f["track_name"],
                "asset_class": f["asset_class"],
                "nav": m.get("nav"),
                "pe5y": m.get("pe5y"),
                "bias60_pct": m.get("bias60_pct"),
                "intraday_pct": m.get("intraday_pct"),
                "intraday_blocked": intraday_blocked,
                "pe5y_jump_alert": bool(m.get("pe5y_jump_alert")),
                "status_label": status_label,
                "today_action": today_action,
                "buy_amount": buy_amount,
                "multiplier": multiplier,
            }
        )
    return rebuilt


def _compute_market_pulse(board: List[Dict[str, Any]], date_str: str) -> Dict[str, Any]:
    eq_pes = [
        float(b["pe5y"])
        for b in board
        if b.get("asset_class") == "equity" and b.get("pe5y") is not None
    ]
    avg_pe5y = round(sum(eq_pes) / len(eq_pes), 1) if eq_pes else None
    if avg_pe5y is None:
        temp_label = "等待更新"
    elif avg_pe5y < 30.0:
        temp_label = "偏冷 · 机会较多"
    elif avg_pe5y < 50.0:
        temp_label = "微凉 · 适合低吸"
    elif avg_pe5y < 70.0:
        temp_label = "适中 · 挑便宜买"
    else:
        temp_label = "偏热 · 严防追高"

    return {
        "equity_avg_pe5y": avg_pe5y,
        "temperature_label": temp_label,
        "cheap_count": sum(1 for b in board if b.get("status_label") in ("很便宜", "偏便宜")),
        "fair_count": sum(1 for b in board if b.get("status_label") in ("中等", "合理")),
        "expensive_count": sum(1 for b in board if b.get("status_label") in ("偏贵", "偏高")),
        "weekday_cn": _weekday_cn(date_str),
    }


def _track_asset_class_map(pool: Dict[str, Any]) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    for track in pool.get("tracks", []):
        ac = track.get("asset_class", "equity")
        primary = track.get("primary") or {}
        if primary.get("code"):
            mapping[str(primary["code"])] = ac
        for bk in track.get("backups", []) or []:
            if bk.get("code"):
                mapping[str(bk["code"])] = ac
    return mapping


INDEX_TRACK_FALLBACK = {
    "460300": "沪深300",
    "001052": "中证500",
    "011860": "中证1000",
    "110026": "创业板",
    "011614": "科创50",
    "012643": "中证红利",
    "050025": "标普500",
    "519981": "标普500",
    "096001": "标普500",
    "017641": "标普500",
    "002610": "黄金",
    "003376": "国开债",
    "070009": "超短债",
    "006662": "超短债",
    "005992": "超短债",
}


def _track_name_map(pool: Dict[str, Any]) -> Dict[str, str]:
    mapping: Dict[str, str] = dict(INDEX_TRACK_FALLBACK)
    for track in pool.get("tracks", []):
        t_name = str(track.get("track_name") or "").strip()
        if not t_name:
            continue
        primary = track.get("primary") or {}
        if primary.get("code"):
            mapping[str(primary["code"])] = t_name
        for bk in track.get("backups", []) or []:
            if bk.get("code"):
                mapping[str(bk["code"])] = t_name
    return mapping


def _std_track_name(code: str, track_name: str, track_map: Dict[str, str]) -> str:
    if track_name and str(track_name).strip():
        return str(track_name).strip()
    clean_code = str(code or "").split(".")[0].strip()
    return track_map.get(clean_code, clean_code or "指数")


def _build_calendar_days(
    all_daily_series: List[Dict[str, Any]],
    decisions: List[Dict[str, Any]],
    track_map: Dict[str, str],
) -> List[Dict[str, Any]]:
    series_map = {str(item["date"]): item for item in all_daily_series if item.get("date")}
    live_decs = [d for d in decisions if (d.get("_meta") or {}).get("mode") == "live"]
    source_decs = live_decs if live_decs else decisions[:30]
    dec_map: Dict[str, Dict[str, Any]] = {}
    for d in source_decs:
        td = str(d.get("trade_date") or "").strip()
        if td and td not in dec_map:
            dec_map[td] = d

    all_dates = sorted(set(series_map.keys()) | set(dec_map.keys()))
    result: List[Dict[str, Any]] = []
    for d_str in all_dates:
        s = series_map.get(d_str)
        dec = dec_map.get(d_str)

        action_badge = "--"
        action_detail = "等待当日策略记录"
        buy_amount = 0.0
        buy_count = 0
        blocked_count = 0
        if dec:
            buys = list(dec.get("buys") or []) + list(dec.get("rebalance_buys") or [])
            sells = list(dec.get("sells") or [])
            blocked = list(dec.get("intraday_blocked") or [])
            buy_count = int(dec.get("daily_buy_count") or len(buys))
            buy_amount = round(float(dec.get("total_buy_amount") or 0.0), 2)
            blocked_count = len(blocked)

            only_piggy = len(buys) == 1 and bool(buys[0].get("is_piggybank"))
            if sells:
                has_non_reload = any(x.get("sell_kind") != "piggybank_reload" for x in sells)
                action_badge = "止盈" if has_non_reload else "抽弹药"
            elif blocked_count > 0:
                action_badge = "拦截"
            elif only_piggy:
                action_badge = "存短债"
            elif buy_count > 0:
                action_badge = f"买{int(round(buy_amount))}" if buy_amount > 0 else f"买{buy_count}"
            else:
                action_badge = "观望"

            parts: List[str] = []
            if buys:
                names = [_std_track_name(b.get("code", ""), b.get("track_name", ""), track_map) for b in buys]
                parts.append(f"买入 {' + '.join(names)}（共 {buy_amount:.0f} 元）")
            if sells:
                s_names = [_std_track_name(x.get("code", ""), x.get("track_name", ""), track_map) for x in sells]
                parts.append(f"止盈减仓 {' + '.join(s_names)}")
            if blocked:
                b_names = [_std_track_name(x.get("code", ""), x.get("track_name", ""), track_map) for x in blocked]
                parts.append(f"{'、'.join(b_names)} 盘中急拉防追高跳过")
            if not parts:
                parts.append("全池不在低估区，0 元管住手观望")
            action_detail = "；".join(parts)

        result.append(
            {
                "date": d_str,
                "daily_profit": s["daily_profit"] if s else None,
                "daily_return_delta": s["daily_return_delta"] if s else None,
                "cum_profit": s["cum_profit"] if s else None,
                "return_pct": s["return_pct"] if s else None,
                "alpha_delta": s.get("alpha_delta") if s else None,
                "action_badge": action_badge,
                "action_detail": action_detail,
                "buy_count": buy_count,
                "buy_amount": buy_amount,
                "blocked_count": blocked_count,
                "has_pnl": s is not None,
            }
        )
    return result


def _is_valid_live_order(order: Dict[str, Any]) -> bool:
    """Return True if an order is an effective live order (excluding failed, cancelled, or dry-run)."""
    status_str = str(order.get("status") or "").strip()
    status_upper = status_str.upper()
    if status_upper in ("FAILED", "CANCELLED", "DRY_RUN_READY") or "DRY_RUN" in status_upper:
        return False
    if "撤单" in status_str or "失败" in status_str:
        return False
    return float(order.get("amount") or 0.0) > 0.0


def _is_confirmed_order(order: Dict[str, Any]) -> bool:
    """Return True if an order has been confirmed by the fund company."""
    status_str = str(order.get("status") or "").strip()
    return status_str.upper() == "CONFIRMED" or "确认成功" in status_str


def _compute_returns_summary(
    live_curve: List[Dict[str, Any]],
    holdings: List[Dict[str, Any]],
    total_profit: float,
    live_ret_pct: float,
) -> Dict[str, Any]:
    has_data = len(live_curve) > 0
    latest_pt = live_curve[-1] if live_curve else None
    latest_date = latest_pt["trade_date"] if latest_pt else None

    if holdings:
        eff_profit = round(float(total_profit), 2)
        eff_ret = round(float(live_ret_pct), 2)
    elif latest_pt:
        eff_profit = round(
            float(latest_pt.get("portfolio_value") or 0.0) - float(latest_pt.get("invested_cum") or 0.0), 2
        )
        eff_ret = round(float(latest_pt.get("return_pct") or 0.0), 2)
    else:
        eff_profit = 0.0
        eff_ret = 0.0

    daily_series: List[Dict[str, Any]] = []
    prev_cum_profit = 0.0
    prev_ret = 0.0
    prev_hs_ret = 0.0
    win_days = 0
    loss_days = 0
    flat_days = 0

    for pt in live_curve:
        cum_profit = round(float(pt.get("portfolio_value") or 0.0) - float(pt.get("invested_cum") or 0.0), 2)
        ret = float(pt.get("return_pct") or 0.0)
        hs_ret = float(pt.get("bench_hs300_return_pct") or 0.0)
        d_profit = round(cum_profit - prev_cum_profit, 2)
        d_ret = round(ret - prev_ret, 2)
        d_hs = round(hs_ret - prev_hs_ret, 2)
        alpha_delta = round(d_ret - d_hs, 2)
        if d_profit > 0:
            win_days += 1
        elif d_profit < 0:
            loss_days += 1
        else:
            flat_days += 1
        daily_series.append(
            {
                "date": pt["trade_date"],
                "daily_profit": d_profit,
                "cum_profit": cum_profit,
                "return_pct": round(ret, 2),
                "daily_return_delta": d_ret,
                "alpha_delta": alpha_delta,
            }
        )
        prev_cum_profit = cum_profit
        prev_ret = ret
        prev_hs_ret = hs_ret

    max_drawdown_pct = 0.0
    if len(live_curve) >= 2:
        peak = -1e18
        mdd = 0.0
        for pt in live_curve:
            nav_idx = 1.0 + float(pt.get("return_pct") or 0.0) / 100.0
            if nav_idx > peak:
                peak = nav_idx
            if peak > 0:
                dd = (nav_idx / peak - 1.0) * 100.0
                if dd < mdd:
                    mdd = dd
        max_drawdown_pct = round(mdd, 2)

    active_days = win_days + loss_days
    win_rate_pct = round(win_days / active_days * 100.0, 1) if active_days > 0 else None

    last_5d_pct = (
        round(float(live_curve[-1].get("return_pct") or 0.0) - float(live_curve[-5].get("return_pct") or 0.0), 2)
        if len(live_curve) >= 5
        else None
    )
    last_20d_pct = (
        round(float(live_curve[-1].get("return_pct") or 0.0) - float(live_curve[-20].get("return_pct") or 0.0), 2)
        if len(live_curve) >= 20
        else None
    )
    ytd_pct = None
    if latest_date:
        cur_year = str(latest_date)[:4]
        ytd_pts = [pt for pt in live_curve if str(pt.get("trade_date") or "")[:4] == cur_year]
        prev_pts = [pt for pt in live_curve if str(pt.get("trade_date") or "")[:4] < cur_year]
        if ytd_pts:
            baseline = float(prev_pts[-1].get("return_pct") or 0.0) if prev_pts else 0.0
            ytd_pct = round(float(ytd_pts[-1].get("return_pct") or 0.0) - baseline, 2)

    fund_contributions = [
        {
            "code": str(h.get("code") or ""),
            "track_name": str(h.get("track_name") or ""),
            "short_name": h.get("short_name") or _short_fund_name(str(h.get("code") or ""), str(h.get("name") or "")),
            "profit": round(float(h.get("profit") or 0.0), 2),
            "profit_pct": round(float(h.get("profit_pct") or 0.0), 2),
            "market_value": round(float(h.get("market_value") or 0.0), 2),
        }
        for h in sorted(holdings, key=lambda x: float(x.get("profit") or 0.0), reverse=True)
    ]

    return {
        "has_data": has_data,
        "live_days": len(live_curve),
        "latest_date": latest_date,
        "total_profit": eff_profit,
        "total_return_pct": eff_ret,
        "daily_profit": daily_series[-1]["daily_profit"] if daily_series else None,
        "daily_return_delta": daily_series[-1]["daily_return_delta"] if daily_series else None,
        "alpha_vs_hs300_pct": (
            round(float(latest_pt.get("return_pct") or 0.0) - float(latest_pt.get("bench_hs300_return_pct") or 0.0), 2)
            if latest_pt
            else None
        ),
        "alpha_vs_eq_pct": (
            round(float(latest_pt.get("return_pct") or 0.0) - float(latest_pt.get("bench_eq_return_pct") or 0.0), 2)
            if latest_pt
            else None
        ),
        "max_drawdown_pct": max_drawdown_pct,
        "win_days": win_days,
        "loss_days": loss_days,
        "flat_days": flat_days,
        "win_rate_pct": win_rate_pct,
        "periods": {
            "last_5d_pct": last_5d_pct,
            "last_20d_pct": last_20d_pct,
            "ytd_pct": ytd_pct,
            "since_inception_pct": eff_ret if has_data else None,
        },
        "daily_calendar": daily_series[-14:],
        "all_daily_series": daily_series,
        "fund_contributions": fund_contributions,
    }


def build_and_write_outputs(
    store: Store,
    pool: Dict[str, Any],
    strategy_cfg: Dict[str, Any],
    backtest_data: Dict[str, Any],
    latest_decision: Optional[Dict[str, Any]] = None,
    live_holdings: Optional[List[Dict[str, Any]]] = None,
    mode: str = "dry-run",
) -> Dict[str, Path]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    reports_dir = DATA_DIR / "daily_reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    decisions = store.list_decisions(limit=200)
    if not latest_decision and decisions:
        latest_decision = decisions[0]

    orders = store.list_orders(limit=10000)
    live_curve = store.load_live_curve()
    funds = primary_funds(pool)
    asset_map = _track_asset_class_map(pool)
    track_map = _track_name_map(pool)

    # Compute live KPIs cleanly (never expose account IDs, bank cards, or total wallet cash)
    raw_holdings = live_holdings if live_holdings is not None else []
    holdings: List[Dict[str, Any]] = []
    for h in raw_holdings:
        item = dict(h)
        mv = float(item.get("market_value") or 0.0)
        shares = float(item.get("shares") or 0.0)
        if mv <= 0 and shares <= 0:
            continue
        code = str(item.get("code") or "")
        profit = float(item.get("profit") or 0.0)
        raw_pct = float(item.get("profit_pct") or 0.0)
        cost = mv - profit
        if cost > 0:
            norm_pct = round(profit / cost * 100.0, 2)
        elif abs(raw_pct) <= 1.0 and raw_pct != 0.0:
            norm_pct = round(raw_pct * 100.0, 2)
        else:
            norm_pct = round(raw_pct, 2)
        item["profit_pct"] = norm_pct
        item["track_name"] = _std_track_name(code, str(item.get("track_name") or ""), track_map)
        item["short_name"] = _short_fund_name(code, str(item.get("name") or ""))
        item["asset_class"] = asset_map.get(code, "equity")
        holdings.append(item)

    total_mv = round(sum(float(h.get("market_value") or 0.0) for h in holdings), 2)
    total_profit = round(sum(float(h.get("profit") or 0.0) for h in holdings), 2)

    today_str = datetime.now().strftime("%Y-%m-%d")
    valid_live_orders = [o for o in orders if _is_valid_live_order(o)]
    in_transit_orders: List[Dict[str, Any]] = []
    if mode == "live":
        for o in valid_live_orders:
            if str(o.get("side") or "").upper() == "BUY" and not _is_confirmed_order(o):
                in_transit_orders.append(
                    {
                        "trade_date": o.get("trade_date", ""),
                        "fund_code": o["fund_code"],
                        "fund_name": o["fund_name"],
                        "short_name": _short_fund_name(o["fund_code"], o["fund_name"]),
                        "asset_class": asset_map.get(str(o["fund_code"]), "equity"),
                        "amount": round(float(o.get("amount") or 0.0), 2),
                        "status": str(o.get("status") or "") or "已受理",
                    }
                )
    in_transit_amount = round(sum(o["amount"] for o in in_transit_orders), 2)

    # Prefer net invested amounts from effective live orders to avoid share-rounding drift (e.g. 500.01 vs 500.00).
    if valid_live_orders:
        confirmed_buy = sum(
            float(o.get("amount") or 0.0)
            for o in valid_live_orders
            if str(o.get("side") or "").upper() == "BUY" and _is_confirmed_order(o)
        )
        confirmed_sell = sum(
            float(o.get("amount") or 0.0)
            for o in valid_live_orders
            if str(o.get("side") or "").upper() == "SELL" and _is_confirmed_order(o)
        )
        total_buy = sum(
            float(o.get("amount") or 0.0)
            for o in valid_live_orders
            if str(o.get("side") or "").upper() == "BUY"
        )
        total_sell = sum(
            float(o.get("amount") or 0.0)
            for o in valid_live_orders
            if str(o.get("side") or "").upper() == "SELL"
        )
        confirmed_invested = round(max(0.0, confirmed_buy - confirmed_sell), 2)
        total_invested = round(max(0.0, total_buy - total_sell), 2)
    else:
        confirmed_invested = round(max(0.0, total_mv - total_profit), 2)
        total_invested = round(confirmed_invested + in_transit_amount, 2)

    live_ret_pct = round((total_profit / confirmed_invested * 100.0), 2) if confirmed_invested > 0 else 0.0
    total_assets = round(total_mv + in_transit_amount, 2)

    # Compute asset-class allocation combining confirmed holdings and today's in-transit orders
    alloc_buckets = {"equity": 0.0, "gold": 0.0, "bond": 0.0, "short_bond": 0.0}
    for h in holdings:
        ac = h.get("asset_class", "equity")
        alloc_buckets[ac if ac in alloc_buckets else "equity"] += float(h.get("market_value") or 0.0)
    for o in in_transit_orders:
        ac = o.get("asset_class", "equity")
        alloc_buckets[ac if ac in alloc_buckets else "equity"] += float(o.get("amount") or 0.0)

    equity_amount = round(alloc_buckets["equity"], 2)
    gold_amount = round(alloc_buckets["gold"], 2)
    bond_amount = round(alloc_buckets["bond"], 2)
    short_bond_amount = round(alloc_buckets["short_bond"], 2)
    gold_bond_amount = round(gold_amount + bond_amount, 2)
    defensive_amount = round(gold_amount + bond_amount + short_bond_amount, 2)
    alloc_total = equity_amount + defensive_amount
    allocation = {
        "equity_amount": equity_amount,
        "gold_amount": gold_amount,
        "bond_amount": bond_amount,
        "short_bond_amount": short_bond_amount,
        "gold_bond_amount": gold_bond_amount,
        "defensive_amount": defensive_amount,
        "equity_pct": round(equity_amount / alloc_total * 100.0, 1) if alloc_total > 0 else 0.0,
        "gold_bond_pct": round(gold_bond_amount / alloc_total * 100.0, 1) if alloc_total > 0 else 0.0,
        "short_bond_pct": round(short_bond_amount / alloc_total * 100.0, 1) if alloc_total > 0 else 0.0,
        "defensive_pct": round(defensive_amount / alloc_total * 100.0, 1) if alloc_total > 0 else 0.0,
        "defensive_target_pct": round(float(strategy_cfg.get("defensive_target_weight", 0.30)) * 100.0, 1),
        "defensive_max_pct": round(float(strategy_cfg.get("defensive_max_weight", 0.40)) * 100.0, 1),
        "in_transit_orders": in_transit_orders,
    }

    live_decisions = [d for d in decisions if (d.get("_meta") or {}).get("mode") == "live"]
    live_order_count = len(valid_live_orders)
    skip_days_count = sum(1 for d in live_decisions if int(d.get("daily_buy_count") or 0) == 0)
    buy_days_count = len({d.get("trade_date") for d in live_decisions if d.get("trade_date") and int(d.get("daily_buy_count") or 0) > 0})
    live_days = max(len(live_curve), len({d.get("trade_date") for d in live_decisions if d.get("trade_date")}))
    intraday_blocked_count = (
        sum(len(d.get("intraday_blocked") or []) for d in live_decisions)
        if live_decisions
        else len((latest_decision or {}).get("intraday_blocked") or [])
    )
    rebalance_count = sum(len(d.get("sells") or []) for d in live_decisions)

    # Single-track concentration check across confirmed holdings + today's in-transit orders
    track_amounts: Dict[str, float] = {}
    for h in holdings:
        t_name = _std_track_name(str(h.get("code") or ""), str(h.get("track_name") or ""), track_map)
        track_amounts[t_name] = track_amounts.get(t_name, 0.0) + float(h.get("market_value") or 0.0)
    for o in in_transit_orders:
        t_name = _std_track_name(str(o.get("fund_code") or ""), "", track_map)
        track_amounts[t_name] = track_amounts.get(t_name, 0.0) + float(o.get("amount") or 0.0)
    max_single_track = None
    if track_amounts and alloc_total > 0:
        top_name, top_amt = max(track_amounts.items(), key=lambda kv: kv[1])
        max_single_track = {
            "track_name": top_name,
            "amount": round(top_amt, 2),
            "pct": round(top_amt / alloc_total * 100.0, 1),
        }

    discipline = {
        "live_trading_days": live_days,
        "buy_days_count": buy_days_count,
        "skip_days_count": skip_days_count,
        "intraday_blocked_count": intraday_blocked_count,
        "rebalance_count": rebalance_count,
        "max_single_track": max_single_track,
    }

    today_pending_amt = float((latest_decision or {}).get("total_buy_amount") or 0.0)
    bt_summary = backtest_data.get("summary") or {}
    bt_series = backtest_data.get("series") or []

    board = _reconcile_current_pool_board(store, pool, strategy_cfg, latest_decision)
    if latest_decision is not None:
        latest_decision = dict(latest_decision)
        latest_decision["board"] = board
    market_pulse = _compute_market_pulse(board, (latest_decision or {}).get("trade_date") or today_str)
    returns_summary = _compute_returns_summary(live_curve, holdings, total_profit, live_ret_pct)
    returns_summary["calendar_days"] = _build_calendar_days(
        returns_summary.get("all_daily_series") or [], decisions, track_map
    )

    generated_at = datetime.now().isoformat(timespec="seconds")
    risk_summary = {
        "valuation_alerts": (latest_decision or {}).get("valuation_alerts") or [],
        "intraday_blocked": (latest_decision or {}).get("intraday_blocked") or [],
        "eval_data_date": (latest_decision or {}).get("eval_data_date") or (latest_decision or {}).get("trade_date"),
        "generated_at": generated_at,
        "latest_curve_date": live_curve[-1]["trade_date"] if live_curve else None,
    }

    payload = {
        "generated_at": generated_at,
        "mode": mode,
        "strategy_version": str(strategy_cfg.get("version", "2.0")),
        "pool_count": len(funds),
        "rules_summary": strategy_cfg.get("plain_summary", ""),
        "unit_amount": strategy_cfg.get("unit_amount", 100.0),
        "max_daily_funds": strategy_cfg.get("max_daily_funds", 3),
        "max_daily_budget": strategy_cfg.get("max_daily_budget", 300.0),
        "market_pulse": market_pulse,
        "allocation": allocation,
        "discipline": discipline,
        "risk_summary": risk_summary,
        "returns_summary": returns_summary,
        "kpis": {
            "has_live_curve": len(live_curve) > 0,
            "live_days": live_days,
            "confirmed_invested": confirmed_invested,
            "total_invested": total_invested,
            "total_market_value": total_mv,
            "in_transit_amount": in_transit_amount,
            "total_assets": total_assets,
            "total_profit": total_profit,
            "total_return_pct": live_ret_pct,
            "live_order_count": live_order_count,
            "skip_days_count": skip_days_count,
            "today_action_amount": today_pending_amt,
            "today_buy_count": (latest_decision or {}).get("daily_buy_count", 0),
        },
        "latest_decision": latest_decision,
        "live_curve": live_curve,
        "backtest": {
            "summary": bt_summary,
            "series": bt_series,
        },
        "holdings": holdings,
        "recent_orders": [
            {
                "trade_date": o["trade_date"],
                "fund_code": o["fund_code"],
                "fund_name": o["fund_name"],
                "short_name": _short_fund_name(o["fund_code"], o["fund_name"]),
                "side": o["side"],
                "amount": o["amount"],
                "status": o["status"],
            }
            for o in orders[:30]
        ],
        "recent_decisions": [
            {
                "trade_date": d["trade_date"],
                "mode": (d.get("_meta") or {}).get("mode", "dry-run"),
                "headline": d["headline"],
                "daily_buy_count": d["daily_buy_count"],
                "total_buy_amount": d["total_buy_amount"],
                "buys": [
                    {
                        "code": b.get("code"),
                        "track_name": b.get("track_name"),
                        "short_name": _short_fund_name(b.get("code", ""), b.get("name", "")),
                        "amount": b.get("amount"),
                    }
                    for b in (d.get("buys") or [])
                ],
            }
            for d in decisions[:30]
        ],
        "pool_overview": [
            {
                "track_name": f["track_name"],
                "code": f["code"],
                "name": f["name"],
                "short_name": _short_fund_name(f["code"], f["name"]),
                "company": f.get("company", ""),
                "asset_class": f["asset_class"],
                "min_buy": f["min_buy"],
                "risk_level": f["risk_level"],
            }
            for f in funds
        ],
    }

    dash_path = DATA_DIR / "dashboard.json"
    dash_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    out_paths = {"dashboard": dash_path}
    if latest_decision and latest_decision.get("trade_date"):
        d_str = latest_decision["trade_date"]
        rep_path = reports_dir / f"{d_str}.json"
        rep_payload = {
            "trade_date": d_str,
            "mode": mode,
            "headline": latest_decision["headline"],
            "buys": latest_decision["buys"],
            "rebalance_buys": latest_decision["rebalance_buys"],
            "sells": latest_decision["sells"],
            "board": latest_decision["board"],
            "kpis": payload["kpis"],
            "backtest_summary": bt_summary,
        }
        rep_path.write_text(json.dumps(rep_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        out_paths["daily_report"] = rep_path

    return out_paths
