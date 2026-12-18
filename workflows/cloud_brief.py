"""Zero-server daily dry-run valuation brief for GitHub Actions (read-only, never places orders)."""

import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.notifier import send_wechat_notice
from workflows.cli import cmd_init
from workflows.trade_1415 import run_trade_pipeline


def _format_brief_markdown(res: dict) -> tuple:
    trade_date = res.get("trade_date", "")
    decision = res.get("decision") or {}
    headline = decision.get("headline") or "今日暂无可执行信号"
    buys = decision.get("buys") or []
    blocked = decision.get("intraday_blocked") or []
    alerts = decision.get("valuation_alerts") or []

    lines = [
        f"## daily-100-fund 估值日报（{trade_date} · 纯演练参考）",
        "",
        f"**今日信号**：{headline}",
        "",
    ]
    if buys:
        total_amt = sum(float(b.get("amount", 100)) for b in buys)
        lines.append(f"### 候选买入（当日合计 {int(total_amt)} 元，封顶 300 元）")
        for b in buys:
            amt = int(float(b.get("amount", 100)))
            mult = float(b.get("multiplier", 1.0))
            tag = "存钱罐" if b.get("is_piggybank") else (f"{mult:g}x" if mult > 1.0 else "1x")
            lines.append(
                f"- **{b.get('track_name', '')}** `{b.get('code', '')}`（{b.get('name', '')}）`+{amt}元 [{tag}]` — {b.get('reason', '')}"
            )
    else:
        lines.append("- 今日全线偏贵或不符合买入条件，建议 0 元观望管住手。")

    if blocked or alerts:
        lines.append("")
        lines.append("### 14:15 风控提醒")
        for item in blocked:
            lines.append(
                f"- 🛡️ **{item.get('track_name', item.get('code', ''))}** 盘中 {item.get('intraday_pct', '')}%，已自动拦截防追高"
            )
        for item in alerts:
            lines.append(
                f"- ⚠️ **{item.get('track_name', item.get('code', ''))}** {item.get('message', '近5年PE分位单日大幅跳变')}"
            )

    lines.extend(
        [
            "",
            "> 本消息由 GitHub Actions 纯只读演练生成，不构成投资建议，不会自动下单。",
        ]
    )
    title = f"[daily-100-fund] {trade_date} {headline}"
    return title, "\n".join(lines)


def main() -> None:
    cmd_init(force_backtest=False)
    res = run_trade_pipeline(dry_run=True, force_non_trading_day=True, notify_writer=False)
    title, md = _format_brief_markdown(res)

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(md + "\n")

    provider = os.environ.get("NOTIFIER_PROVIDER", "").strip().lower()
    token = os.environ.get("NOTIFIER_TOKEN", "").strip()
    push_result = {"sent": False, "reason": "NOTIFIER_PROVIDER / NOTIFIER_TOKEN not configured"}
    if provider and token:
        push_result = send_wechat_notice(title, md, {"provider": provider, "token": token})

    print(json.dumps({"ok": True, "title": title, "push_result": push_result}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
