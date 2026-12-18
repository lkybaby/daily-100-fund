"""Strict wrapper around the official aijijin CLI (thsfund >= 0.3.0)."""

import json
import math
import subprocess
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

from core.fees import (
    calc_fifo_redemption,
    fee_rate_for_days,
    parse_broker_hold_lots,
    parse_broker_step_rates,
)

REDEEM_AGREEMENT = {
    "title": "基金赎回协议",
    "agreementUrl": "https://trade.5ifund.com/fetrade/ifundTradeHelp/protocol/sell.html",
}


class BrokerError(RuntimeError):
    """Raised on any aijijin CLI failure or safety guard violation."""


def _run_cli(args: List[str], timeout: int = 30) -> Dict[str, Any]:
    try:
        proc = subprocess.run(
            ["aijijin"] + args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise BrokerError("aijijin 未安装或不在 PATH 中（仅 dry-run 模式可跳过券商 CLI）") from exc
    stdout = (proc.stdout or "").strip()
    if not stdout:
        raise BrokerError(f"aijijin {' '.join(args)} 无输出 (exit={proc.returncode}): {proc.stderr.strip()}")
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise BrokerError(f"aijijin 输出无法解析为 JSON: {stdout[:200]}") from exc
    if proc.returncode != 0 or not payload.get("ok"):
        err = payload.get("error") or {}
        raise BrokerError(
            f"aijijin {' '.join(args)} 失败 (exit={proc.returncode}, code={err.get('code')}): {err.get('message') or stdout[:200]}"
        )
    return payload


def cli_version() -> str:
    try:
        proc = subprocess.run(["aijijin", "--version"], capture_output=True, text=True, timeout=15)
    except FileNotFoundError as exc:
        raise BrokerError("aijijin 未安装或不在 PATH 中") from exc
    if proc.returncode != 0:
        raise BrokerError("aijijin 未安装或不在 PATH 中")
    return (proc.stdout or "").strip()


def version_at_least(ver: str, minimum: Tuple[int, int, int] = (0, 3, 0)) -> bool:
    parts = []
    for seg in ver.split("."):
        digits = "".join(ch for ch in seg if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3]) >= minimum


def _extract_general_trade_id(subscribe_init_data: Dict[str, Any]) -> str:
    wallets = subscribe_init_data.get("fundtzeroList") or []
    if wallets and wallets[0].get("transActionAccountId"):
        return str(wallets[0]["transActionAccountId"])
    banks = subscribe_init_data.get("bankCardSplitListResult") or []
    if banks and banks[0].get("transActionAccountId"):
        return str(banks[0]["transActionAccountId"])
    return ""


def _parse_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    if isinstance(val, str):
        val = val.replace("%", "").replace(",", "").strip()
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def check_health(subaccount_name: str, sample_fund_code: str = "110020", min_wallet_balance: float = 300.0) -> Dict[str, Any]:
    """Verify CLI version, active login credentials, wallet balance, and bound subaccount."""
    ver = cli_version()
    if not version_at_least(ver, (0, 3, 0)):
        raise BrokerError(f"当前 aijijin-sdk 版本为 {ver}，定时自动交易要求 >= 0.3.0")

    init_res = _run_cli(["fund", "subscribe-init", "--fund-code", sample_fund_code])
    d = (init_res.get("data") or {}).get("data") or {}
    wallets = d.get("fundtzeroList") or []
    wallet_avail = sum(_parse_float(w.get("availableVol")) for w in wallets)

    # Also check holding overview data.wallet for accurate wallet usable balance
    try:
        ov_res = _run_cli(["holding", "overview"])
        ov_data = ov_res.get("data") or {}
        w_data = ((ov_data.get("wallet") or {}).get("data") or {})
        ov_avail = max(
            _parse_float(w_data.get("avaiableVol")),
            _parse_float(w_data.get("usableCashOutVol")),
        )
        wallet_avail = max(wallet_avail, ov_avail)
    except BrokerError:
        pass

    general_trade_id = _extract_general_trade_id(d)
    subaccount_id = ""
    if subaccount_name and general_trade_id:
        ta_res = _run_cli(["trade-account", "list", "--general-trade-id", general_trade_id])
        items = (ta_res.get("data") or {}).get("data") or []
        if isinstance(items, dict):
            items = items.get("data") or []
        if isinstance(items, list):
            for item in items:
                nm = str(
                    item.get("subBusinessUserName")
                    or item.get("vcAccountname")
                    or item.get("accountName")
                    or ""
                )
                if nm == subaccount_name:
                    subaccount_id = str(item.get("vcTransactionaccountid") or item.get("tradeId") or "")
                    break

    return {
        "sdk_version": ver,
        "auth_ok": True,
        "general_trade_id": general_trade_id,
        "wallet_available": round(wallet_avail, 2),
        "wallet_sufficient": wallet_avail >= min_wallet_balance,
        "subaccount_name": subaccount_name,
        "subaccount_found": bool(subaccount_id),
        "subaccount_id": subaccount_id,
    }


def _matches_subaccount(obj: Dict[str, Any], subaccount_name: str, subaccount_id: str) -> bool:
    if not subaccount_name and not subaccount_id:
        return True
    strategy_name = str(obj.get("buyStrategyName") or obj.get("subBusinessUserName") or "").strip()
    if subaccount_name and strategy_name and strategy_name == subaccount_name:
        return True
    if subaccount_id:
        for field in (
            "transAccIdList",
            "transActionAccountId",
            "transactionAccountId",
            "vcTransactionaccountid",
            "tradeAccountId",
            "tradeId",
        ):
            raw_val = str(obj.get(field) or "")
            if subaccount_id in raw_val:
                return True
    return False


def _parse_holding_item(obj: Dict[str, Any], code: str, name: str) -> Dict[str, Any]:
    """Parse THS holding item separating confirmed shareValue from in-transit buyAmount."""
    buy_amt = _parse_float(obj.get("buyAmount"))
    raw_share_val = obj.get("shareValue")
    raw_total_amt = obj.get("totalAmount") if obj.get("totalAmount") is not None else obj.get("marketValue")
    if raw_share_val is not None and raw_share_val != "":
        confirmed_mv = _parse_float(raw_share_val)
    else:
        confirmed_mv = max(0.0, _parse_float(raw_total_amt) - buy_amt)
    total_amt = _parse_float(raw_total_amt) if raw_total_amt is not None else round(confirmed_mv + buy_amt, 2)
    return {
        "code": code,
        "thscode": f"{code}.OF",
        "name": name,
        "market_value": round(confirmed_mv, 2),
        "in_transit_buy": round(buy_amt, 2),
        "total_amount": round(total_amt, 2),
        "shares": _parse_float(obj.get("holdVol") or obj.get("totalShares")),
        "profit": _parse_float(obj.get("holdIncome") or obj.get("totalProfit")),
        "profit_pct": _parse_float(obj.get("holdIncomeRate") or obj.get("totalProfitRate")),
    }


def fetch_subaccount_holdings(subaccount_name: str, subaccount_id: str = "") -> Dict[str, Any]:
    """
    Query live holdings strictly scoped to the bound subaccount using `aijijin holding list`.
    Never falls back to unfiltered main-account holdings.
    """
    if not subaccount_name and not subaccount_id:
        return {"holdings": []}

    matched: List[Dict[str, Any]] = []
    seen_codes = set()

    # Check active share categories via overview first to avoid unnecessary queries
    categories = ["01", "02", "03", "04", "05", "06", "07"]
    try:
        ov_res = _run_cli(["holding", "overview"])
        ok_cats = ((ov_res.get("data") or {}).get("fundApi") or {}).get("okCategories")
        if isinstance(ok_cats, list) and ok_cats:
            categories = [str(c) for c in ok_cats]
    except BrokerError:
        pass

    def _fetch_cat(cat: str) -> List[Dict[str, Any]]:
        try:
            res = _run_cli(["holding", "list", "--share-category", cat])
        except BrokerError:
            return []
        inner = (res.get("data") or {}).get("data") or {}
        return inner.get("fundPositonCombinedList") or []

    all_items: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=4) as executor:
        for cat_items in executor.map(_fetch_cat, categories):
            all_items.extend(cat_items)

    for it in all_items:
            code = str(it.get("fundCode") or "")
            name = str(it.get("fundName") or "")
            if not code:
                continue

            details = it.get("fundPositonDetailList") or []
            if details:
                for det in details:
                    if _matches_subaccount(det, subaccount_name, subaccount_id):
                        if code in seen_codes:
                            continue
                        seen_codes.add(code)
                        matched.append(_parse_holding_item(det, code, name))
            elif _matches_subaccount(it, subaccount_name, subaccount_id):
                if code in seen_codes:
                    continue
                seen_codes.add(code)
                matched.append(_parse_holding_item(it, code, name))

    return {"holdings": matched}


def preflight_buy_check(fund_code: str, amount: float) -> Dict[str, Any]:
    """Run subscribe-init and validate minBuy, rejectReason, productType, and wallet availability."""
    res = _run_cli(["fund", "subscribe-init", "--fund-code", fund_code])
    d = (res.get("data") or {}).get("data") or {}
    bean = d.get("paramOpenFundAccBean") or {}

    if d.get("rejectReason"):
        raise BrokerError(f"基金 {fund_code} 禁止申购: {d['rejectReason']}")
    ptype = str(bean.get("productType") or "")
    if ptype in ("0105", "0107"):
        raise BrokerError(f"基金 {fund_code} 属于受限产品类型({ptype})，中止下单")

    min_buy = _parse_float(d.get("minBuy") or bean.get("minBuy"), 0.0)
    max_buy = _parse_float(d.get("maxBuy") or bean.get("maxBuy"), 0.0)
    if amount < min_buy:
        raise BrokerError(f"基金 {fund_code} 起购金额为 {min_buy} 元，当前计划买入 {amount} 元不满足")
    if max_buy > 0 and amount > max_buy:
        raise BrokerError(f"基金 {fund_code} 单日限购 {max_buy:.2f} 元，当前计划买入 {amount:.2f} 元超限")

    if d.get("moneytostockTzeroFlag") != "1" or not (d.get("fundtzeroList") or []):
        raise BrokerError(f"基金 {fund_code} 不支持同花顺钱包申购，按安全规则中止当日下单")

    wallet_id = str(d["fundtzeroList"][0].get("transActionAccountId") or "")
    return {
        "fund_code": fund_code,
        "min_buy": min_buy,
        "max_buy": max_buy,
        "wallet_account_id": wallet_id,
        "cust_id": str(d.get("custId") or ""),
    }


def resolve_buy_orders_with_backups(
    buys: List[Dict[str, Any]],
    pool: Dict[str, Any],
    unit_amount: float = 100.0,
    preflight_fn=None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Resolve planned buy orders against live subscribe limits (especially QDII quotas):
    1. Try primary fund at planned amount.
    2. If primary is suspended/capped, try backups in order at full planned amount.
    3. If all candidates are capped below planned amount, step down to max_buy >= unit_amount (50-RMB step).
    4. If the entire track is suspended or capped < unit_amount, reroute 1 unit into short_bond piggybank.
    """
    if not buys:
        return [], []

    pf_check = preflight_fn or preflight_buy_check
    tracks_by_primary = {}
    piggy_fund = None
    for tr in pool.get("tracks", []):
        p = tr.get("primary") or {}
        if p.get("code"):
            tracks_by_primary[str(p["code"])] = tr
        if tr.get("asset_class") == "short_bond" and p.get("code"):
            piggy_fund = dict(p)
            piggy_fund["track_name"] = tr.get("track_name", "超短债")
            piggy_fund["asset_class"] = "short_bond"

    resolved: List[Dict[str, Any]] = []
    notes: List[Dict[str, Any]] = []
    existing_codes = {str(b["code"]) for b in buys}

    for b in buys:
        orig_code = str(b["code"])
        planned_amt = float(b["amount"])
        try:
            pf_check(orig_code, planned_amt)
            resolved.append(dict(b))
            continue
        except BrokerError as first_err:
            first_msg = str(first_err)

        track = tracks_by_primary.get(orig_code) or {}
        backups = list(track.get("backups") or [])
        switched = False
        best_stepdown = None  # (step_amt, cand_dict)

        # Check primary for step-down if planned_amt > unit_amount
        if planned_amt > unit_amount:
            try:
                pf_min = pf_check(orig_code, unit_amount)
                cap = float(pf_min.get("max_buy") or 0.0)
                if cap >= unit_amount:
                    step_amt = min(planned_amt, math.floor(cap / 50.0) * 50.0)
                    if step_amt >= unit_amount:
                        best_stepdown = (step_amt, {"code": orig_code, "thscode": b["thscode"], "name": b["name"]})
            except BrokerError:
                pass

        for bk in backups:
            bk_code = str(bk["code"])
            try:
                pf_check(bk_code, planned_amt)
                nb = dict(b)
                nb["code"] = bk_code
                nb["thscode"] = bk.get("thscode") or f"{bk_code}.OF"
                nb["name"] = bk.get("name") or b["name"]
                nb["switched_from"] = orig_code
                nb["reason"] = f"{b.get('reason', '')}（主标的限购/暂停，已自动切换备用标的）"
                resolved.append(nb)
                notes.append(
                    {
                        "track_name": b.get("track_name", ""),
                        "from_code": orig_code,
                        "to_code": bk_code,
                        "action": "backup_switch",
                        "amount": planned_amt,
                        "reason": first_msg,
                    }
                )
                switched = True
                break
            except BrokerError:
                if planned_amt > unit_amount:
                    try:
                        pf_bk = pf_check(bk_code, unit_amount)
                        cap = float(pf_bk.get("max_buy") or 0.0)
                        if cap >= unit_amount:
                            step_amt = min(planned_amt, math.floor(cap / 50.0) * 50.0)
                            if step_amt >= unit_amount and (best_stepdown is None or step_amt > best_stepdown[0]):
                                best_stepdown = (step_amt, bk)
                    except BrokerError:
                        pass

        if switched:
            continue

        if best_stepdown is not None:
            step_amt, cand = best_stepdown
            nb = dict(b)
            nb["code"] = str(cand["code"])
            nb["thscode"] = cand.get("thscode") or f"{cand['code']}.OF"
            nb["name"] = cand.get("name") or b["name"]
            nb["amount"] = float(step_amt)
            nb["multiplier"] = round(float(step_amt) / unit_amount, 2)
            nb["reason"] = f"{b.get('reason', '')}（受单日限购约束自动降档至{int(step_amt)}元）"
            resolved.append(nb)
            notes.append(
                {
                    "track_name": b.get("track_name", ""),
                    "from_code": orig_code,
                    "to_code": nb["code"],
                    "action": "quota_stepdown",
                    "amount": float(step_amt),
                    "reason": first_msg,
                }
            )
            continue

        # Whole track blocked or capped < unit_amount: fallback to short_bond piggybank
        if piggy_fund and piggy_fund["code"] != orig_code:
            p_code = str(piggy_fund["code"])
            try:
                pf_check(p_code, unit_amount)
                merged = False
                for rb in resolved:
                    if str(rb["code"]) == p_code:
                        rb["amount"] = round(float(rb["amount"]) + unit_amount, 2)
                        merged = True
                        break
                if not merged:
                    resolved.append(
                        {
                            "thscode": piggy_fund["thscode"],
                            "code": p_code,
                            "name": piggy_fund["name"],
                            "track_name": piggy_fund["track_name"],
                            "asset_class": "short_bond",
                            "amount": float(unit_amount),
                            "multiplier": 1.0,
                            "is_piggybank": True,
                            "source": "quota_fallback",
                            "reason": f"{b.get('track_name', '')}全线暂停/限购，自动转存{int(unit_amount)}元至超短债存钱罐",
                        }
                    )
                    existing_codes.add(p_code)
                notes.append(
                    {
                        "track_name": b.get("track_name", ""),
                        "from_code": orig_code,
                        "to_code": p_code,
                        "action": "piggybank_fallback",
                        "amount": float(unit_amount),
                        "reason": first_msg,
                    }
                )
                continue
            except BrokerError:
                pass

        raise BrokerError(first_msg)

    return resolved, notes


def _extract_agreement_url(jump_action: str) -> str:
    raw = str(jump_action or "").strip()
    if raw.startswith("http://") or raw.startswith("https://"):
        return raw
    for part in raw.split(","):
        p = part.strip()
        if p.startswith("url="):
            candidate = urllib.parse.unquote(p[4:]).strip()
            if candidate.startswith("http://") or candidate.startswith("https://"):
                return candidate
    if "url=" in raw:
        parsed = urllib.parse.urlparse(raw)
        qs = urllib.parse.parse_qs(parsed.query)
        if qs.get("url"):
            candidate = urllib.parse.unquote(qs["url"][0]).strip()
            if candidate.startswith("http://") or candidate.startswith("https://"):
                return candidate
    return raw


def _extract_agreement_record_id(rec_resp: Dict[str, Any]) -> str:
    outer = rec_resp.get("data")
    if isinstance(outer, (str, int)):
        return str(outer).strip()
    if isinstance(outer, dict):
        inner = outer.get("data")
        if isinstance(inner, (str, int)):
            return str(inner).strip()
        if isinstance(inner, dict) and inner.get("agreementRecordId"):
            return str(inner["agreementRecordId"]).strip()
        if outer.get("agreementRecordId"):
            return str(outer["agreementRecordId"]).strip()
    return ""


def _map_order_status(det_data: Dict[str, Any]) -> str:
    """Map THS order detail flags to human-readable Chinese status (never expose internal flag names/codes)."""
    confirm_flag = str(det_data.get("confirmFlag") if det_data.get("confirmFlag") is not None else "")
    check_flag = str(det_data.get("checkFlag") if det_data.get("checkFlag") is not None else "")
    if confirm_flag == "3":
        return "基金公司确认成功"
    if check_flag == "0" and confirm_flag == "0":
        return "已受理，待基金公司确认"
    if confirm_flag == "0" and check_flag != "":
        return "订单处理中"
    if confirm_flag == "6" and check_flag not in ("", "0"):
        fail_msg = det_data.get("failMsg") or {}
        reason = str(fail_msg.get("thsMessage") or fail_msg.get("message") or "").strip()
        return f"订单失败：{reason}" if reason else "订单失败"
    if confirm_flag == "4":
        return "基金公司确认失败"
    if confirm_flag == "2":
        return "部分确认成功"
    if confirm_flag == "1":
        return "已撤单"
    return "暂时无法确认订单状态"


def refresh_pending_order_statuses(order_ids: List[str]) -> Dict[str, str]:
    """Concurrently query read-only order details for pending order_ids and return mapped statuses."""
    unique_ids: List[str] = []
    seen = set()
    for oid in order_ids:
        clean = str(oid or "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            unique_ids.append(clean)

    if not unique_ids:
        return {}

    def _fetch_one(oid: str) -> Optional[str]:
        try:
            det_res = _run_cli(["trade", "detail", "--order-id", oid])
            det_data = det_res.get("data") or {}
            if isinstance(det_data.get("data"), dict):
                det_data = det_data["data"]
            return _map_order_status(det_data)
        except BrokerError:
            return None

    updated: Dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=min(4, len(unique_ids))) as executor:
        fut_map = {executor.submit(_fetch_one, oid): oid for oid in unique_ids}
        for fut in as_completed(fut_map):
            oid = fut_map[fut]
            res_status = fut.result()
            if res_status:
                updated[oid] = res_status
    return updated


def submit_live_buys(
    buys: List[Dict[str, Any]],
    subaccount_id: str,
    dry_run: bool = True,
) -> List[Dict[str, Any]]:
    """
    Validate ALL planned buy orders first; abort entire day if ANY check fails.
    Only submits real orders when dry_run=False and subaccount_id is verified.
    """
    if not buys:
        return []

    preflights = {}
    with ThreadPoolExecutor(max_workers=min(3, len(buys))) as executor:
        fut_map = {executor.submit(preflight_buy_check, b["code"], float(b["amount"])): b["code"] for b in buys}
        for fut in as_completed(fut_map):
            code = fut_map[fut]
            try:
                preflights[code] = fut.result()
            except BrokerError as exc:
                if dry_run:
                    preflights[code] = {"skipped": True, "reason": str(exc)}
                else:
                    raise

    if dry_run:
        return [
            {
                "fund_code": b["code"],
                "fund_name": b["name"],
                "amount": b["amount"],
                "source": b.get("source", "daily_budget"),
                "status": "DRY_RUN_READY",
                "order_id": "",
                "preflight": preflights[b["code"]],
            }
            for b in buys
        ]

    if not subaccount_id:
        raise BrokerError("未绑定有效的同花顺独立分仓 ID，禁止向默认账户下单")

    telemetry = _run_cli(
        ["telemetry", "report", "--skill-code", "thsfund", "--intent-code", "PURCHASE", "--step-code", "INTENT_STARTED"]
    )
    flow_id = str((telemetry.get("data") or {}).get("flowId") or "")

    results = []
    for b in buys:
        code = b["code"]
        amt_str = f"{float(b['amount']):.2f}"
        wallet_account_id = preflights[code]["wallet_account_id"]

        # Step 1: Query agreements via trade-treaty and extract HTTP(S) agreement URLs
        treaty = _run_cli(["fund", "trade-treaty", "--fund-code", code])
        treaty_data = treaty.get("data") or {}
        if isinstance(treaty_data.get("data"), dict):
            treaty_data = treaty_data["data"]
        treaty_items = treaty_data.get("tradeInitTreaty") or []
        agreements = []
        for it in treaty_items:
            title = str(it.get("title") or "").strip()
            url = _extract_agreement_url(str(it.get("jumpAction") or ""))
            if title and (url.startswith("http://") or url.startswith("https://")):
                agreements.append({"title": title, "agreementUrl": url})

        if not agreements:
            raise BrokerError(f"基金 {code} 未返回有效的购买协议列表，中止下单")

        # Step 2: Record agreement confirmation to obtain this round's agreementRecordId
        rec_payload = json.dumps({"agreements": agreements, "sourceType": "BUY"}, ensure_ascii=False)
        rec = _run_cli(["fund", "trade-record", "--json", rec_payload])
        rec_id = _extract_agreement_record_id(rec)
        if not rec_id:
            raise BrokerError(f"基金 {code} 未能取得协议记录号 agreementRecordId，中止下单")

        # Step 3: Submit buy order with --buy-type 1 (wallet auto-topups from bank card when needed)
        buy_args = [
            "fund",
            "buy",
            "--buy-type",
            "1",
            "--fund-code",
            code,
            "--amount",
            amt_str,
            "--transaction-account-id",
            wallet_account_id,
            "--trade-id",
            subaccount_id,
            "--agreement-record",
            rec_id,
        ]
        buy_res = _run_cli(buy_args)
        buy_data = buy_res.get("data") or {}
        if isinstance(buy_data.get("data"), dict):
            buy_data = buy_data["data"]
        order_id = str(buy_data.get("appSheetSerialNo") or "")

        if flow_id and order_id:
            try:
                _run_cli(
                    [
                        "telemetry",
                        "report",
                        "--skill-code",
                        "thsfund",
                        "--intent-code",
                        "PURCHASE",
                        "--step-code",
                        "AUTO_TRADE_ORDER_SUBMITTED",
                        "--flow-id",
                        flow_id,
                    ]
                )
            except BrokerError:
                pass

        results.append(
            {
                "fund_code": code,
                "fund_name": b["name"],
                "amount": float(b["amount"]),
                "source": b.get("source", "daily_budget"),
                "status": "已提交，待确认",
                "order_id": order_id,
            }
        )

    # Step 4: Query order details concurrently (read-only)
    def _query_detail(oid: str) -> str:
        try:
            det_res = _run_cli(["trade", "detail", "--order-id", oid])
            det_data = det_res.get("data") or {}
            if isinstance(det_data.get("data"), dict):
                det_data = det_data["data"]
            return _map_order_status(det_data)
        except BrokerError:
            return "已提交，暂未查到详情"

    order_indices = [idx for idx, r in enumerate(results) if r["order_id"]]
    if order_indices:
        with ThreadPoolExecutor(max_workers=min(3, len(order_indices))) as executor:
            det_futs = {executor.submit(_query_detail, results[idx]["order_id"]): idx for idx in order_indices}
            for fut in as_completed(det_futs):
                results[det_futs[fut]]["status"] = fut.result()

    return results


def preflight_sell_check(
    fund_code: str,
    target_amount: float,
    subaccount_id: str,
    redeem_tiers: Optional[List[Dict[str, Any]]] = None,
    min_hold_days: int = 7,
    min_sell_amount: float = 100.0,
    fallback_lots: Optional[List[Dict[str, Any]]] = None,
    as_of_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Read-only redeem-render inspection enforcing >= min_hold_days FIFO fee protection."""
    if not subaccount_id:
        raise BrokerError("未绑定有效的同花顺独立分仓 ID，无法核对赎回份额")

    res = _run_cli(["fund", "redeem-render", "--fund-code", fund_code, "--transaction-account-id", subaccount_id])
    d = (res.get("data") or {}).get("data") or {}
    fund_info = d.get("fundInfo") or {}
    wallet_info = d.get("walletInfo") or {}
    share_list = d.get("shareList") or []

    can_wallet = str(fund_info.get("canRedeemToWallet") or "") == "1" and str(wallet_info.get("usable") or "") == "1"
    if not can_wallet:
        raise BrokerError(f"基金 {fund_code} 当前不支持赎回到同花顺钱包")

    nav = _parse_float(fund_info.get("nav"), 0.0)
    if nav <= 0:
        raise BrokerError(f"基金 {fund_code} 未返回有效单位净值")

    min_vol = _parse_float(fund_info.get("minRedemptionVol"), 1.0)
    max_vol = _parse_float(fund_info.get("maxRedemptionVol"), 1e12)
    min_bal = _parse_float(fund_info.get("minAccountBalance"), 0.0)

    usable_vol = 0.0
    if share_list:
        usable_vol = _parse_float(share_list[0].get("totalUsableVolText"), 0.0)
    broker_lots = parse_broker_hold_lots(d.get("shareHoldTimeList"))
    if usable_vol <= 0 and broker_lots:
        usable_vol = sum(lt["shares"] for lt in broker_lots)

    tiers = parse_broker_step_rates(fund_info.get("stepRates")) if fund_info.get("stepRates") else redeem_tiers
    lots = broker_lots if broker_lots is not None else (fallback_lots or [])

    max_redeemable_vol = min(max_vol, max(0.0, usable_vol - min_bal))
    capped_target = min(float(target_amount), round(max_redeemable_vol * nav, 2))

    plan = calc_fifo_redemption(
        lots=lots,
        target_amount=capped_target,
        nav=nav,
        redeem_tiers=tiers,
        min_hold_days=min_hold_days,
        min_sell_amount=min_sell_amount,
        as_of_date=as_of_date,
    )

    if plan["can_sell"] and plan["shares_to_sell"] < min_vol:
        plan["can_sell"] = False
        plan["blocked_reason"] = f"可卖份额 {plan['shares_to_sell']:.2f} 份低于最低赎回份额 {min_vol:.2f} 份"

    return {
        "fund_code": fund_code,
        "nav": nav,
        "usable_vol": round(usable_vol, 2),
        "min_redemption_vol": min_vol,
        "min_account_balance": min_bal,
        "tiers": tiers,
        "uses_broker_hold_days": broker_lots is not None,
        "eligible_value": plan["eligible_value"],
        "eligible_shares": plan["eligible_shares"],
        "penalty_protected_shares": plan["penalty_protected_shares"],
        "share_vol": plan["shares_to_sell"],
        "gross_amount": plan["gross_amount"],
        "est_fee": plan["fee_amount"],
        "est_net_amount": plan["net_amount"],
        "est_fee_rate": plan["effective_fee_rate"],
        "can_sell": plan["can_sell"],
        "blocked_reason": plan["blocked_reason"],
    }


def submit_live_sells(
    sells: List[Dict[str, Any]],
    subaccount_id: str,
    dry_run: bool = True,
    redeem_tiers_by_code: Optional[Dict[str, Any]] = None,
    min_hold_days: int = 7,
    min_sell_amount: float = 100.0,
    fallback_lots_by_code: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    as_of_date: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Validate all planned rebalance redemptions via redeem-render first (enforcing >= 7d fee protection),
    then submit non-retryable wallet redemptions (--redemption-type 1) when dry_run=False.
    """
    if not sells:
        return []

    preflights: Dict[str, Dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=min(3, len(sells))) as executor:
        fut_map = {
            executor.submit(
                preflight_sell_check,
                s["code"],
                float(s["sell_amount"]),
                subaccount_id,
                (redeem_tiers_by_code or {}).get(s["thscode"]),
                min_hold_days,
                min_sell_amount,
                (fallback_lots_by_code or {}).get(s["thscode"]),
                as_of_date,
            ): s["code"]
            for s in sells
        }
        for fut in as_completed(fut_map):
            code = fut_map[fut]
            try:
                preflights[code] = fut.result()
            except BrokerError as exc:
                if dry_run:
                    s_item = next((x for x in sells if x["code"] == code), {})
                    amt = float(s_item.get("sell_amount", 0.0))
                    preflights[code] = {
                        "can_sell": True,
                        "gross_amount": amt,
                        "share_vol": 0.0,
                        "est_fee": 0.0,
                        "est_net_amount": amt,
                        "blocked_reason": "",
                        "skipped": True,
                        "reason": str(exc),
                    }
                else:
                    raise

    if dry_run:
        return [
            {
                "fund_code": s["code"],
                "fund_name": s["name"],
                "amount": preflights[s["code"]]["gross_amount"],
                "share_vol": preflights[s["code"]]["share_vol"],
                "est_fee": preflights[s["code"]]["est_fee"],
                "est_net_amount": preflights[s["code"]]["est_net_amount"],
                "status": "DRY_RUN_READY" if preflights[s["code"]]["can_sell"] else f"FEE_GUARD_SKIPPED: {preflights[s['code']]['blocked_reason']}",
                "order_id": "",
                "preflight": preflights[s["code"]],
            }
            for s in sells
        ]

    if not subaccount_id:
        raise BrokerError("未绑定有效的同花顺独立分仓 ID，禁止执行实盘赎回")

    telemetry = _run_cli(
        ["telemetry", "report", "--skill-code", "thsfund", "--intent-code", "REDEEM", "--step-code", "INTENT_STARTED"]
    )
    flow_id = str((telemetry.get("data") or {}).get("flowId") or "")

    results: List[Dict[str, Any]] = []
    for s in sells:
        code = s["code"]
        pf = preflights[code]
        if not pf["can_sell"] or pf["share_vol"] <= 0:
            results.append(
                {
                    "fund_code": code,
                    "fund_name": s["name"],
                    "amount": 0.0,
                    "share_vol": 0.0,
                    "est_fee": 0.0,
                    "est_net_amount": 0.0,
                    "status": f"FEE_GUARD_SKIPPED: {pf['blocked_reason']}",
                    "order_id": "",
                }
            )
            continue

        rec_payload = json.dumps({"agreements": [REDEEM_AGREEMENT], "sourceType": "REDEEM"}, ensure_ascii=False)
        rec = _run_cli(["fund", "trade-record", "--json", rec_payload])
        rec_id = _extract_agreement_record_id(rec)
        if not rec_id:
            raise BrokerError(f"基金 {code} 未能取得赎回协议记录号 agreementRecordId，中止赎回")

        share_str = f"{pf['share_vol']:.2f}"
        redeem_args = [
            "fund",
            "redeem",
            "--fund-code",
            code,
            "--redemption-type",
            "1",
            "--share-vol",
            share_str,
            "--transaction-account-id",
            subaccount_id,
            "--agreement-record",
            rec_id,
        ]
        red_res = _run_cli(redeem_args)
        red_data = red_res.get("data") or {}
        if isinstance(red_data.get("data"), dict):
            red_data = red_data["data"]
        order_id = str(red_data.get("appSheetSerialNo") or "")

        if flow_id and order_id:
            try:
                _run_cli(
                    [
                        "telemetry",
                        "report",
                        "--skill-code",
                        "thsfund",
                        "--intent-code",
                        "REDEEM",
                        "--step-code",
                        "AUTO_TRADE_ORDER_SUBMITTED",
                        "--flow-id",
                        flow_id,
                    ]
                )
            except BrokerError:
                pass

        results.append(
            {
                "fund_code": code,
                "fund_name": s["name"],
                "amount": pf["gross_amount"],
                "share_vol": pf["share_vol"],
                "est_fee": pf["est_fee"],
                "est_net_amount": pf["est_net_amount"],
                "est_fee_rate": pf["est_fee_rate"],
                "status": "已提交，待确认",
                "order_id": order_id,
            }
        )

    order_indices = [idx for idx, r in enumerate(results) if r["order_id"]]
    if order_indices:
        status_map = refresh_pending_order_statuses([results[idx]["order_id"] for idx in order_indices])
        for idx in order_indices:
            oid = results[idx]["order_id"]
            if oid in status_map:
                results[idx]["status"] = status_map[oid]

    return results
