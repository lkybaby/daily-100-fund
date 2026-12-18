"""Unified CLI for daily-100-fund."""

import argparse
import functools
import http.server
import json
import os
import platform
import shutil
import socket
import socketserver
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.benchmark import run_or_load_backtest
from core.config import DATA_DIR, load_local, load_pool, load_strategy
from core.dashboard_builder import _short_fund_name, build_and_write_outputs
from core.data_provider import create_data_client, resolve_fuyao_key, sync_incremental
from core.store import Store
from workflows.precheck_1355 import run_precheck
from workflows.reconcile_0900 import run_reconcile
from workflows.trade_1415 import run_trade_pipeline


def cmd_init(force_backtest: bool = False) -> None:
    pool = load_pool()
    strategy_cfg = load_strategy()
    local = load_local()
    client = create_data_client()
    with Store(DATA_DIR / "fund230.db") as store:
        sync_stats = sync_incremental(client, pool, store)
        bt = run_or_load_backtest(store, pool, strategy_cfg, force=force_backtest)
        out = build_and_write_outputs(
            store=store,
            pool=pool,
            strategy_cfg=strategy_cfg,
            backtest_data=bt,
            mode="live" if local.get("live_enabled") else "dry-run",
        )
    print(
        json.dumps(
            {
                "ok": True,
                "sync_stats": sync_stats,
                "backtest_summary": bt.get("summary"),
                "outputs": {k: str(v) for k, v in out.items()},
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def cmd_serve(port: int, demo: bool = False) -> None:
    live_json = DATA_DIR / "dashboard.json"
    demo_json = PROJECT_ROOT / "demo" / "dashboard.demo.json"
    use_demo = demo or (not live_json.is_file() and demo_json.is_file())
    active_json = demo_json if use_demo else live_json

    class DashboardHandler(http.server.SimpleHTTPRequestHandler):
        def translate_path(self, path: str) -> str:
            clean = path.split("?", 1)[0].split("#", 1)[0]
            if clean in ("/data/dashboard.json", "data/dashboard.json"):
                return str(active_json)
            rel = clean.lstrip("/") or "index.html"
            return str(PROJECT_ROOT / "dashboard" / rel)

    class ReusableTCPServer(socketserver.TCPServer):
        allow_reuse_address = True

    with ReusableTCPServer(("127.0.0.1", port), DashboardHandler) as httpd:
        mode_hint = " [DEMO DATA]" if use_demo else ""
        print(f"Serving daily-100-fund dashboard{mode_hint} at http://127.0.0.1:{port}")
        if use_demo and not demo:
            print("Tip: data/dashboard.json not found yet, automatically showing built-in demo data.")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nDashboard server stopped.")


def cmd_render() -> None:
    """Fast, offline rebuild of dashboard.json from local SQLite state (zero network/orders)."""
    pool = load_pool()
    strategy_cfg = load_strategy()
    local = load_local()
    with Store(DATA_DIR / "fund230.db") as store:
        bt = run_or_load_backtest(store, pool, strategy_cfg)
        decs = store.list_decisions(limit=1)
        mode = ((decs[0].get("_meta") or {}).get("mode") if decs else None) or (
            "live" if local.get("live_enabled") else "dry-run"
        )
        cached_holdings = store.get_meta("cached_holdings", [])
        out = build_and_write_outputs(
            store=store,
            pool=pool,
            strategy_cfg=strategy_cfg,
            backtest_data=bt,
            latest_decision=decs[0] if decs else None,
            live_holdings=cached_holdings,
            mode=mode,
        )
    print(json.dumps({"ok": True, "mode": mode, "outputs": {k: str(v) for k, v in out.items()}}, ensure_ascii=False, indent=2))


def _is_port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def cmd_daily(dry_run: bool = False, force: bool = False, port: int = 8230) -> None:
    """One-shot 14:15 daily routine: signal -> live order & verify -> dashboard JSON -> concise handoff summary."""
    t0 = time.monotonic()
    local = load_local()
    if not dry_run and not bool(local.get("live_enabled", False)):
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "config/local.json 中 live_enabled 为 false，请开启后再执行 daily，或追加 --dry-run 演练",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        sys.exit(1)

    res = run_trade_pipeline(
        dry_run=dry_run,
        force_non_trading_day=force,
        notify_writer=False,
    )
    elapsed_sec = round(time.monotonic() - t0, 2)
    dashboard_online = _is_port_open(port)
    base_url = f"http://127.0.0.1:{port}"

    if res.get("skipped"):
        print(
            json.dumps(
                {
                    "ok": True,
                    "handoff_summary": {
                        "skipped": True,
                        "reason": res.get("reason", ""),
                        "elapsed_sec": elapsed_sec,
                        "dashboard_url": f"{base_url}/",
                        "dashboard_online": dashboard_online,
                    },
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    decision = res.get("decision") or {}
    outputs = res.get("outputs") or {}
    orders = [
        {
            "short_name": _short_fund_name(o.get("fund_code", ""), o.get("fund_name", "")),
            "fund_code": o.get("fund_code", ""),
            "amount": o.get("amount", 0.0),
            "status": o.get("status", ""),
        }
        for o in (res.get("order_results") or [])
    ]

    summary = {
        "trade_date": res.get("trade_date", ""),
        "mode": res.get("mode", "dry-run"),
        "elapsed_sec": elapsed_sec,
        "already_executed": bool(res.get("already_executed", False)),
        "preserved_live_record": bool(res.get("preserved_live_record", False)),
        "headline": decision.get("headline", ""),
        "valuation_alerts": decision.get("valuation_alerts", []),
        "intraday_blocked": decision.get("intraday_blocked", []),
        "orders": orders,
        "daily_report": outputs.get("daily_report", ""),
        "dashboard_json": outputs.get("dashboard", ""),
        "dashboard_url": f"{base_url}/",
        "dashboard_online": dashboard_online,
        "shot_urls": {
            "radar_wechat": f"{base_url}/?shot=card-radar&w=680",
            "radar_xhs": f"{base_url}/?shot=card-radar&w=460",
            "poster_wechat": f"{base_url}/?shot=card-daily-poster&w=680",
            "poster_xhs": f"{base_url}/?shot=card-daily-poster&w=460",
            "returns_wechat": f"{base_url}/?shot=card-returns&w=680",
            "perf_wechat": f"{base_url}/?shot=card-perf&w=680",
        },
    }
    print(json.dumps({"ok": True, "handoff_summary": summary}, ensure_ascii=False, indent=2))


def _scheduler_template_for_os(system_name: str) -> str:
    lower = system_name.lower()
    if lower == "darwin":
        return "ops/install_macos_launchd.sh"
    if lower == "windows":
        return "ops/windows_task_scheduler.ps1"
    return "ops/crontab.example"


def build_doctor_report() -> dict:
    """Fast, offline environment & onboarding check for humans and AI agents."""
    local = load_local()
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info >= (3, 9)
    system_name = platform.system()
    local_cfg_path = PROJECT_ROOT / "config" / "local.json"
    db_path = DATA_DIR / "fund230.db"
    dash_path = DATA_DIR / "dashboard.json"

    fuyao_key, _ = resolve_fuyao_key()
    fuyao_configured = bool(fuyao_key)
    aijijin_path = shutil.which("aijijin")
    live_enabled = bool(local.get("live_enabled", False))
    port = int(local.get("dashboard_port", 8230))
    py_cmd = "py -3" if system_name.lower() == "windows" else "python3"

    next_steps = []
    if not db_path.is_file():
        next_steps.append(f"{py_cmd} workflows/cli.py init")
    next_steps.append(f"{py_cmd} workflows/cli.py run --dry-run")
    if not _is_port_open(port):
        next_steps.append(f"{py_cmd} workflows/cli.py serve --port {port}")

    return {
        "ok": py_ok,
        "python": {"version": py_ver, "ok": py_ok, "recommended_cmd": py_cmd},
        "platform": {
            "system": system_name,
            "scheduler_template": _scheduler_template_for_os(system_name),
        },
        "config": {
            "local_json_exists": local_cfg_path.is_file(),
            "live_enabled": live_enabled,
            "mode": "live" if live_enabled else "dry-run",
        },
        "providers": {
            "fuyao_key_configured": fuyao_configured,
            "active_data_provider": "fuyao_api" if fuyao_configured else "public_nav_fallback (zero-key)",
            "broker_cli_installed": bool(aijijin_path),
        },
        "state": {
            "db_initialized": db_path.is_file(),
            "dashboard_json_exists": dash_path.is_file(),
            "dashboard_port": port,
            "dashboard_online": _is_port_open(port),
        },
        "next_steps": next_steps,
    }


def cmd_doctor() -> None:
    report = build_doctor_report()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["ok"]:
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="daily-100-fund CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="Fast offline environment and onboarding check for users and AI agents")

    p_init = sub.add_parser("init", help="Incremental sync + cached 3y backtest + dashboard JSON")
    p_init.add_argument("--force-backtest", action="store_true", help="Force recompute historical backtest")

    sub.add_parser("precheck", help="13:55 pre-market health check")

    p_run = sub.add_parser("run", help="14:15 decision, optional live execution, and dashboard refresh")
    p_run.add_argument("--dry-run", action="store_true", help="Do not submit real orders")
    p_run.add_argument("--force", action="store_true", help="Run even on non-trading days")
    p_run.add_argument("--notify-writer", action="store_true", help="Trigger writer conversation handoff")

    p_daily = sub.add_parser("daily", help="Fast 14:15 daily routine returning concise handoff_summary")
    p_daily.add_argument("--dry-run", action="store_true", help="Do not submit real orders")
    p_daily.add_argument("--force", action="store_true", help="Run even on non-trading days")
    p_daily.add_argument("--port", type=int, default=int(load_local().get("dashboard_port", 8230)))

    sub.add_parser("reconcile", help="09:00 T+1 holdings & benchmark reconciliation")
    sub.add_parser("render", help="Rebuild dashboard JSON from cached SQLite state (offline)")

    p_serve = sub.add_parser("serve", help="Start local dashboard web server")
    p_serve.add_argument("--port", type=int, default=int(load_local().get("dashboard_port", 8230)))
    p_serve.add_argument("--demo", action="store_true", help="Serve built-in sanitized demo data without API keys")

    args = parser.parse_args()
    if args.command == "doctor":
        cmd_doctor()
    elif args.command == "init":
        cmd_init(force_backtest=args.force_backtest)
    elif args.command == "precheck":
        print(json.dumps(run_precheck(), ensure_ascii=False, indent=2))
    elif args.command == "run":
        res = run_trade_pipeline(
            dry_run=args.dry_run,
            force_non_trading_day=args.force,
            notify_writer=args.notify_writer,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.command == "daily":
        cmd_daily(dry_run=args.dry_run, force=args.force, port=args.port)
    elif args.command == "reconcile":
        print(json.dumps(run_reconcile(), ensure_ascii=False, indent=2))
    elif args.command == "render":
        cmd_render()
    elif args.command == "serve":
        cmd_serve(args.port, demo=args.demo)


if __name__ == "__main__":
    main()
