---
name: daily-100-fund
description: Zero-dependency Python mutual fund DCA backtesting, valuation radar, and static dashboard skill with read-only dry-run default.
license: MIT
---

# daily-100-fund（两点半百元定投 Agent）

开源、零第三方依赖（Python 3.9+ 标准库）的场外基金定投管理与可视化看板套件。兼容 **Claude Code / Cursor / Codex / Antigravity / WorkBuddy** 等任意支持 `SKILL.md` 的 Agent Harness。

## 核心规则（策略 V2.0 · 3 条大白话）

盯 **9 只跨市场基金**（5 只 A 股宽基 + **标普500** + 黄金/国开债 + **超短债存钱罐**），基础份额 **100 元**（支持 `1x / 1.5x / 2x` 估值加权系数），单日总预算封顶 **300 元**：

1. **便宜加码买权益（1x / 1.5x / 2x）**：常规低估 `100 元`、中度低估 `150 元`、深度低估 `200 元`（最多 2 只且不超 300 元封顶，单只仓位 `>= 25%` 暂停加仓）；内置盘中急拉 `> +2%` 防追高拦截与 QDII 限购自动切换备用标的。
2. **留黄金国债打底 + 高位存超短债存钱罐**：黄金+国债不到 30%（上限 40%）时补 100 元金或债；若权益全线偏贵买不下，自动存 100 元进超短债存钱罐（上限 30%），既不追高也不荒废攒钱习惯。
3. **涨贵高切低 + 低估抽弹药**：权益或黄金涨贵/超仓且满 15 个交易日冷却期，按 FIFO `>= 7` 天免 1.5% 惩罚费卖出 20% 落袋；出现深度低估机会且超短债持仓 `>= 200 元`（满 7 天免赎回费）时自动抽调 25% 弹药抄底。

## 首次部署与交互式引导流程（Agent Onboarding SOP）

当用户通过 **WorkBuddy、豆包桌面端/工作台、Claude Code、Cursor、Antigravity、Codex、OpenClaw** 等 Agent 要求“帮我部署/上手 daily-100-fund”时，按以下 4 步自动完成，全程无需用户手敲命令：

1. **获取代码（兼容无 `git` 的 Windows/macOS 环境）**：
   - 有 `git` 时执行 `git clone https://github.com/cp3hxc/daily-100-fund.git`；
   - 若用户本机未安装 `git`，直接下载 `https://github.com/cp3hxc/daily-100-fund/archive/refs/heads/main.zip` 并解压到用户工作目录。
2. **环境自检（自动兼容 `python3` / `python` / `py -3`）**：
   - 在项目根目录运行 `python3 workflows/cli.py doctor`（Windows 可用 `py -3` 或 `python`），确认 Python 版本 `>= 3.9` 且零第三方依赖；
   - 默认保持 `live_enabled: false`（纯只读/演练），**未获用户明确确认前绝不开启实盘下单**。
3. **零 Key 首跑与看板预览（约 5 秒）**：
   - 依次执行 `workflows/cli.py init` → `workflows/cli.py run --dry-run` → 启动 `workflows/cli.py serve --port 8230`；
   - 将本地看板地址 `http://127.0.0.1:8230` 与今日模拟决策摘要反馈给用户。
4. **按需渐进引导（用户确认后再配置）**：
   - **自定义基金池**：引导修改 `config/pool.json` 与 `config/strategy.json`；
   - **每天 14:15 自动定时运行**：根据 `doctor` 返回的 `platform.scheduler_template` 引导配置 `ops/install_macos_launchd.sh`（macOS）、`ops/windows_task_scheduler.ps1`（Windows）或 `ops/crontab.example`（Linux）；
   - **升级 PE 估值或接入实盘**：可选配置 `FUYAO_API_KEY` 或安装 `aijijin` CLI，并在用户确认分仓与规则后才将 `config/local.json` 中 `live_enabled` 设为 `true`。

## 纯云端 / 无本地终端 Agent 用法（豆包网页版 / 豆包工作流 / 扣子）

若当前 Agent 无法执行本地 Python 命令，可直接读取每日自动更新的公开脱敏数据接口，实现零部署估值播报与复盘问答：

- 公开 JSON：`https://cp3hxc.github.io/daily-100-fund/data/dashboard.json`
- 公开看板：`https://cp3hxc.github.io/daily-100-fund/`

## 常用命令（在项目根目录执行）

- **环境与上手自检（离线毫秒级）**：`python3 workflows/cli.py doctor`
- **零配置预览看板（无需 Key / 账号）**：`python3 workflows/cli.py serve --demo`
- 初始化增量缓存与 3 年历史基准回测：`python3 workflows/cli.py init`
- 13:55 盘前健康检查（交易日、数据源、登录态、分仓校验）：`python3 workflows/cli.py precheck`
- **14:15 模拟演练（默认安全，不下单）**：`python3 workflows/cli.py run --dry-run`
- **14:15 一键日更直通执行（需显式开启 `live_enabled: true`）**：`python3 workflows/cli.py daily`
- 次日 09:00 T+1 对账与增量更新对比基准：`python3 workflows/cli.py reconcile`
- 离线仅重刷看板 JSON（不连网、不下单）：`python3 workflows/cli.py render`
- 启动本地 Web 看板：`python3 workflows/cli.py serve --port 8230`

## 安全边界与红线

- **默认纯只读/演练**：`config/local.example.json` 默认 `live_enabled: false`，未由用户显式修改 `config/local.json` 并确认交易规则前，不得提交任何真实申购或赎回订单。
- **不绕过官方 CLI**：实盘交易必须通过 `aijijin` CLI 完成，禁止拼接未公开 HTTP 请求或读取/打印私有 Token。
- **严禁异常自动重试**：下单报错、超时或结果不明时严禁自动重试，必须先调用 `aijijin trade detail --order-id <id>` 核对真实订单状态；对外输出严禁暴露底层状态码。
- **密钥隔离**：`config/local.json` 与 `data/` 已加入 `.gitignore`，严禁将个人账号信息或密钥提交到代码仓库。
