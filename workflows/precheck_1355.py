"""13:55 Pre-market health check workflow."""

from datetime import date
from typing import Any, Dict

from core.broker_ths import BrokerError, check_health
from core.config import DATA_DIR, load_local, load_pool
from core.data_provider import create_data_client
from core.notifier import send_wechat_notice
from core.store import Store


def run_precheck(target_date: str = "") -> Dict[str, Any]:
    d_str = target_date or date.today().strftime("%Y-%m-%d")
    local = load_local()
    pool = load_pool()
    sample_code = pool["benchmark_primary"]["code"]

    report: Dict[str, Any] = {
        "date": d_str,
        "is_trading_day": False,
        "fuyao_ok": False,
        "broker_ok": False,
        "issues": [],
        "notes": [],
    }

    try:
        client = create_data_client()
        is_td = client.is_trading_day(d_str)
        report["is_trading_day"] = is_td
        report["fuyao_ok"] = True
    except Exception as exc:
        report["issues"].append(f"Fuyao 数据检查失败: {exc}")

    try:
        bh = check_health(
            subaccount_name=local.get("subaccount_name", ""),
            sample_fund_code=sample_code,
            min_wallet_balance=float(local.get("min_wallet_balance", 300.0)),
        )
        report["broker"] = bh
        report["broker_ok"] = True
        if not bh["wallet_sufficient"]:
            report["notes"].append(
                f"钱包当前可用余额 {bh['wallet_available']} 元；同花顺钱包支付在余额不足时会自动从绑定银行卡扣款充值并完成申购"
            )
        if local.get("live_enabled") and not bh["subaccount_found"]:
            report["issues"].append(f"未找到绑定分仓「{local.get('subaccount_name')}」，请先创建该分仓")
        if bh.get("subaccount_found") and bh.get("subaccount_id"):
            with Store(DATA_DIR / "fund230.db") as store:
                store.set_meta(
                    "broker_account_cache",
                    {
                        "subaccount_name": bh.get("subaccount_name", ""),
                        "subaccount_id": bh.get("subaccount_id", ""),
                        "general_trade_id": bh.get("general_trade_id", ""),
                    },
                )
    except BrokerError as exc:
        report["issues"].append(f"爱基金检查失败: {exc}")

    if report["issues"] and report["is_trading_day"]:
        msg = "\n".join(f"- {it}" for it in report["issues"])
        send_wechat_notice(f"【盘前自检告警】{d_str}", msg, local.get("notifier") or {})

    return report
