<div align="center">

# daily-100-fund

### Autonomous 100-CNY/Day Mutual Fund DCA Agent

**Zero Dependencies · 3 Transparent Rules · Public Real-Money Tracker**

[简体中文](README.md) · **English**

[![Live Dashboard](https://img.shields.io/badge/🔴_LIVE_DASHBOARD-Track_Real_Money_Performance-DB2142?style=for-the-badge)](https://cp3hxc.github.io/daily-100-fund/)
[![Unit Tests](https://github.com/cp3hxc/daily-100-fund/actions/workflows/ci.yml/badge.svg)](https://github.com/cp3hxc/daily-100-fund/actions/workflows/ci.yml)
[![HOL Plugin Scanner](https://github.com/cp3hxc/daily-100-fund/actions/workflows/hol-plugin-scanner.yml/badge.svg)](https://github.com/cp3hxc/daily-100-fund/actions/workflows/hol-plugin-scanner.yml)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B_Zero_Deps-1F3A5F?style=flat-square)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

[🚀 10-Second Quickstart](#10-second-quickstart) · [📏 3 Plain Rules](#3-plain-rules-strategy-v20) · [🤖 AI Agent Setup](#10-second-quickstart) · [❓ FAQ](#faq)

</div>

---

> [!IMPORTANT]
> ### 🔴 Live Public Real-Money Dashboard
>
> **👉 [Open Live Dashboard: cp3hxc.github.io/daily-100-fund](https://cp3hxc.github.io/daily-100-fund/)**
>
> | Daily Ticket | Trading Cadence | Sync Behavior | Live vs. Backtest |
> | :--- | :--- | :--- | :--- |
> | **100 CNY** base (`1x/1.5x/2x`)<br/>**300 CNY** daily cap | `14:15` decision on trading days<br/>`09:00` next-day T+1 reconcile | Auto-sanitized & pushed from local runner to GitHub Pages<br/>*(skips holidays; resumes on next run if host is offline)* | Strictly separates **live holdings** from **3-year backtests** — never mixes simulated curves with real P&L |

<p align="center">
  <a href="https://cp3hxc.github.io/daily-100-fund/" target="_blank">
    <img src="docs/assets/dashboard-overview.png" alt="daily-100-fund Live Public Dashboard" width="100%" />
  </a>
  <br />
  <em>▲ Click to open Live Dashboard v2.0 (warm light paper theme · Workbench / Public view toggle, 14:15 risk strip, P&L + action calendar, and clean single-card capture)</em>
</p>

---

## What Is This? (In 3 Plain Points)

Most open-source AI trading repos install dozens of packages and burn tokens having LLM personas debate synthetic paper trades — yet still leave you guessing right before market close.

`daily-100-fund` does the opposite:
1. **No price-prediction black box**: deterministic valuation rules you can audit in 30 seconds.
2. **Zero-friction setup**: pure Python 3.9+ stdlib + SQLite — **no `pip install`, no API keys** needed to fetch real NAV and run a 3-year backtest in 5 seconds.
3. **Read-only by default**: defaults to `live_enabled: false` (dry-run). Never places a real order unless you explicitly opt in.

---

## 3 Plain Rules (Strategy V2.0)

Tracks **9 low-fee cross-market mutual funds** (5 China A-share equities: CSI 300 / CSI 500 / ChiNext / STAR 50 / CSI Dividend + 1 US equity: **S&P 500** + 2 defensive: Gold / Policy Bank Bonds + 1 cash-reserve **Short-Duration Bond Piggybank** — fully customizable in [`config/pool.json`](config/pool.json), with automatic QDII quota backup fallback).

Every trading day at `14:15`, base unit is **100 CNY**, capped at **300 CNY/day**:

1. **Scale into cheap equities (`1.0x / 1.5x / 2.0x`)**: dynamically sizes buys by valuation depth (`100` / `150` / `200 CNY`), picking up to 2 undervalued tracks within the **300 CNY daily cap** (pausing any single track at `>= 25%` portfolio weight). Built-in **intraday anti-chase guards**: blocks buys surging `> +2%` intraday, boosts dips `<= -1.5%`, and flags single-day 5Y PE jumps `> 15%`.
2. **Gold & Bond cushion + Short-Bond Piggybank**: tops up Gold or Policy Bonds when combined weight is below 30% (capped at 40%). **When all equities are expensive, routes 100 CNY into the Short-Duration Bond Piggybank** (up to 30% weight) so saving momentum continues without chasing highs.
3. **Trim winners & reload from the Piggybank**: trims `20%` from overbought equities or Gold (`>= +8%` above 60-day MA) after a 15-trading-day cooldown with a **FIFO `>= 7`-day penalty-free guard**; when deep-discount equities appear and the Piggybank holds `>= 200 CNY` (`>= 7d` zero redeem fee), automatically reloads `25%` as dry powder.

> **3-Year Backtest (`2023-12-18` to `2026-12-15`, 728 trading days)**: Total return **`+21.53%`** (vs. CSI 300 DCA `+7.13%`, `+14.40%` alpha; 9-fund equal-weight `+12.72%`), annualized **XIRR `+12.22%`**, max drawdown **`-15.25%`** (Calmar `0.80`), `0` idle skip days (`192` piggybank save days, `29` dry-powder reloads, `10` gold trims).

<details>
<summary>Exact thresholds & more dashboard cards (PE percentile / 60-day MA / daily poster)</summary>

- **Exact parameters** (see [`config/strategy.json`](config/strategy.json)): A-share equities buy at 5Y PE percentile `< 50%` (`<= 35%` → `1.5x`, `<= 20%` → `2.0x`), STAR 50 uses 60-day MA deviation `<= -3%` (`< -6%` → `1.5x`, `< -10%` → `2.0x`), S&P 500 uses 60-day MA deviation `<= 0%` (`< -4%` → `1.5x`, `>= +8%` → trim); intraday anti-chase `max_intraday_buy_pct: 2.0%`, dip priority `intraday_dip_bonus_pct: -1.5%`, valuation jump alert `pe5y_jump_alert_pct: 15.0%`; all redemptions enforce FIFO `>= 7`-day penalty-free shares and `>= 100 CNY` minimum sell.

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/card-radar.png" alt="9-Asset Valuation Radar" width="100%" />
      <br />
      <sub><b>9-Asset Valuation Radar</b>: A-shares, S&amp;P 500, Gold/Bonds &amp; Piggybank at a glance</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/card-perf.png" alt="3-Year Backtest vs Benchmarks" width="100%" />
      <br />
      <sub><b>3-Year Backtest</b>: +21.53% / XIRR +12.22% vs. 9-fund equal-weight &amp; CSI 300</sub>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/assets/card-poster.png" alt="Daily Decision Poster Card" width="460" />
</p>

</details>

---

## 10-Second Quickstart

<p align="center">
  <img src="docs/assets/demo.gif" alt="daily-100-fund 12-second demo: zero-dependency dry-run to 8-card dashboard" width="100%" />
  <br />
  <em>▲ 12-second walkthrough: zero-dependency doctor check → safe dry-run → 8-card dashboard</em>
</p>

### Option 1: One-Prompt Setup via Your AI Agent (Claude Code / Cursor / WorkBuddy / Doubao / OpenClaw)

Skip the terminal — paste this prompt directly to your agent (guided by the bundled [`SKILL.md`](SKILL.md), works on Windows & macOS):

```text
Deploy https://github.com/cp3hxc/daily-100-fund locally in safe dry-run mode:
1. If git is unavailable, download and extract the GitHub main branch ZIP;
2. Run workflows/cli.py doctor (use python3, python, or py -3 on Windows) to verify Python >= 3.9;
3. Keep live_enabled: false (read-only dry-run), then run init and run --dry-run;
4. Start the local 8-card dashboard (serve --port 8230) and share the URL plus today's simulated decision.
```

### Option 2: Zero-Server Daily Push via GitHub Actions (No Local PC Needed 🔥)

1. Click **`Use this template`** (or **Fork**) to copy this repo to your account;
2. Add repository variable `ENABLE_DAILY_BRIEF=true` under `Settings → Secrets and variables → Actions`;
3. Optionally add secrets `NOTIFIER_PROVIDER` (`serverchan` / `pushplus` / `wecom` / `feishu`) and `NOTIFIER_TOKEN` to receive read-only 14:15 trading-day briefings on your phone (or click `Run workflow` in the Actions tab anytime).

### Option 3: Run 4 Commands Yourself (Zero Dependencies, Zero Keys)

```bash
git clone https://github.com/cp3hxc/daily-100-fund.git && cd daily-100-fund
python3 workflows/cli.py init          # Fetch 3–5Y real NAV + run 3-year backtest
python3 workflows/cli.py run --dry-run # Generate today's simulated decision (no orders)
python3 workflows/cli.py serve         # Open http://127.0.0.1:8230 for the 8-card dashboard
```

> **Just want an instant offline preview?** Skip `init` and run `python3 workflows/cli.py serve --demo`.

### Option 4: Cloud-Only Chat Agents (Doubao Web / Coze / Dify — Zero Deployment)

Point any cloud workflow directly at the sanitized live JSON feed for daily valuation briefings:
- Public JSON: `https://cp3hxc.github.io/daily-100-fund/data/dashboard.json`

<details>
<summary>Advanced: Pro PE Data / Daily 14:15 Scheduler / Opt-In Live Execution</summary>

1. **Upgrade to 5Y PE Percentiles (optional)**: set `FUYAO_API_KEY` ([Fuyao API](https://fuyao.aicubes.cn/docs/quickstart/)).
2. **Automate daily runs**: `python3 workflows/cli.py doctor` recommends the matching OS template (`ops/install_macos_launchd.sh`, `ops/windows_task_scheduler.ps1`, or `ops/crontab.example`).
3. **Opt-in live execution (optional)**:
   - Copy config: `cp config/local.example.json config/local.json`
   - Install & authorize [Hithink-Tech-Org/ThsFund-Skill](https://github.com/Hithink-Tech-Org/ThsFund-Skill) (`aijijin >= 0.3.0`)
   - Set `"live_enabled": true` in `config/local.json` and run `python3 workflows/cli.py daily`.

</details>

---

## Safety Guardrails & Architecture

- **Read-only default**: never touches any brokerage CLI unless `live_enabled: true` is explicitly set.
- **Idempotent & zero auto-retry**: blocks duplicate same-day orders; halts immediately on timeout/errors until order state is manually verified.
- **Strict sanitization**: `config/local.json` and `data/` are gitignored; [`scripts/sync_live_dashboard.py`](scripts/sync_live_dashboard.py) enforces a field allowlist and regex checks before syncing to GitHub Pages.

<details>
<summary>View automated pipeline & directory tree (pure Python stdlib, pluggable providers)</summary>

```mermaid
flowchart LR
    A["13:55 Precheck<br/>precheck"] --> B["14:15 Incremental Fetch<br/>SQLite"]
    B --> C["Deterministic Engine<br/>0–3 Decisions"]
    C --> D{"live_enabled?"}
    D -- "false (default)" --> E["dry-run Simulation"]
    D -- "true (opt-in)" --> F["Sub-Account Order<br/>Idempotent / No Retry"]
    F --> G["Rebuild & Sanitized Sync to Pages"]
    G --> H["Next Day 09:00 T+1 Reconcile"]
```

```text
daily-100-fund/
├── SKILL.md                        # Cross-harness AI Agent Skill & onboarding SOP
├── config/                         # pool.json / strategy.json / local.example.json
├── core/                           # SQLite store, data providers, strategy, backtest, broker, dashboard
├── workflows/                      # doctor / init / precheck / daily / run / reconcile / render / serve
├── dashboard/                      # Zero-build 8-card static web dashboard (HTML/CSS/JS)
├── docs/                           # GitHub Pages live dashboard & README screenshots
├── scripts/sync_live_dashboard.py  # Local live -> GitHub Pages sanitized sync script
├── ops/                            # macOS launchd / Windows Task Scheduler / Linux cron templates
└── tests/                          # Unit tests (CI verified on Python 3.11 / 3.12 / 3.13)
```

> Want to bring your own market or broker? Extend `core/data_provider.py` and `core/broker_ths.py` to reuse the entire strategy engine, backtester, and 8-card dashboard. PRs welcome!

</details>

---

## FAQ

- **Why does the live return curve show `--` at the very beginning?**
  China mutual funds settle on T+1 (orders at 14:15 confirm shares the next trading day). The live curve starts plotting right after the first T+1 reconciliation — backtest data is never used as a stand-in.
- **Can I use it without API keys or a brokerage account?**
  Yes. The built-in zero-key public NAV provider lets you run real daily valuation checks and simulated decisions out of the box.
- **Who is this for / not for?**
  Built for disciplined small-ticket DCA with transparent logs. **Not** for anyone looking for AI price predictions or guaranteed returns.

---

## Disclaimer

This repository is an open-source technical tool and personal small-ticket DCA experiment log. **Not financial advice, return guarantees, or fund recommendations.** Historical backtests do not predict future returns. Not officially affiliated with Hithink / Tonghuashun or any fund company.

If this open-code, live-money experiment resonates with you, consider giving it a **Star** to follow along!
