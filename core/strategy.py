"""Stateless, plain-language V2.0 investment decision engine (9-asset + valuation multipliers + piggybank)."""

import math
from typing import Any, Dict, List, Optional, Tuple


def compute_fund_metrics(
    nav_series: Dict[str, float],
    pe5y_series: Dict[str, float],
    ordered_dates: List[str],
    target_date: str,
    ma_window: int = 60,
    intraday_pct: Optional[float] = None,
    use_pe5y: bool = True,
    pe5y_max_jump: float = 30.0,
    pe5y_jump_alert: float = 15.0,
) -> Optional[Dict[str, Any]]:
    """Compute valuation percentile and 60-day MA bias for one fund on target_date."""
    if target_date not in nav_series:
        return None
    try:
        idx = ordered_dates.index(target_date)
    except ValueError:
        return None
    if idx + 1 < ma_window:
        return None

    window_dates = ordered_dates[idx - ma_window + 1 : idx + 1]
    prices = [nav_series[d] for d in window_dates if d in nav_series]
    if len(prices) < ma_window:
        return None

    last_nav = prices[-1]
    est_nav = last_nav * (1.0 + intraday_pct / 100.0) if intraday_pct is not None else last_nav
    ma60 = sum(prices) / float(len(prices))
    bias60_pct = (est_nav / ma60 - 1.0) * 100.0

    # Find latest available PE5Y on or before target_date (within 3 trading days)
    pe5y = None
    pe5y_date_idx = None
    if use_pe5y:
        for back in range(0, 4):
            if idx - back >= 0:
                d_check = ordered_dates[idx - back]
                if d_check in pe5y_series:
                    pe5y = pe5y_series[d_check]
                    pe5y_date_idx = idx - back
                    break

    prev_pe5y = None
    pe5y_delta = None
    pe5y_anomaly = False
    pe5y_jump_alert_triggered = False
    if use_pe5y and pe5y is not None and pe5y_date_idx is not None:
        raw_pe5y = pe5y
        for j in range(pe5y_date_idx - 1, max(-1, pe5y_date_idx - 10), -1):
            d_prev = ordered_dates[j]
            if d_prev in pe5y_series:
                prev_pe5y = pe5y_series[d_prev]
                break
        if prev_pe5y is not None:
            pe5y_delta = round(raw_pe5y - prev_pe5y, 2)
            if abs(pe5y_delta) > pe5y_jump_alert:
                pe5y_jump_alert_triggered = True
            if abs(pe5y_delta) > pe5y_max_jump:
                pe5y_anomaly = True
                if raw_pe5y < prev_pe5y - pe5y_max_jump:
                    # Suppress suspicious sudden cliff-drop glitch so strategy falls back to 60-day MA bias
                    pe5y = None

    return {
        "last_nav": round(last_nav, 4),
        "est_nav": round(est_nav, 4),
        "ma60": round(ma60, 4),
        "bias60_pct": round(bias60_pct, 2),
        "pe5y": round(pe5y, 2) if pe5y is not None else None,
        "pe5y_prev": round(prev_pe5y, 2) if prev_pe5y is not None else None,
        "pe5y_delta": pe5y_delta,
        "pe5y_jump_alert": pe5y_jump_alert_triggered,
        "pe5y_anomaly": pe5y_anomaly,
        "intraday_pct": round(intraday_pct, 2) if intraday_pct is not None else None,
    }


def equity_multiplier(base_score: float, bias60: float, cfg: Dict[str, Any]) -> Tuple[float, str]:
    """Compute discrete valuation multiplier (1.0x / 1.5x / 2.0x) for an eligible equity candidate."""
    if not cfg.get("use_multiplier", False):
        return 1.0, "1.0x"
    t2_score = float(cfg.get("mult_2x_score", 20.0))
    t2_bias = float(cfg.get("mult_2x_bias", -6.0))
    t15_score = float(cfg.get("mult_15x_score", 35.0))
    t15_bias = float(cfg.get("mult_15x_bias", -3.0))
    strong_th = float(cfg.get("equity_pe_strong_threshold", 35.0))

    if base_score < t2_score or (base_score < strong_th and bias60 <= t2_bias):
        return 2.0, "2.0x"
    if base_score < t15_score or bias60 <= t15_bias:
        return 1.5, "1.5x"
    return 1.0, "1.0x"


def _valuation_label(
    asset_class: str,
    pe5y: Optional[float],
    bias60: float,
    cfg: Dict[str, Any],
    use_pe5y: bool = True,
    fund: Optional[Dict[str, Any]] = None,
) -> str:
    if asset_class == "short_bond":
        return "存钱罐"
    if asset_class == "equity":
        if use_pe5y and pe5y is not None:
            if pe5y < cfg["equity_pe_strong_threshold"]:
                return "很便宜"
            if pe5y < cfg["equity_pe_buy_threshold"]:
                return "偏便宜"
            if pe5y >= cfg["rebalance_pe_threshold"]:
                return "偏贵"
            return "中等"
        f_obj = fund or {}
        strong_b = float(f_obj.get("strong_bias_override", cfg.get("equity_bias60_strong_threshold", -6.0)))
        buy_b = float(f_obj.get("buy_bias_override", cfg.get("equity_bias60_buy_threshold", -3.0)))
        reb_b = float(f_obj.get("rebalance_bias_override", cfg.get("equity_bias60_rebalance_threshold", 10.0)))
        if bias60 < strong_b:
            return "很便宜"
        if bias60 < buy_b:
            return "偏便宜"
        if bias60 >= reb_b:
            return "偏贵"
        return "中等"
    if asset_class == "gold" and cfg.get("enable_gold_rebalance", False):
        gold_reb_b = float(cfg.get("gold_rebalance_bias_pct", 8.0))
        if bias60 >= gold_reb_b:
            return "偏贵"
    max_b = cfg["max_bias60_pct"].get(asset_class, 3.0)
    if bias60 <= 0:
        return "偏便宜"
    if bias60 <= max_b:
        return "合理"
    return "偏高"


def evaluate_day(
    trade_date: str,
    funds: List[Dict[str, Any]],
    metrics_by_code: Dict[str, Dict[str, Any]],
    holdings_value: Dict[str, float],
    last_rebal_gap_days: Dict[str, int],
    pending_rebal_cash: float,
    cfg: Dict[str, Any],
    eligible_sell_value: Optional[Dict[str, float]] = None,
    expected_sell_fee_rates: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Pure V2.0 strategy evaluation for one trading day.

    Rules (plain language):
    1. Take-profit & gold overbought trim (FIFO >= 7-day penalty-free guard):
       - Equity: PE5Y >= 75% (with bias60 > 0), or non-PE bias60 >= threshold, or weight >= 25% (with bias60 > 2%) -> sell 20%.
       - Gold (if enabled): bias60 >= +8%, or weight >= 25% (with bias60 > +3%) -> sell 20%.
    2. Cheap equities (A-share PE5Y < 50% / non-PE bias60 < buy_bias, bias60 <= +5%, intraday <= +2%, weight < 25%):
       - Assign discrete multiplier 1.0x / 1.5x / 2.0x (100 / 150 / 200 RMB).
       - Buy cheapest 1st; if 2nd cheapest also has score < 35%, buy 2nd; total new cash capped at max_daily_budget (300 RMB).
    3. Defensive gold/bond (bias60 <= threshold):
       - If defensive weight < 30%, or (0 buys today and defensive < 40%), buy calmer 1 (100 RMB).
    4. Short-bond piggybank (if enabled):
       - When 0 buys today and piggybank weight < 30%, save 100 RMB in short_bond so daily saving never stalls.
       - When equities enter deep discount (score < 35%) and piggybank >= 200 RMB (cooldown >= 5d),
         redeem 25% of >=7d short_bond (0 fee, 100-RMB multiples) to reload into cheap equities.
    5. Settled rebalance/reload cash (>= 100 RMB) rotates in 100-RMB units into today's cheapest target(s) or piggybank.
    """
    unit = float(cfg["unit_amount"])
    max_funds = int(cfg["max_daily_funds"])
    max_daily_budget = float(cfg.get("max_daily_budget", unit * max_funds))
    total_val = sum(holdings_value.get(f["thscode"], 0.0) for f in funds)
    weights = {
        f["thscode"]: (holdings_value.get(f["thscode"], 0.0) / total_val if total_val > 0 else 0.0)
        for f in funds
    }
    def_weight = sum(
        weights.get(f["thscode"], 0.0) for f in funds if f["asset_class"] in ("gold", "bond", "short_bond")
    )

    # 1. Check Rebalance Sells (equity + optional gold, FIFO >= 7-day penalty-free guard)
    reb_bias_th = float(cfg.get("equity_bias60_rebalance_threshold", 10.0))
    min_hold_days = int(cfg.get("rebalance_min_hold_days", 7))
    min_sell_amt = float(cfg.get("rebalance_min_sell_amount", 100.0))
    gold_rebal = bool(cfg.get("enable_gold_rebalance", False))
    gold_rebal_bias = float(cfg.get("gold_rebalance_bias_pct", 8.0))
    gold_weight_cap = float(cfg.get("gold_weight_cap", 0.25))

    sells: List[Dict[str, Any]] = []
    blocked_sells: List[Dict[str, Any]] = []
    for f in funds:
        cls = f["asset_class"]
        if cls != "equity" and not (gold_rebal and cls == "gold"):
            continue
        code = f["thscode"]
        m = metrics_by_code.get(code)
        val = holdings_value.get(code, 0.0)
        if not m or val < float(cfg["rebalance_min_holding_val"]):
            continue
        gap = last_rebal_gap_days.get(code, 999)
        if gap < int(cfg["rebalance_cooldown_days"]):
            continue

        over_pe = False
        over_bias = False
        over_wt = False
        over_gold_bias = False
        over_gold_wt = False
        f_reb_bias = float(f.get("rebalance_bias_override", reb_bias_th))

        if cls == "equity":
            use_pe = bool(f.get("has_pe5y", True))
            over_pe = (
                use_pe
                and m["pe5y"] is not None
                and m["pe5y"] >= float(cfg["rebalance_pe_threshold"])
                and m["bias60_pct"] > 0
            )
            over_bias = (not use_pe) and m["bias60_pct"] >= f_reb_bias
            over_wt = (
                total_val >= float(cfg["weight_cap_min_total_val"])
                and weights[code] >= float(cfg["rebalance_weight_threshold"])
                and m["bias60_pct"] > 2.0
            )
        elif cls == "gold" and gold_rebal:
            over_gold_bias = m["bias60_pct"] >= gold_rebal_bias
            over_gold_wt = (
                total_val >= float(cfg["weight_cap_min_total_val"])
                and weights[code] >= gold_weight_cap
                and m["bias60_pct"] > 3.0
            )

        if not (over_pe or over_bias or over_wt or over_gold_bias or over_gold_wt):
            continue

        raw_sell_amt = round(val * float(cfg["rebalance_trim_ratio"]), 2)
        fee_guard_applied = False
        sell_amt = raw_sell_amt
        if eligible_sell_value is not None and code in eligible_sell_value:
            avail_elig = round(max(0.0, float(eligible_sell_value[code])), 2)
            if avail_elig < raw_sell_amt:
                fee_guard_applied = True
            sell_amt = min(raw_sell_amt, avail_elig)
            if sell_amt < max(1.0, min_sell_amt):
                blocked_sells.append(
                    {
                        "thscode": code,
                        "code": f["code"],
                        "name": f["name"],
                        "track_name": f["track_name"],
                        "asset_class": cls,
                        "target_amount": raw_sell_amt,
                        "eligible_value": avail_elig,
                        "reason": f"触发减仓但满{min_hold_days}天免惩罚费可用仅{avail_elig:.2f}元（不足{min_sell_amt:.0f}元起卖），暂缓减仓规避1.5%惩罚费",
                    }
                )
                continue

        fee_rate = float((expected_sell_fee_rates or {}).get(code, 0.0))
        est_fee = round(sell_amt * fee_rate, 2)
        est_net = round(max(0.0, sell_amt - est_fee), 2)
        trim_pct_int = int(cfg["rebalance_trim_ratio"] * 100)
        if over_pe:
            reason = (
                f"近5年PE分位升至{m['pe5y']:.1f}%（高于{cfg['rebalance_pe_threshold']:.0f}%），"
                f"先卖出{trim_pct_int}%锁定利润，保留80%底仓"
            )
            sell_kind = "take_profit"
        elif over_bias:
            reason = (
                f"60日均线偏离升至{m['bias60_pct']:+.1f}%（高于+{f_reb_bias:.0f}%偏贵线），"
                f"先卖出{trim_pct_int}%锁定利润，保留80%底仓"
            )
            sell_kind = "take_profit"
        elif over_gold_bias:
            reason = (
                f"黄金60日均线偏离升至{m['bias60_pct']:+.1f}%（超+{gold_rebal_bias:.0f}%超涨线），"
                f"先卖出{trim_pct_int}%落袋，防高位大幅回吐"
            )
            sell_kind = "gold_rebalance"
        elif over_gold_wt:
            reason = (
                f"黄金占总仓位已达{weights[code]*100:.1f}%（超{gold_weight_cap*100:.0f}%上限且偏离{m['bias60_pct']:+.1f}%），"
                f"顺势减仓{trim_pct_int}%锁定利润"
            )
            sell_kind = "gold_rebalance"
        else:
            reason = (
                f"单只占总仓位已达{weights[code]*100:.1f}%（超{cfg['rebalance_weight_threshold']*100:.0f}%上限），"
                f"减仓{trim_pct_int}%防单只过重"
            )
            sell_kind = "take_profit"

        if eligible_sell_value is not None and code in eligible_sell_value:
            fee_note = f"仅卖满{min_hold_days}天份额规避1.5%惩罚费"
            if fee_rate > 0:
                fee_note += f"（预估赎回费率{fee_rate*100:.2f}%，约{est_fee:.2f}元）"
            else:
                fee_note += "（预估0赎回费）"
            reason = f"{reason}；{fee_note}"

        sells.append(
            {
                "thscode": code,
                "code": f["code"],
                "name": f["name"],
                "track_name": f["track_name"],
                "asset_class": cls,
                "sell_kind": sell_kind,
                "sell_amount": sell_amt,
                "sell_ratio": float(cfg["rebalance_trim_ratio"]),
                "est_fee_rate": round(fee_rate, 4),
                "est_fee": est_fee,
                "est_net_amount": est_net,
                "fee_guard_applied": fee_guard_applied,
                "reason": reason,
            }
        )

    # 2. Rank Equity Candidates (with intraday anti-chasing guard & dip preference)
    buy_bias_th = float(cfg.get("equity_bias60_buy_threshold", -3.0))
    strong_bias_th = float(cfg.get("equity_bias60_strong_threshold", -6.0))
    max_eq_bias = float(cfg["max_bias60_pct"]["equity"])
    max_intraday = float(cfg.get("max_intraday_buy_pct", 2.0))
    dip_bonus_th = float(cfg.get("intraday_dip_bonus_pct", -1.5))
    eq_cands = []
    intraday_blocked = []
    intraday_blocked_codes = set()
    for f in funds:
        if f["asset_class"] != "equity":
            continue
        code = f["thscode"]
        m = metrics_by_code.get(code)
        if not m:
            continue
        if total_val >= float(cfg["weight_cap_min_total_val"]) and weights[code] >= float(cfg["single_equity_weight_cap"]):
            continue
        use_pe = bool(f.get("has_pe5y", True))
        f_buy_b = float(f.get("buy_bias_override", buy_bias_th))
        f_strong_b = float(f.get("strong_bias_override", strong_bias_th))
        val_ok = False
        base_score = 0.0
        if use_pe:
            if m["pe5y"] is None:
                continue
            if m["pe5y"] < float(cfg["equity_pe_buy_threshold"]) and m["bias60_pct"] <= max_eq_bias:
                val_ok = True
                base_score = float(m["pe5y"])
        else:
            if m["bias60_pct"] < f_buy_b and m["bias60_pct"] <= max_eq_bias:
                val_ok = True
                base_score = round(
                    max(
                        0.0,
                        50.0 + (m["bias60_pct"] - f_buy_b) * (15.0 / max(0.5, f_buy_b - f_strong_b)),
                    ),
                    4,
                )
        if not val_ok:
            continue

        intraday = m.get("intraday_pct")
        if intraday is not None and float(intraday) > max_intraday:
            intraday_blocked_codes.add(code)
            intraday_blocked.append(
                {
                    "thscode": code,
                    "code": f["code"],
                    "track_name": f["track_name"],
                    "intraday_pct": round(float(intraday), 2),
                    "threshold": max_intraday,
                    "reason": f"{f['track_name']}盘中急拉{float(intraday):+.2f}%（超+{max_intraday:.1f}%防追高红线），今日跳过不追",
                }
            )
            continue

        dip_bonus = 5.0 if (intraday is not None and float(intraday) <= dip_bonus_th) else 0.0
        rank_score = round(base_score - dip_bonus, 4)
        eq_cands.append((rank_score, base_score, m["bias60_pct"], f, m, use_pe, f_buy_b, f_strong_b))
    eq_cands.sort(key=lambda x: (x[0], x[2]))

    # 3. Rank Defensive Candidates (Gold / Bond) and Short-Bond Piggybank
    def_cands = []
    piggy_cands = []
    for f in funds:
        cls = f["asset_class"]
        if cls not in ("gold", "bond", "short_bond"):
            continue
        code = f["thscode"]
        m = metrics_by_code.get(code)
        if not m:
            continue
        if cls == "short_bond":
            piggy_cands.append((m["bias60_pct"], f, m))
            continue
        if cls == "gold" and gold_rebal and total_val >= float(cfg["weight_cap_min_total_val"]) and weights[code] >= gold_weight_cap:
            continue
        max_b = float(cfg["max_bias60_pct"][cls])
        if m["bias60_pct"] <= max_b:
            def_cands.append((m["bias60_pct"], f, m))
    def_cands.sort(key=lambda x: x[0])
    piggy_cands.sort(key=lambda x: x[0])

    # 4. Pick daily buys (respecting max_funds and max_daily_budget)
    buys: List[Dict[str, Any]] = []
    picked_codes = set()
    spent = 0.0

    def _try_add_buy(
        fund_obj: Dict[str, Any],
        mult: float,
        reason: str,
        is_piggybank: bool = False,
    ) -> Optional[Dict[str, Any]]:
        nonlocal spent
        if len(buys) >= max_funds:
            return None
        raw_amt = round(unit * mult, 2)
        rem = round(max_daily_budget - spent, 2)
        if rem < unit:
            return None
        amt = raw_amt
        eff_mult = mult
        capped_note = ""
        if amt > rem:
            amt = math.floor(rem / 50.0) * 50.0
            if amt < unit:
                return None
            eff_mult = round(amt / unit, 2)
            capped_note = f"（受单日{int(max_daily_budget)}元封顶约束，截断为{int(amt)}元）"
        item = {
            "thscode": fund_obj["thscode"],
            "code": fund_obj["code"],
            "name": fund_obj["name"],
            "track_name": fund_obj["track_name"],
            "asset_class": fund_obj["asset_class"],
            "amount": amt,
            "multiplier": eff_mult,
            "is_piggybank": is_piggybank,
            "source": "piggybank_save" if is_piggybank else "daily_budget",
            "reason": f"{reason}{capped_note}",
        }
        buys.append(item)
        picked_codes.add(fund_obj["thscode"])
        spent = round(spent + amt, 2)
        return item

    if eq_cands:
        _, s1, b1, f1, m1, use_pe1, f1_buy_b, _ = eq_cands[0]
        m1_mult, m1_lbl = equity_multiplier(s1, b1, cfg)
        mult_note1 = f"，触发{m1_lbl}低估加码" if m1_mult > 1.0 else ""
        r1 = (
            f"全池估值最便宜（近5年PE分位{m1['pe5y']:.1f}%，低于50%低估线），且60日均线偏离{m1['bias60_pct']:+.2f}%未追高{mult_note1}"
            if use_pe1
            else f"全池估值最便宜（60日均线偏离{m1['bias60_pct']:+.2f}%，低于{f1_buy_b:+.0f}%低估线）{mult_note1}"
        )
        _try_add_buy(f1, m1_mult, r1)

        if len(eq_cands) >= 2 and eq_cands[1][1] < float(cfg["equity_pe_strong_threshold"]):
            _, s2, b2, f2, m2, use_pe2, _, f2_strong_b = eq_cands[1]
            m2_mult, m2_lbl = equity_multiplier(s2, b2, cfg)
            mult_note2 = f"，按{m2_lbl}加买" if m2_mult > 1.0 else "，顺势加买1份"
            r2 = (
                f"第二低估且处于深度便宜区（近5年PE分位{m2['pe5y']:.1f}%，低于35%线），60日偏离{m2['bias60_pct']:+.2f}%{mult_note2}"
                if use_pe2
                else f"第二低估且处于深度便宜区（60日均线偏离{m2['bias60_pct']:+.2f}%，低于{f2_strong_b:+.0f}%深度线）{mult_note2}"
            )
            _try_add_buy(f2, m2_mult, r2)

    def_max = cfg.get("defensive_max_weight")
    if def_max is None:
        need_def = def_weight < float(cfg["defensive_target_weight"]) or len(buys) == 0
    else:
        need_def = (def_weight < float(cfg["defensive_target_weight"])) or (
            len(buys) == 0 and def_weight < float(def_max)
        )

    if def_cands and need_def and len(buys) < max_funds:
        _, fd, md = def_cands[0]
        if fd["thscode"] not in picked_codes:
            why_prefix = (
                f"防守仓位占比{def_weight*100:.1f}%（低于{float(cfg['defensive_target_weight'])*100:.0f}%打底线）"
                if len(buys) > 0
                else "今天宽基都不在便宜区间，改用防守资产打底"
            )
            _try_add_buy(
                fd,
                1.0,
                f"{why_prefix}，{fd['track_name']}60日偏离仅{md['bias60_pct']:+.2f}%处于平稳位置",
            )

    # 4b. Short-bond piggybank fallback save: keep daily saving rhythm when market is expensive
    if len(buys) == 0 and piggy_cands and bool(cfg.get("enable_piggybank_save", False)):
        piggy_max_w = float(cfg.get("piggybank_max_weight", 0.30))
        _, pf, _ = piggy_cands[0]
        if total_val < float(cfg["weight_cap_min_total_val"]) or weights.get(pf["thscode"], 0.0) < piggy_max_w:
            _try_add_buy(
                pf,
                1.0,
                "全市场权益偏贵且防守底仓充足，照常存入100元至超短债存钱罐攒弹药（满7天0赎回费）",
                is_piggybank=True,
            )

    # 4c. Short-bond piggybank -> Equity reload on deep discount (score < 35%)
    if (
        bool(cfg.get("enable_piggybank_reload", False))
        and piggy_cands
        and eq_cands
        and eq_cands[0][1] < float(cfg["equity_pe_strong_threshold"])
    ):
        _, pf, _ = piggy_cands[0]
        pcode = pf["thscode"]
        pval = holdings_value.get(pcode, 0.0)
        p_min_val = float(cfg.get("piggybank_reload_min_val", 200.0))
        p_cool = int(cfg.get("piggybank_reload_cooldown_days", 5))
        p_ratio = float(cfg.get("piggybank_reload_ratio", 0.25))
        if pval >= p_min_val and last_rebal_gap_days.get(pcode, 999) >= p_cool:
            raw_draw = round(pval * p_ratio, 2)
            fee_guard_applied = False
            avail = pval
            if eligible_sell_value is not None and pcode in eligible_sell_value:
                avail = round(max(0.0, float(eligible_sell_value[pcode])), 2)
                if avail < raw_draw:
                    fee_guard_applied = True
            draw = math.floor(min(raw_draw, avail) / unit) * unit
            if draw >= unit:
                fee_rate = float((expected_sell_fee_rates or {}).get(pcode, 0.0))
                est_fee = round(draw * fee_rate, 2)
                est_net = round(max(0.0, draw - est_fee), 2)
                sells.append(
                    {
                        "thscode": pcode,
                        "code": pf["code"],
                        "name": pf["name"],
                        "track_name": pf["track_name"],
                        "asset_class": "short_bond",
                        "sell_kind": "piggybank_reload",
                        "sell_amount": float(draw),
                        "sell_ratio": p_ratio,
                        "est_fee_rate": round(fee_rate, 4),
                        "est_fee": est_fee,
                        "est_net_amount": est_net,
                        "fee_guard_applied": fee_guard_applied,
                        "reason": (
                            f"权益池出现深度低估（{eq_cands[0][3]['track_name']}），"
                            f"从超短债存钱罐免手续费抽调{int(draw)}元满7天弹药（T+1到账自动加仓便宜宽基）"
                        ),
                    }
                )

    # 5. Allocate settled rebalance/reload cash (in 100-RMB units) if any
    rebalance_buys = []
    rebal_units = int(pending_rebal_cash // unit)
    if rebal_units > 0:
        targets = [f for f in ([x[3] for x in eq_cands] + [x[1] for x in def_cands])]
        if not targets:
            if piggy_cands and bool(cfg.get("enable_piggybank_save", False)):
                targets = [piggy_cands[0][1]]
            elif def_max is not None and def_weight >= float(def_max):
                targets = []
            else:
                targets = [f for f in funds if f["asset_class"] == "bond"] or funds[:1]
        if targets:
            alloc_map: Dict[str, Dict[str, Any]] = {}
            for k in range(rebal_units):
                tf = targets[k % len(targets)]
                c = tf["thscode"]
                if c not in alloc_map:
                    alloc_map[c] = {
                        "thscode": c,
                        "code": tf["code"],
                        "name": tf["name"],
                        "track_name": tf["track_name"],
                        "asset_class": tf["asset_class"],
                        "amount": 0.0,
                        "multiplier": 1.0,
                        "is_piggybank": tf["asset_class"] == "short_bond",
                        "source": "rebalance_rotation",
                        "reason": "使用此前止盈/存钱罐抽调回笼的到账资金，按100元整数倍轮动换入当前更便宜标的",
                    }
                alloc_map[c]["amount"] += unit
            rebalance_buys = list(alloc_map.values())

    # 6. Full N-asset status table & valuation jump alerts for explainability
    buy_by_code = {b["thscode"]: b for b in buys}
    sell_by_code = {s["thscode"]: s for s in sells}
    board = []
    valuation_alerts = []
    for f in funds:
        c = f["thscode"]
        m = metrics_by_code.get(c) or {}
        use_pe = bool(f.get("has_pe5y", True))
        pe = m.get("pe5y") if use_pe else None
        bias = m.get("bias60_pct", 0.0)
        label = _valuation_label(f["asset_class"], pe, bias, cfg, use_pe5y=use_pe, fund=f)
        b_item = buy_by_code.get(c)
        s_item = sell_by_code.get(c)

        if b_item:
            amt_i = int(round(float(b_item["amount"])))
            if b_item.get("is_piggybank"):
                today_action = f"存入 {amt_i} 元"
            else:
                mult_val = float(b_item.get("multiplier", 1.0))
                today_action = f"买入 {amt_i} 元 ({mult_val:g}x)" if mult_val > 1.0 else f"买入 {amt_i} 元"
        elif s_item:
            if s_item.get("sell_kind") == "piggybank_reload":
                today_action = f"抽弹药 {int(round(float(s_item['sell_amount'])))} 元"
            elif s_item.get("sell_kind") == "gold_rebalance":
                today_action = "超涨减仓 20%"
            else:
                today_action = "高估减仓 20%"
        elif c in intraday_blocked_codes:
            today_action = "盘中急拉跳过"
        else:
            today_action = "观望"

        pe_delta = m.get("pe5y_delta")
        jump_alert = bool(m.get("pe5y_jump_alert", False))
        pe_anomaly = bool(m.get("pe5y_anomaly", False))
        if jump_alert or pe_anomaly:
            severity = "CRITICAL" if (pe_anomaly or (pe_delta is not None and abs(float(pe_delta)) > 30.0)) else "WARNING"
            delta_str = f"{float(pe_delta):+.1f}pct" if pe_delta is not None else "大幅突变"
            prev_str = f"{m.get('pe5y_prev')}%" if m.get("pe5y_prev") is not None else "N/A"
            cur_str = f"{pe}%" if pe is not None else "已熔断回退均线"
            valuation_alerts.append(
                {
                    "thscode": c,
                    "code": f["code"],
                    "track_name": f["track_name"],
                    "pe5y_prev": m.get("pe5y_prev"),
                    "pe5y": pe,
                    "pe5y_delta": pe_delta,
                    "severity": severity,
                    "reason": f"{f['track_name']}近5年PE分位单日跳变{delta_str}（{prev_str} → {cur_str}），请核查是否指数调仓或数据源异常",
                }
            )

        board.append(
            {
                "code": f["code"],
                "thscode": c,
                "name": f["name"],
                "track_name": f["track_name"],
                "asset_class": f["asset_class"],
                "valuation_mode": "pe5y" if (f["asset_class"] == "equity" and use_pe) else "bias60",
                "pe5y": pe,
                "pe5y_delta": pe_delta,
                "pe5y_jump_alert": jump_alert,
                "bias60_pct": bias,
                "intraday_pct": m.get("intraday_pct"),
                "intraday_blocked": c in intraday_blocked_codes,
                "status_label": label,
                "current_weight_pct": round(weights.get(c, 0.0) * 100.0, 1),
                "buy_amount": float(b_item["amount"]) if b_item else 0.0,
                "multiplier": float(b_item["multiplier"]) if b_item else 0.0,
                "is_piggybank": bool(b_item.get("is_piggybank")) if b_item else (f["asset_class"] == "short_bond"),
                "today_action": today_action,
            }
        )

    daily_new_cash = round(sum(b["amount"] for b in buys), 2)
    rebal_cash_used = round(sum(b["amount"] for b in rebalance_buys), 2)

    if len(buys) == 0 and not sells and not rebalance_buys:
        headline = "今日市场整体偏贵或处于短期高位，决定 0 元观望，管住手不乱买"
    elif len(buys) == 1 and buys[0].get("is_piggybank"):
        headline = f"今日全市场偏贵且防守充足，照常存入 {int(daily_new_cash)} 元进超短债存钱罐攒弹药"
    elif buys:
        parts = []
        for b in buys:
            mult_v = float(b.get("multiplier", 1.0))
            m_tag = f" {mult_v:g}x" if mult_v > 1.0 else ""
            parts.append(f"{b['track_name']}({b['code']}) {int(b['amount'])}元{m_tag}")
        names = "、".join(parts)
        headline = f"今日买入 {len(buys)} 只共 {int(daily_new_cash)} 元：{names}"
    else:
        headline = "今日未动用新增预算，仅执行高切低换仓"

    return {
        "trade_date": trade_date,
        "strategy_version": str(cfg.get("version", "2.0")),
        "headline": headline,
        "daily_buy_count": len(buys),
        "daily_new_cash": daily_new_cash,
        "rebalance_cash_used": rebal_cash_used,
        "total_buy_amount": daily_new_cash + rebal_cash_used,
        "buys": buys,
        "rebalance_buys": rebalance_buys,
        "sells": sells,
        "blocked_sells": blocked_sells,
        "intraday_blocked": intraday_blocked,
        "valuation_alerts": valuation_alerts,
        "board": board,
        "portfolio_context": {
            "total_value_before": round(total_val, 2),
            "defensive_weight_pct": round(def_weight * 100.0, 1),
        },
    }
