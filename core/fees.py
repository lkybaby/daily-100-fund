"""FIFO holding-age calculation and tiered redemption fee helpers."""

from datetime import datetime
from typing import Any, Dict, List, Optional

DEFAULT_REDEEM_TIERS: List[Dict[str, Any]] = [
    {"min_days": 0, "max_days": 7, "rate": 0.015},
    {"min_days": 7, "max_days": 365, "rate": 0.005},
    {"min_days": 365, "max_days": None, "rate": 0.0},
]


def fee_rate_for_days(age_days: int, tiers: Optional[List[Dict[str, Any]]] = None) -> float:
    """Return the applicable redemption fee rate for a given holding duration in days."""
    eff_tiers = tiers or DEFAULT_REDEEM_TIERS
    for tier in eff_tiers:
        lo = int(tier.get("min_days") or 0)
        hi_raw = tier.get("max_days")
        hi = int(hi_raw) if hi_raw is not None else None
        if age_days >= lo and (hi is None or age_days < hi):
            return float(tier.get("rate") or 0.0)
    return 0.0


def parse_broker_step_rates(step_rates: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Convert aijijin redeem-render stepRates items into normalized tier dicts."""
    if not step_rates:
        return list(DEFAULT_REDEEM_TIERS)
    tiers: List[Dict[str, Any]] = []
    for row in step_rates:
        lo = int(float(row.get("lwLimit") or 0.0))
        up_raw = row.get("upLimit")
        hi = int(float(up_raw)) if up_raw not in (None, "") else None
        tiers.append({"min_days": lo, "max_days": hi, "rate": float(row.get("rate") or 0.0)})
    tiers.sort(key=lambda t: t["min_days"])
    return tiers or list(DEFAULT_REDEEM_TIERS)


def parse_broker_hold_lots(share_hold_time_list: Optional[List[Dict[str, Any]]]) -> Optional[List[Dict[str, Any]]]:
    """Convert aijijin shareHoldTimeList into FIFO-ordered lots (oldest first)."""
    if not share_hold_time_list:
        return None
    lots: List[Dict[str, Any]] = []
    for item in share_hold_time_list:
        vol = float(item.get("vol") or 0.0)
        day = int(float(item.get("day") or 0))
        if vol > 1e-9:
            lots.append({"age_days": day, "shares": vol})
    lots.sort(key=lambda x: x["age_days"], reverse=True)
    return lots if lots else None


def _lot_age_days(lot: Dict[str, Any], as_of_dt: Optional[datetime]) -> int:
    if lot.get("age_days") is not None:
        return int(lot["age_days"])
    buy_date = str(lot.get("buy_date") or "")
    if buy_date and as_of_dt is not None:
        buy_dt = datetime.strptime(buy_date, "%Y-%m-%d")
        return max(0, (as_of_dt - buy_dt).days)
    return 0


def calc_fifo_redemption(
    lots: List[Dict[str, Any]],
    target_amount: float,
    nav: float,
    redeem_tiers: Optional[List[Dict[str, Any]]] = None,
    min_hold_days: int = 7,
    min_sell_amount: float = 100.0,
    as_of_date: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Simulate or plan a FIFO redemption capped to lots with holding age >= min_hold_days.

    Lots are consumed oldest-first to avoid short-term (<7d 1.5%) penalty redemption fees.
    """
    if nav <= 0 or target_amount <= 0 or not lots:
        return {
            "can_sell": False,
            "blocked_reason": "无可用份额或赎回目标金额无效",
            "eligible_shares": 0.0,
            "eligible_value": 0.0,
            "penalty_protected_shares": 0.0,
            "shares_to_sell": 0.0,
            "gross_amount": 0.0,
            "fee_amount": 0.0,
            "net_amount": 0.0,
            "effective_fee_rate": 0.0,
            "remaining_lots": [dict(x) for x in lots],
        }

    as_of_dt = datetime.strptime(as_of_date, "%Y-%m-%d") if as_of_date else None
    indexed = []
    for idx, lot in enumerate(lots):
        sh = float(lot.get("shares") or 0.0)
        if sh <= 1e-9:
            continue
        age = _lot_age_days(lot, as_of_dt)
        indexed.append((age, idx, dict(lot), sh))

    # Consume oldest lots first (FIFO: largest age_days first)
    indexed.sort(key=lambda item: (-item[0], item[1]))

    eligible_shares = sum(sh for age, _, _, sh in indexed if age >= min_hold_days)
    penalty_shares = sum(sh for age, _, _, sh in indexed if age < min_hold_days)
    eligible_value = round(eligible_shares * nav, 2)

    if eligible_value < max(0.01, min_sell_amount):
        return {
            "can_sell": False,
            "blocked_reason": f"满{min_hold_days}天免惩罚费可用市值仅{eligible_value:.2f}元（低于{min_sell_amount:.0f}元起卖线），暂缓减仓避免1.5%赎回费",
            "eligible_shares": round(eligible_shares, 4),
            "eligible_value": eligible_value,
            "penalty_protected_shares": round(penalty_shares, 4),
            "shares_to_sell": 0.0,
            "gross_amount": 0.0,
            "fee_amount": 0.0,
            "net_amount": 0.0,
            "effective_fee_rate": 0.0,
            "remaining_lots": [lot_copy for _, _, lot_copy, _ in indexed],
        }

    capped_gross = min(float(target_amount), eligible_value)
    shares_needed = capped_gross / nav
    sold_shares = 0.0
    gross_sold = 0.0
    fee_total = 0.0
    remaining: List[Dict[str, Any]] = []

    for age, _, lot_copy, sh in indexed:
        if age >= min_hold_days and shares_needed > 1e-9:
            take = min(sh, shares_needed)
            rate = fee_rate_for_days(age, redeem_tiers)
            amt = take * nav
            sold_shares += take
            gross_sold += amt
            fee_total += amt * rate
            shares_needed -= take
            left = sh - take
            if left > 1e-9:
                rem = dict(lot_copy)
                rem["shares"] = round(left, 6)
                remaining.append(rem)
        else:
            remaining.append(lot_copy)

    gross_r = round(gross_sold, 2)
    fee_r = round(fee_total, 2)
    net_r = round(max(0.0, gross_sold - fee_total), 2)
    eff_rate = (fee_total / gross_sold) if gross_sold > 0 else 0.0

    return {
        "can_sell": sold_shares > 1e-9,
        "blocked_reason": "",
        "eligible_shares": round(eligible_shares, 4),
        "eligible_value": eligible_value,
        "penalty_protected_shares": round(penalty_shares, 4),
        "shares_to_sell": round(sold_shares, 2),
        "gross_amount": gross_r,
        "fee_amount": fee_r,
        "net_amount": net_r,
        "effective_fee_rate": round(eff_rate, 6),
        "remaining_lots": remaining,
    }
