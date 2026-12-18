#!/usr/bin/env python3
"""Sanitize local live dashboard.json and publish to GitHub Pages (docs/data/dashboard.json).

Zero-intrusion design: reads the local agent's dashboard.json without modifying
any source code in the trading workspace, strips any sensitive fields, guards
against dry-run overwrites, and optionally commits & pushes to GitHub Pages.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
TARGET_JSON = REPO_ROOT / "docs" / "data" / "dashboard.json"

ALLOWED_TOP_KEYS = {
    "generated_at",
    "mode",
    "strategy_version",
    "pool_count",
    "rules_summary",
    "unit_amount",
    "max_daily_budget",
    "max_daily_funds",
    "market_pulse",
    "us_quota_monitor",
    "allocation",
    "discipline",
    "risk_summary",
    "returns_summary",
    "kpis",
    "latest_decision",
    "live_curve",
    "backtest",
    "holdings",
    "holdings_grouped",
    "recent_orders",
    "recent_decisions",
    "pool_overview",
}

FORBIDDEN_KEYS = {
    "order_id",
    "orderId",
    "subaccount_id",
    "subaccountId",
    "account_id",
    "accountId",
    "api_key",
    "apiKey",
    "token",
    "secret",
    "app_secret",
    "open_id",
    "cookie",
}

SENSITIVE_PATTERNS = [
    re.compile(r"/Users/[^/\s]+"),
    re.compile(r"/home/[^/\s]+"),
    re.compile(r"\bv00\d{6,}\b"),
    re.compile(r"gho_[A-Za-z0-9_]{10,}"),
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
]


def _strip_forbidden(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: _strip_forbidden(v)
            for k, v in obj.items()
            if k not in FORBIDDEN_KEYS
        }
    if isinstance(obj, list):
        return [_strip_forbidden(item) for item in obj]
    return obj


def sanitize_dashboard(raw: Dict[str, Any]) -> Dict[str, Any]:
    filtered = {k: raw[k] for k in ALLOWED_TOP_KEYS if k in raw}
    clean = _strip_forbidden(filtered)

    # Extra guard on recent_orders: keep only public display fields
    if isinstance(clean.get("recent_orders"), list):
        safe_orders: List[Dict[str, Any]] = []
        keep_order_keys = {
            "trade_date",
            "fund_code",
            "fund_name",
            "short_name",
            "side",
            "amount",
            "status",
        }
        for row in clean["recent_orders"]:
            if isinstance(row, dict):
                safe_orders.append({k: row[k] for k in keep_order_keys if k in row})
        clean["recent_orders"] = safe_orders

    # Verify serialized payload contains no accidental sensitive patterns
    serialized = json.dumps(clean, ensure_ascii=False)
    for pat in SENSITIVE_PATTERNS:
        m = pat.search(serialized)
        if m:
            raise ValueError(f"Blocked publish: detected sensitive pattern {pat.pattern!r}")
    return clean


def _semantic_payload(doc: Dict[str, Any]) -> Dict[str, Any]:
    copy = dict(doc)
    copy.pop("generated_at", None)
    return copy


def _run_git(args: List[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Sanitize & sync live dashboard JSON to GitHub Pages")
    parser.add_argument(
        "--source",
        default=os.environ.get("DAILY_100_SOURCE_JSON", "").strip(),
        help="Path to local live dashboard.json (or set DAILY_100_SOURCE_JSON)",
    )
    parser.add_argument(
        "--target",
        default=str(TARGET_JSON),
        help="Target JSON path inside this repo (default: docs/data/dashboard.json)",
    )
    parser.add_argument(
        "--allow-dry-run",
        action="store_true",
        help="Allow syncing non-live dashboard JSON (disabled by default to protect public live board)",
    )
    parser.add_argument(
        "--push",
        action="store_true",
        help="Commit and push to origin main if dashboard content changed",
    )
    args = parser.parse_args()

    if not args.source:
        print(json.dumps({"ok": False, "error": "Missing --source or DAILY_100_SOURCE_JSON"}, ensure_ascii=False))
        return 1

    src_path = Path(args.source).expanduser().resolve()
    if not src_path.is_file():
        print(json.dumps({"ok": False, "error": f"Source file not found: {src_path}"}, ensure_ascii=False))
        return 1

    raw = json.loads(src_path.read_text(encoding="utf-8"))
    mode = str(raw.get("mode", "")).strip().lower()
    if mode != "live" and not args.allow_dry_run:
        print(
            json.dumps(
                {
                    "ok": True,
                    "skipped": True,
                    "reason": f"Source mode is {mode!r} (not 'live'); public live dashboard preserved.",
                },
                ensure_ascii=False,
            )
        )
        return 0

    clean = sanitize_dashboard(raw)
    target_path = Path(args.target).resolve()
    target_path.parent.mkdir(parents=True, exist_ok=True)

    changed = True
    if target_path.is_file():
        try:
            existing = json.loads(target_path.read_text(encoding="utf-8"))
            if _semantic_payload(existing) == _semantic_payload(clean):
                changed = False
        except Exception:
            changed = True

    if not changed:
        print(json.dumps({"ok": True, "changed": False, "pushed": False}, ensure_ascii=False))
        return 0

    target_path.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    pushed = False
    if args.push:
        rel_target = str(target_path.relative_to(REPO_ROOT))
        trade_date = (clean.get("latest_decision") or {}).get("trade_date") or "latest"
        _run_git(["add", rel_target])
        diff = _run_git(["diff", "--cached", "--quiet"])
        if diff.returncode != 0:
            commit = _run_git(["commit", "-m", f"chore(live): update public dashboard ({trade_date})"])
            if commit.returncode != 0:
                print(json.dumps({"ok": False, "error": commit.stderr.strip()}, ensure_ascii=False))
                return 1
            push = _run_git(["push", "origin", "main"])
            if push.returncode != 0:
                print(json.dumps({"ok": False, "error": push.stderr.strip()}, ensure_ascii=False))
                return 1
            pushed = True

    print(
        json.dumps(
            {
                "ok": True,
                "changed": True,
                "pushed": pushed,
                "trade_date": (clean.get("latest_decision") or {}).get("trade_date", ""),
                "mode": clean.get("mode", ""),
                "target": str(target_path),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
