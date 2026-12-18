<div align="center">

# daily-100-fund

### 每天两点半，让 AI 帮我花 100 块买基金

**零第三方依赖 · 3 条透明规则 · 真金白银实盘公开**

**简体中文** · [English](README_EN.md)

[![Live Dashboard](https://img.shields.io/badge/🔴_LIVE_实盘看板-点击围观实时持仓与决策-DB2142?style=for-the-badge)](https://cp3hxc.github.io/daily-100-fund/)
[![Unit Tests](https://github.com/cp3hxc/daily-100-fund/actions/workflows/ci.yml/badge.svg)](https://github.com/cp3hxc/daily-100-fund/actions/workflows/ci.yml)
[![HOL Plugin Scanner](https://github.com/cp3hxc/daily-100-fund/actions/workflows/hol-plugin-scanner.yml/badge.svg)](https://github.com/cp3hxc/daily-100-fund/actions/workflows/hol-plugin-scanner.yml)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B_零依赖-1F3A5F?style=flat-square)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

[🚀 10 秒上手](#10-秒上手) · [📏 3 条人话规则](#规则就-3-条大白话策略-v20) · [🤖 WorkBuddy / 豆包接入](#10-秒上手) · [❓ 常见问题](#常见问题)

</div>

---

> [!IMPORTANT]
> ### 🔴 实时公开实盘看板（真金白银，全网围观）
>
> **👉 [点击直达在线实盘看板：cp3hxc.github.io/daily-100-fund](https://cp3hxc.github.io/daily-100-fund/)**
>
> | 实盘预算 | 交易节奏 | 看板同步机制 | 实盘与回测隔离 |
> | :--- | :--- | :--- | :--- |
> | 基础 **100 元/份** (`1x/1.5x/2x`)<br/>单日封顶 **300 元** | 每个交易日 `14:15` 决策<br/>次日 `09:00` T+1 对账 | 本机实盘运行后**自动脱敏同步**至 GitHub Pages<br/>*(非交易日不更新；若本机离线则顺延至下次运行)* | 8 卡看板严格隔离**真实实盘**与**近 3 年回测**，<br/>绝不拿回测曲线冒充实盘 |

<p align="center">
  <a href="https://cp3hxc.github.io/daily-100-fund/" target="_blank">
    <img src="docs/assets/dashboard-overview.png" alt="daily-100-fund 实时公开实盘看板" width="100%" />
  </a>
  <br />
  <em>▲ 点击图片直达在线实盘看板 v2.0（纯浅色暖纸主题 · 支持「完整工作台 / 公开出图视图」切换、14:15 风控体检条、盈亏+发车双维度月历与单卡纯净截图）</em>
</p>

---

## 这是干嘛的？（3 句人话）

GitHub 上很多 AI 炒股项目装几十个包、让几个大模型互相吵架烧 Token，真到下午两点半收盘前，你还是不知道买哪只。

我只想要一个**简单、靠谱、敢真盘跑**的小工具：
1. **不靠 AI 猜涨跌**：只按估值水位做确定性决策，30 秒就能看懂全部代码，没有黑盒。
2. **零门槛跑起来**：纯 Python 3.9+ 标准库 + SQLite，**不用 `pip install`、不用 API Key**，5 秒拉真实净值出结果。
3. **默认绝不动钱**：默认纯只读演练（`live_enabled: false`），只有你手动开启开关并授权交易 CLI 后才会下单。

---

## 规则就 3 条大白话（策略 V2.0）

盯 **9 只跨市场低费率场外基金**（5 只 A 股宽基：沪深300 / 中证500 / 创业板 / 科创50 / 中证红利 + 1 只美股：**标普500** + 2 只防守：黄金 / 国开债 + 1 只弹药库：**超短债存钱罐**，全部可在 [`config/pool.json`](config/pool.json) 自由替换，QDII 限购自动切换备用标的）。

每个交易日 `14:15`，基础份额 **100 元**，单日总预算封顶 **300 元**：

1. **便宜就加码买权益（`1.0x / 1.5x / 2.0x` 系数）**：按估值深度动态加权——常规低估 `100 元 (1x)`、中度低估 `150 元 (1.5x)`、深度低估 `200 元 (2x)`，最多挑 2 只且总预算严格控制在 **300 元封顶**（单只仓位 `>= 25%` 暂停加仓）。内置 **盘中防翻车硬过滤**：盘中急拉 `> +2%` 自动拦截防追高，急跌 `<= -1.5%` 优先加分，近 5 年 PE 分位单日跳变 `> 15%` 自动标黄告警。
2. **留黄金国债打底 + 高位自动存「超短债存钱罐」**：黄金+国债合计不到 30%（上限 40%）时补 100 元更便宜的金或债；**全市场偏贵买不下权益时，自动把 100 元存进超短债存钱罐**（兼具攒钱与零空转，上限 30%），绝不追高也不荒废存钱习惯。
3. **涨贵了高切低 + 大跌从存钱罐抽弹药**：权益或黄金（偏离 60 日均线 `>= +8%`）涨贵或超仓且满 15 个交易日冷却期，按 **FIFO `>= 7` 天免 1.5% 惩罚费**守卫卖出 `20%` 落袋换进便宜的；当出现深度低估机会且超短债持仓 `>= 200 元`（满 7 天免赎回费）时，自动抽调 `25%` 弹药加码抄底。

> **近 3 年同口径历史回测（`2023-12-18 ~ 2026-12-15`，728 个交易日）**：总收益 **`+21.53%`**（同期沪深 300 定投 `+7.13%`，超额 `+14.40%`；9 只等权定投 `+12.72%`），年化 **XIRR `+12.22%`**，最大回撤 **`-15.25%`**（Calmar `0.80`），`0` 天观望空转（含 `192` 天存钱罐攒钱、`29` 次低估抽弹药、`10` 次黄金高位止盈）。

<details>
<summary>查看具体阈值参数与完整截图（PE 分位 / 60 日均线 / 每日战报）</summary>

- **精确参数**（详见 [`config/strategy.json`](config/strategy.json)）：A 股宽基看近 5 年 PE 分位 `< 50%`（`<= 35%` 为 `1.5x`，`<= 20%` 为 `2.0x`），科创 50 改用 60 日均线偏离 `<= -3%`（`< -6%` 为 `1.5x`，`< -10%` 为 `2.0x`），标普 500 改用 60 日均线偏离 `<= 0%`（`< -4%` 为 `1.5x`，`>= +8%` 触发止盈）；盘中防追高 `max_intraday_buy_pct: 2.0%`、急跌优先 `intraday_dip_bonus_pct: -1.5%`、估值单日跳变告警 `pe5y_jump_alert_pct: 15.0%`；所有赎回强制执行 FIFO `>= 7` 天免惩罚费与最低 `100` 元起卖守卫。

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/card-radar.png" alt="9 只基金估值水位表" width="100%" />
      <br />
      <sub><b>9 大资产估值水温表</b>：一眼扫出 A 股 / 标普500 / 金债 / 存钱罐水位</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/card-perf.png" alt="近 3 年历史回测 vs 双基准" width="100%" />
      <br />
      <sub><b>近 3 年历史回测</b>：+21.53% / XIRR +12.22% vs 9 只等权与沪深 300</sub>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/assets/card-poster.png" alt="每日操作战报单卡" width="460" />
</p>

</details>

---

## 10 秒上手

<p align="center">
  <img src="docs/assets/demo.gif" alt="daily-100-fund 12 秒快速演示：零依赖演练到 8 卡看板" width="100%" />
  <br />
  <em>▲ 12 秒看完全流程：零依赖环境自检 → 演练决策 → 8 卡实时看板</em>
</p>

### 方式一：一句话让 AI Agent 帮你自动装（WorkBuddy / 豆包桌面端 / Claude Code / Cursor / OpenClaw）

不想敲命令行？直接把下面这段话复制发给你的 Agent（内置保姆级 [`SKILL.md`](SKILL.md) 引导，Windows / macOS 通用）：

```text
请帮我把 https://github.com/cp3hxc/daily-100-fund 部署到本地并跑通演练模式：
1. 如果本机没装 git，可以直接下载 GitHub 仓库 ZIP 解压；
2. 先运行 workflows/cli.py doctor 检查 Python(>=3.9，Windows 兼容 py -3 / python) 环境；
3. 严禁开启实盘下单（保持默认 live_enabled: false），依次运行 init 和 run --dry-run；
4. 启动本地 8 卡看板（serve --port 8230），把浏览器访问地址和今日模拟决策摘要发给我。
```

### 方式二：零电脑开机——白嫖 GitHub Actions 每天 14:15 手机推送（推荐 🔥）

不想在自己电脑装环境或挂定时任务？本仓库已开启 **Template Repository**：
1. 点击右上角绿色 **`Use this template`**（或 **Fork**）复制到你自己的仓库；
2. 在仓库 `Settings → Secrets and variables → Actions` 中添加 Variable `ENABLE_DAILY_BRIEF=true`；
3. 按需添加推送 Secret：`NOTIFIER_PROVIDER`（支持 `serverchan` / `pushplus` / `wecom` / `feishu`）与 `NOTIFIER_TOKEN`，每个交易日 `14:15` 自动发送纯只读估值日报到你手机（也可以在 `Actions` 页手动点击 `Run workflow` 立刻体验）。

### 方式三：自己敲 4 行命令（零依赖、零 Key 跑真实数据）

```bash
git clone https://github.com/cp3hxc/daily-100-fund.git && cd daily-100-fund
python3 workflows/cli.py init          # 免费拉取 9 只基金近 3~5 年真实净值 + 跑回测
python3 workflows/cli.py run --dry-run # 生成今天的模拟买/不买决策（纯演练，不下单）
python3 workflows/cli.py serve         # 打开 http://127.0.0.1:8230 看你的 8 卡看板
```

> **只需要离线看一眼效果？** 跳过 `init`，直接 `python3 workflows/cli.py serve --demo`（3 秒启动内置演示看板）。

### 方式四：网页版豆包 / 扣子等纯云端 Agent（零部署）

直接把每日同步的公开脱敏接口喂给云端 Agent，即可搭建“每日估值播报助手”：
- 公开数据 JSON：`https://cp3hxc.github.io/daily-100-fund/data/dashboard.json`

<details>
<summary>进阶配置：升级 PE 估值数据源 / 每天 14:15 定时运行 / 解锁实盘</summary>

1. **升级 PE 估值源（可选）**：设置环境变量 `FUYAO_API_KEY`（[同花顺 Fuyao API](https://fuyao.aicubes.cn/docs/quickstart/)），自动从 60 日均线升级为近 5 年 PE 分位 + 盘中快照。
2. **每天自动定时跑**：运行 `python3 workflows/cli.py doctor` 会自动匹配当前系统的定时任务模板（`ops/install_macos_launchd.sh`、`ops/windows_task_scheduler.ps1`、`ops/crontab.example`）。
3. **解锁真实实盘（可选）**：
   - 复制配置：`cp config/local.example.json config/local.json`；
   - 安装授权 [Hithink-Tech-Org/ThsFund-Skill](https://github.com/Hithink-Tech-Org/ThsFund-Skill)（`aijijin >= 0.3.0`，支持独立分仓与 0 折申购费）；
   - 确认规则后将 `config/local.json` 中 `"live_enabled"` 改为 `true`，日常执行 `python3 workflows/cli.py daily`。

</details>

---

## 安全红线与架构

- **默认纯只读**：未手动修改 `live_enabled: true` 绝不触发任何交易接口。
- **防重 + 严禁自动重试**：同日已有实盘订单拒绝重复提交；下单超时或异常立即中止，必须先查单核对，绝不盲目重试。
- **隐私物理隔离**：`config/local.json` 与 `data/` 默认 `.gitignore`；公开看板同步脚本 [`scripts/sync_live_dashboard.py`](scripts/sync_live_dashboard.py) 带字段白名单与正则脱敏，不泄露账号、分仓 ID 或本机路径。

<details>
<summary>查看自动化闭环图与工程目录（纯 Python 标准库，可扩展任意数据源/券商）</summary>

```mermaid
flowchart LR
    A["13:55 盘前自检<br/>precheck"] --> B["14:15 增量拉数<br/>SQLite"]
    B --> C["规则引擎算水位<br/>0~3 只决策"]
    C --> D{"live_enabled?"}
    D -- "false (默认)" --> E["dry-run 演练"]
    D -- "true (手动开启)" --> F["独立分仓下单<br/>防重/禁重试"]
    F --> G["刷新看板 + 脱敏推 Pages"]
    G --> H["次日 09:00 T+1 对账"]
```

```text
daily-100-fund/
├── SKILL.md                        # 跨平台 AI Agent Skill 引导规范
├── config/                         # pool.json / strategy.json / local.example.json
├── core/                           # SQLite 存储、数据客户端、纯函数策略、回测、交易适配器、看板构建
├── workflows/                      # doctor / init / precheck / daily / run / reconcile / render / serve
├── dashboard/                      # 零构建 8 卡静态 Web 看板（HTML + CSS + JS）
├── docs/                           # GitHub Pages 实时公开看板 + 截图资源
├── scripts/sync_live_dashboard.py  # 本机实盘 -> GitHub Pages 自动脱敏同步脚本
├── ops/                            # macOS launchd / Windows 任务计划 / Linux cron 模板
└── tests/                          # 单元测试（GitHub Actions Python 3.11/3.12/3.13 验证）
```

> 想换成你自己的数据源或券商？只需扩展 `core/data_provider.py` 与 `core/broker_ths.py`，策略、回测和 8 卡看板均可直接复用，欢迎提 PR！

</details>

---

## 常见问题

- **为什么实盘刚开始时，收益曲线显示 `--`？**
  场外基金实行 T+1 确认（今天 14:15 申购，次日确认份额）。完成首笔 T+1 对账后，实盘收益曲线会自动开始绘制，绝不用历史回测数据充数。
- **不买 API Key、不绑实盘账号也能用吗？**
  可以。内置免 Key 公开净值源，零配置就能每天跑真实净值、看估值水位表和模拟决策。
- **适合谁 / 不适合谁？**
  适合想用纪律管住手、每天小额定投透明记账的人；**不适合**想靠 AI 预测明天涨停或追求稳赚不赔的人。

---

## 免责声明

本项目为开源技术工具与个人小额定投实验记录，**不构成任何投资建议、收益承诺或基金推荐**；历史回测不代表未来收益；与同花顺及任何基金公司无官方隶属关系。

如果这个“每天 100 块、代码与实盘全公开”的小实验对你有启发，欢迎点个 **Star** 围观后续实盘走势！
