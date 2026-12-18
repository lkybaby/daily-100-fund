(function () {
  const FALLBACK_SHORT = {
    "460300": "华泰柏瑞沪深300",
    "001052": "华夏中证500",
    "011860": "南方中证1000",
    "110026": "易方达创业板",
    "011614": "工银瑞信科创50",
    "012643": "招商中证红利",
    "050025": "博时标普500",
    "017641": "摩根标普500",
    "007721": "天弘标普500",
    "018064": "华夏标普500",
    "161125": "易方达标普500",
    "016452": "南方纳指100",
    "160213": "国泰纳指100",
    "012752": "建信纳指100",
    "270042": "广发纳指100",
    "000834": "大成纳指100",
    "096001": "大成标普500等权",
    "519981": "长信标普100等权",
    "002610": "博时黄金",
    "003376": "广发国开债",
    "070009": "嘉实超短债",
    "006662": "易方达安悦超短债",
    "005992": "光大超短债",
  };

  const INDEX_TRACK_NAMES = {
    "460300": "沪深300",
    "001052": "中证500",
    "011860": "中证1000",
    "110026": "创业板",
    "011614": "科创50",
    "012643": "中证红利",
    "050025": "美股宽基",
    "017641": "美股宽基",
    "007721": "美股宽基",
    "018064": "美股宽基",
    "161125": "美股宽基",
    "016452": "美股宽基",
    "160213": "美股宽基",
    "012752": "美股宽基",
    "270042": "美股宽基",
    "000834": "美股宽基",
    "096001": "美股宽基",
    "519981": "美股宽基",
    "002610": "黄金",
    "003376": "国开债",
    "070009": "超短债",
    "006662": "超短债",
    "005992": "超短债",
  };

  function indexTrackName(code, trackName, fallback) {
    return trackName || INDEX_TRACK_NAMES[String(code || "")] || fallback || "";
  }

  const CARD_LABELS = {
    "card-daily-poster": "发车战报",
    "card-discipline": "攻防仓位与策略纪律",
    "card-radar": "9 大资产估值水位",
    "card-calendar": "实盘盈亏与发车日历",
    "card-returns": "实盘投资收益",
    "card-perf": "近 3 年历史回测",
    "card-holdings": "当前实盘持仓明细",
    "card-ledger": "实盘交易记录",
  };

  const PRESET_WIDTHS = {
    wide: 1160,
    wechat: 680,
    xhs: 460,
  };

  const state = {
    preset: "wide",
    viewMode: "workbench", // "workbench" | "public"
    drawerTab: "ledger", // "ledger"
    focusCard: "all",
    shotMode: false,
    shotWidth: 680,
    calMonth: null,
    calMetric: "pct", // "pct" | "amt"
    calSelectedDate: null,
    usQuotaExpanded: false,
    expandedHoldingTracks: {},
    data: null,
  };

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function shortName(code, fullName, explicitShort) {
    if (explicitShort) return explicitShort;
    const clean = String(code || "").split(".")[0].trim();
    if (FALLBACK_SHORT[clean]) return FALLBACK_SHORT[clean];
    return String(fullName || clean).replace(/(ETF联接A|联接指数A|指数A|ETF联接|联接A)$/, "");
  }

  function fmtPct(v, digits = 2) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "--";
    const n = Number(v);
    return (n >= 0 ? "+" : "") + n.toFixed(digits) + "%";
  }

  function fmtMoney(v) {
    return Number(v || 0).toLocaleString("zh-CN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }) + " 元";
  }

  function fmtSignedMoney(v) {
    const n = Number(v || 0);
    return (n >= 0 ? "+" : "") + n.toLocaleString("zh-CN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }) + " 元";
  }

  function statusClass(label) {
    if (label === "很便宜" || label === "偏便宜") return "cheap";
    if (label === "偏贵" || label === "偏高") return "high";
    return "fair";
  }

  function buildBoardMap(data) {
    const map = {};
    for (const row of (data.latest_decision || {}).board || []) {
      map[row.code] = row;
    }
    return map;
  }

  function posterPlainTag(item, bInfo) {
    if (item.sell_amount) {
      if (item.sell_kind === "piggybank_reload" || item.asset_class === "short_bond") {
        return { text: "抽弹药", cls: "is-piggy" };
      }
      return { text: "止盈", cls: "is-sell" };
    }
    if (item.is_piggybank || item.asset_class === "short_bond") {
      return { text: "存钱罐", cls: "is-piggy" };
    }
    if (item.asset_class === "gold" || item.asset_class === "bond") {
      return { text: "底仓", cls: "is-def" };
    }
    const mult = Number(item.multiplier || 1);
    if (mult >= 2) {
      return { text: "2x 黄金坑", cls: "is-cheap" };
    }
    if (mult >= 1.5) {
      return { text: "1.5x 加码", cls: "is-cheap" };
    }
    if (bInfo && bInfo.pe5y !== null && bInfo.pe5y !== undefined) {
      const pe = Number(bInfo.pe5y);
      if (pe < 35) return { text: "低位", cls: "is-cheap" };
      if (pe < 50) return { text: "偏低", cls: "is-cheap" };
    }
    return { text: "低吸", cls: "is-cheap" };
  }

  function radarShortStatus(label) {
    if (label === "存钱罐") return { text: "存钱罐", cls: "piggy" };
    if (label === "很便宜") return { text: "很便宜", cls: "cheap" };
    if (label === "偏便宜") return { text: "偏便宜", cls: "cheap" };
    if (label === "偏贵" || label === "偏高") return { text: "偏贵", cls: "high" };
    return { text: "适中", cls: "fair" };
  }

  function applyDrawerTab() {
    document.querySelectorAll(".drawer-tab").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.drawerTab === state.drawerTab);
    });
    const ledgerCard = document.getElementById("card-ledger");
    if (ledgerCard) ledgerCard.classList.toggle("is-active", state.drawerTab === "ledger");
  }

  function applyLayoutState() {
    const body = document.body;
    body.classList.remove(
      "preset-wide",
      "preset-wechat",
      "preset-xhs",
      "focus-mode",
      "shot-mode",
      "compact-card",
      "narrow-returns",
      "public-view"
    );
    body.classList.add("preset-" + state.preset);
    if (state.viewMode === "public") {
      body.classList.add("public-view");
    }

    document.querySelectorAll(".preset-group .studio-btn").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.preset === state.preset);
    });

    document.querySelectorAll(".view-toggle-group .studio-btn").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.viewMode === state.viewMode);
    });

    const isFocused = state.focusCard && state.focusCard !== "all";
    document.querySelectorAll(".canvas .card").forEach((c) => {
      c.classList.toggle("is-focused", isFocused && c.id === state.focusCard);
    });

    const drawer = document.getElementById("privateDrawer");
    if (drawer) {
      const focusInDrawer = isFocused && state.focusCard === "card-ledger";
      drawer.classList.toggle("has-focused-card", focusInDrawer);
    }

    const exitBar = document.getElementById("shotExitBar");
    const selectEl = document.getElementById("focusSelect");
    if (selectEl && selectEl.value !== state.focusCard) {
      selectEl.value = state.focusCard;
    }

    if (state.shotMode && isFocused) {
      body.classList.add("shot-mode");
      body.style.setProperty("--shot-width", state.shotWidth + "px");
      if (state.shotWidth <= 520) body.classList.add("compact-card");
      if (state.shotWidth <= 760) body.classList.add("narrow-returns");
      exitBar.hidden = true;
    } else if (isFocused) {
      body.classList.add("focus-mode");
      const width = PRESET_WIDTHS[state.preset] || 680;
      body.style.setProperty("--shot-width", width + "px");
      if (state.preset === "xhs" || width <= 520) body.classList.add("compact-card");
      if (width <= 760) body.classList.add("narrow-returns");
      exitBar.hidden = false;
      document.getElementById("shotExitLabel").textContent =
        `单卡聚焦：${CARD_LABELS[state.focusCard] || state.focusCard}（${width}px）`;
    } else {
      body.style.removeProperty("--shot-width");
      if (state.preset === "xhs") body.classList.add("compact-card");
      if (state.preset === "wechat" || state.preset === "xhs") body.classList.add("narrow-returns");
      exitBar.hidden = true;
    }

    applyDrawerTab();
  }

  function openPureShot(cardId) {
    const target = cardId && cardId !== "all" ? cardId : "card-daily-poster";
    const w = state.preset === "xhs" ? 460 : state.preset === "wide" ? 820 : 680;
    const url = `${window.location.pathname}?shot=${encodeURIComponent(target)}&w=${w}`;
    window.location.href = url;
  }

  function renderRiskStrip(data) {
    const strip = document.getElementById("riskHealthStrip");
    if (!strip) return;
    const dec = data.latest_decision || {};
    const rs = data.risk_summary || {};
    const alerts = rs.valuation_alerts || dec.valuation_alerts || [];
    const blocked = rs.intraday_blocked || dec.intraday_blocked || [];
    const evalDate = rs.eval_data_date || dec.eval_data_date || dec.trade_date || "--";
    const genTime = String(rs.generated_at || data.generated_at || "").replace("T", " ").slice(0, 16);
    const hasWarn = alerts.length > 0 || blocked.length > 0;

    let itemsHtml = "";
    if (hasWarn) {
      const alertPills = alerts.map((a) => {
        const tName = indexTrackName(a.code, a.track_name, a.code);
        const deltaStr = a.pe5y_delta != null ? `单日变动 ${fmtPct(a.pe5y_delta, 1)}` : (a.message || "估值异常");
        return `<span class="risk-item is-alert">⚠️ <strong>${esc(tName)}</strong> ${esc(deltaStr)}，发文前请核查口径</span>`;
      });
      const blockPills = blocked.map((b) => {
        const tName = indexTrackName(b.code, b.track_name, b.code);
        const pctStr = b.intraday_pct != null ? fmtPct(b.intraday_pct, 2) : ">+2%";
        return `<span class="risk-item is-block">🛡️ <strong>${esc(tName)}</strong> 盘中 ${esc(pctStr)}，已自动拦截防追高</span>`;
      });
      itemsHtml = [...alertPills, ...blockPills].join("");
    } else {
      itemsHtml = `<span class="risk-item is-ok">✅ 14:15 风控体检通过：今日无单日估值异常跳变，无盘中急拉拦截</span>`;
    }

    strip.hidden = false;
    strip.innerHTML = `
      <div class="risk-strip-inner ${hasWarn ? "has-warn" : "is-clean"}">
        <div class="risk-strip-left">
          <span class="risk-badge ${hasWarn ? "is-warn" : "is-ok"}">${hasWarn ? "14:15 风控预警" : "14:15 风控正常"}</span>
          <div class="risk-items">${itemsHtml}</div>
        </div>
        <div class="risk-freshness num">
          <span class="fresh-dot"></span>
          <span>估值基准 ${esc(evalDate)} · 刷新 ${esc(genTime || "--")}</span>
        </div>
      </div>
    `;
  }

  function renderDailyPoster(data) {
    const box = document.getElementById("dailyPosterContent");
    const dec = data.latest_decision;
    const k = data.kpis || {};
    const pulse = data.market_pulse || {};
    const boardMap = buildBoardMap(data);
    const isLive = data.mode === "live" || Number(k.live_days || 0) > 0;
    const liveDays = Number(k.live_days || 0);

    if (!dec) {
      box.innerHTML = `
        <div class="poster-masthead">
          <div class="poster-col-tag"><span class="poster-dot"></span>每日操作</div>
          <div class="poster-date">--</div>
        </div>
        <h1 class="poster-headline">等待今日 14:15 发车信号</h1>
        <div class="card-watermark">
          <span class="wm-brand">两点半不看盘</span>
          <span>个人小额实盘记录 · 不构成投资建议</span>
        </div>
      `;
      return;
    }

    const totalAmt = Number(dec.total_buy_amount || 0);
    const buyCount = Number(dec.daily_buy_count || 0);
    const sells = dec.sells || [];
    const blocked = dec.intraday_blocked || [];
    const items = [...(dec.buys || []), ...(dec.rebalance_buys || []), ...sells];

    const onlyPiggy = (dec.buys || []).length === 1 && Boolean(dec.buys[0].is_piggybank) && sells.length === 0;
    let headlineHtml = "";
    if (totalAmt <= 0 && sells.length === 0) {
      headlineHtml = `今日 <span class="hl-red">0 元</span> · 管住手观望`;
    } else if (onlyPiggy) {
      headlineHtml = `今日存 <span class="hl-red">${totalAmt.toFixed(0)} 元</span> · 超短债存钱罐`;
    } else if (sells.length > 0 && buyCount > 0) {
      headlineHtml = `今日买 <span class="hl-red">${buyCount} 只</span>共 ${totalAmt.toFixed(0)} 元 · 含调仓`;
    } else {
      headlineHtml = `今日买 <span class="hl-red">${buyCount} 只</span> · 共 <span class="hl-red">${totalAmt.toFixed(0)} 元</span>`;
    }

    const statusPill = isLive ? `实盘第 ${Math.max(1, liveDays)} 天` : "演练预览";

    let listHtml = "";
    if (items.length === 0) {
      listHtml = `
        <div class="poster-skip-box">
          今日全池不在便宜区，0 元观望，留住子弹。
        </div>
      `;
    } else {
      listHtml = items
        .map((it) => {
          const isSell = Boolean(it.sell_amount);
          const bInfo = boardMap[it.code] || {};
          const basketLegs = Array.isArray(it.basket_legs) ? it.basket_legs : [];
          const basketSummary = String(it.basket_summary || "").trim();
          const baseName = indexTrackName(it.code, bInfo.track_name || it.track_name, shortName(it.code, it.name, it.short_name));
          const sName = (!isSell && basketLegs.length > 1) ? `${baseName}（拼盘）` : baseName;
          const tag = posterPlainTag(it, bInfo);
          const amtNum = Number(isSell ? it.sell_amount : it.amount || 100);
          const isReload = isSell && (it.sell_kind === "piggybank_reload" || it.asset_class === "short_bond");
          const amtTxt = isSell
            ? `${isReload ? "抽" : "卖"} ${amtNum.toFixed(0)} 元`
            : `+${amtNum.toFixed(0)} 元`;
          let metricSub = "";
          if (bInfo.asset_class === "short_bond" || it.asset_class === "short_bond") {
            metricSub = "满 7 天 0 赎回费 · 弹药存钱罐";
          } else if (bInfo.asset_class === "equity" && bInfo.pe5y !== null && bInfo.pe5y !== undefined) {
            metricSub = `近 5 年 PE 分位 ${Number(bInfo.pe5y).toFixed(1)}%`;
          } else if (bInfo.bias60_pct !== null && bInfo.bias60_pct !== undefined) {
            const bVal = Number(bInfo.bias60_pct);
            metricSub = `60 日均线偏离 ${bVal >= 0 ? "+" : ""}${bVal.toFixed(1)}%`;
          }
          let basketDetailHtml = "";
          if (!isSell && (basketSummary || basketLegs.length > 0)) {
            const detailTxt =
              basketSummary ||
              basketLegs.map((lg) => `${lg.short_name || shortName(lg.code, lg.name)} ${Number(lg.amount || 0).toFixed(0)}元`).join(" + ");
            basketDetailHtml = `
              <div class="poster-basket-detail">
                <span class="basket-detail-label">明细</span>
                <span class="basket-detail-text">${esc(detailTxt)}</span>
              </div>
            `;
          }
          return `
            <div class="poster-row-wrap">
              <div class="poster-row ${isSell ? "is-sell" : ""}">
                <div class="poster-row-left">
                  <div class="poster-row-main">
                    <span class="poster-row-name">${esc(sName)}</span>
                    <span class="poster-plain-tag ${tag.cls}">${esc(tag.text)}</span>
                  </div>
                  ${metricSub ? `<div class="poster-row-metric num">${esc(metricSub)}</div>` : ""}
                </div>
                <span class="poster-amt num ${isSell ? "is-sell" : ""}">${amtTxt}</span>
              </div>
              ${basketDetailHtml}
            </div>
          `;
        })
        .join("");
    }

    let blockedNoteHtml = "";
    if (blocked.length > 0) {
      const names = blocked.map((b) => indexTrackName(b.code, b.track_name, "")).filter(Boolean).join("、");
      blockedNoteHtml = `
        <div class="poster-blocked-note">
          <span>另有 ${blocked.length} 只（${esc(names || "低估宽基")}）盘中急拉 &gt;2% 已跳过</span>
          <span class="poster-blocked-tag">防追高</span>
        </div>
      `;
    }

    const totalInvested = Number(k.total_invested || 0);
    const confirmedInv = Number(k.confirmed_invested || 0);
    const profit = Number(k.total_profit || 0);
    const retPct = Number(k.total_return_pct || 0);

    // Align with latest style rule: when |profit| < 10 RMB, highlight return % (or T+1 pending) instead of tiny RMB amount
    let thirdLabel = "累计收益率";
    let thirdVal = "待 T+1 确认";
    let thirdCls = "muted";
    if (Math.abs(profit) >= 10) {
      thirdLabel = "累计收益";
      thirdVal = fmtSignedMoney(profit);
      thirdCls = profit > 0 ? "up" : "down";
    } else if (confirmedInv > 0 || profit !== 0 || retPct !== 0) {
      thirdLabel = "累计收益率";
      thirdVal = fmtPct(retPct);
      thirdCls = retPct > 0 ? "up" : retPct < 0 ? "down" : "";
    }

    const dayStr = `${dec.trade_date || "--"} ${pulse.weekday_cn || ""}`.trim();

    box.innerHTML = `
      <div class="poster-masthead">
        <div class="poster-col-tag"><span class="poster-dot"></span>每日操作</div>
        <div style="display:flex;align-items:center;gap:8px;">
          <span class="poster-date num">${esc(dayStr)}</span>
          <span class="pill ${isLive ? "is-live" : "is-warn"}">${statusPill}</span>
        </div>
      </div>

      <h1 class="poster-headline">${headlineHtml}</h1>

      <div class="poster-list">${listHtml}</div>
      ${blockedNoteHtml}

      <div class="poster-ledger-strip">
        <div>
          <div class="strip-cell-label">总资产</div>
          <div class="strip-cell-val num">${fmtMoney(k.total_assets || 0)}</div>
        </div>
        <div>
          <div class="strip-cell-label">累计投入</div>
          <div class="strip-cell-val num">${fmtMoney(totalInvested)}</div>
        </div>
        <div>
          <div class="strip-cell-label">${thirdLabel}</div>
          <div class="strip-cell-val num ${thirdCls}">${thirdVal}</div>
        </div>
      </div>

      <div class="card-watermark">
        <span class="wm-brand">两点半不看盘</span>
        <span>个人实盘记录 · 非投资建议</span>
      </div>
    `;
  }

  function renderDisciplineCard(data) {
    const box = document.getElementById("disciplineContent");
    if (!box) return;
    const k = data.kpis || {};
    const alloc = data.allocation || {};
    const disc = data.discipline || {};
    const liveDays = Number(disc.live_trading_days !== undefined ? disc.live_trading_days : k.live_days || 0);
    const isLive = data.mode === "live" || liveDays > 0;
    const buyDays = Number(disc.buy_days_count !== undefined ? disc.buy_days_count : Math.max(0, liveDays - Number(k.skip_days_count || 0)));
    const skipDays = Number(disc.skip_days_count !== undefined ? disc.skip_days_count : k.skip_days_count || 0);
    const blockedCnt = Number(disc.intraday_blocked_count || 0);
    const rebCnt = Number(disc.rebalance_count || 0);

    const hasAlloc = Number(alloc.equity_amount || 0) + Number(alloc.defensive_amount || 0) > 0;
    const targetDef = Number(alloc.defensive_target_pct || 30);
    const eqPct = hasAlloc ? Number(alloc.equity_pct || 0) : 70;
    const shortBondPct = hasAlloc ? Number(alloc.short_bond_pct || 0) : 0;
    const goldBondPct = hasAlloc
      ? Number(alloc.gold_bond_pct !== undefined ? alloc.gold_bond_pct : Math.max(0, Number(alloc.defensive_pct || 0) - shortBondPct))
      : targetDef;
    const defPct = hasAlloc ? Number(alloc.defensive_pct || 0) : targetDef;
    const defOk = !hasAlloc || defPct >= targetDef - 0.5;

    const topTrack = disc.max_single_track || null;
    const topPct = topTrack ? Number(topTrack.pct || 0) : 0;
    const topWarn = topTrack && topPct >= 40;

    const concHtml = topTrack
      ? `
        <div class="conc-box">
          <div class="conc-head">
            <span>单赛道集中度检查</span>
            <span class="num ${topWarn ? "up" : "down"}" style="font-weight:700;">${topWarn ? "偏集中 ≥ 40%" : "安全 < 40%"}</span>
          </div>
          <div class="conc-sub num">
            <span>最高单赛道：<strong>${esc(topTrack.track_name)}</strong></span>
            <strong>${topPct.toFixed(1)}%</strong>
          </div>
          <div class="conc-bar">
            <div class="conc-fill ${topWarn ? "is-warn" : ""}" style="width:${Math.min(100, topPct).toFixed(1)}%"></div>
            <div class="conc-limit" style="left:40%" title="40% 集中度提醒线"></div>
          </div>
        </div>
      `
      : `
        <div class="conc-box">
          <div class="conc-head">
            <span>单赛道集中度检查</span>
            <span class="muted num">警戒线 40%</span>
          </div>
          <div class="conc-sub muted">首笔建仓确认后自动监测单赛道占比</div>
        </div>
      `;

    box.innerHTML = `
      <div class="card-header">
        <div class="card-title-wrap">
          <div class="card-kicker">攻防配比与规则执行</div>
          <h2 class="card-title">攻防仓位 &amp; 策略纪律</h2>
        </div>
        <span class="pill ${isLive ? "is-live" : "is-warn"} num">${isLive ? `已运行 ${liveDays} 交易日` : "待开启实盘"}</span>
      </div>

      <div class="alloc-box" style="margin-top:0;">
        <div class="alloc-head">
          <span>${hasAlloc ? "当前攻防配比（含今日在途）" : "预设攻防目标配比"}</span>
          <span class="num ${defOk ? "down" : "up"}" style="font-weight:700;">防守底线 ≥ ${targetDef.toFixed(0)}%</span>
        </div>
        <div class="alloc-bar">
          <div class="alloc-seg-eq" style="width:${eqPct}%"></div>
          <div class="alloc-seg-def" style="width:${goldBondPct}%"></div>
          ${shortBondPct > 0 ? `<div class="alloc-seg-piggy" style="width:${shortBondPct}%"></div>` : ""}
          <div class="alloc-target-line" style="left:${100 - targetDef}%" title="防守底仓 30% 目标线"></div>
        </div>
        <div class="alloc-legend num">
          <span><i class="legend-dot" style="background:var(--navy)"></i>宽基进攻 ${eqPct.toFixed(1)}%</span>
          <span><i class="legend-dot" style="background:#D97706"></i>黄金+国债 ${goldBondPct.toFixed(1)}%</span>
          ${shortBondPct > 0 ? `<span><i class="legend-dot" style="background:#0F766E"></i>超短债罐 ${shortBondPct.toFixed(1)}%</span>` : ""}
        </div>
      </div>

      ${concHtml}

      <div class="discipline-kpis">
        <div class="disc-kpi is-primary">
          <div class="disc-kpi-label">累计实盘交易日</div>
          <div class="disc-kpi-val num">${liveDays} <span>天</span></div>
        </div>
        <div class="disc-kpi">
          <div class="disc-kpi-label">累计发车</div>
          <div class="disc-kpi-val num">${buyDays} <span>天</span></div>
        </div>
        <div class="disc-kpi">
          <div class="disc-kpi-label">管住手观望</div>
          <div class="disc-kpi-val num">${skipDays} <span>天</span></div>
        </div>
        <div class="disc-kpi ${blockedCnt > 0 ? "is-amber" : ""}">
          <div class="disc-kpi-label">防追高拦截 / 止盈</div>
          <div class="disc-kpi-val num">${blockedCnt} <span>次 · 止盈 ${rebCnt}</span></div>
        </div>
      </div>

      <div class="card-watermark" style="margin-top:auto;">
        <span class="wm-brand">两点半不看盘</span>
        <span>纪律执行统计 · T+1 对账同步</span>
      </div>
    `;
  }

  function renderRadarRow(row, isDefensive) {
    const action = String(row.today_action || "观望");
    const isShortBond = row.asset_class === "short_bond";
    const isPiggySave = action.includes("存入");
    const isReload = action.includes("抽弹药");
    const isBuy = action.includes("买入") || isPiggySave;
    const isSell = action.includes("减仓") || isReload;
    const isBlocked = Boolean(row.intraday_blocked) || action.includes("急拉");

    const bias = Number(row.bias60_pct || 0);
    let dotPct = 50;
    let ticksHtml = "";
    let trackCls = isDefensive ? "is-defensive" : "";

    if (isShortBond) {
      dotPct = 50;
      trackCls = "is-piggy";
      ticksHtml = `<span class="thermo-tick" style="left:50%" title="稳健存钱罐 · 全贵存100 / 深跌抽25%弹药"></span>`;
    } else if (!isDefensive && row.pe5y !== null && row.pe5y !== undefined) {
      const pe = Number(row.pe5y);
      dotPct = Math.max(3, Math.min(97, pe));
      ticksHtml = `
        <span class="thermo-tick" style="left:20%" title="20% 深度低估 (2x)"></span>
        <span class="thermo-tick" style="left:35%" title="35% 中度低估 (1.5x)"></span>
        <span class="thermo-tick" style="left:50%" title="50% 低估起买线 (1x)"></span>
        <span class="thermo-tick" style="left:75%" title="75% 偏贵止盈线"></span>
      `;
    } else if (!isDefensive && (row.track_id === "sp500" || row.track_name === "美股宽基" || row.track_name === "标普500")) {
      // Scale [-10%, +10%]: -4% -> 30%, 0% -> 50%, +8% -> 90%
      dotPct = Math.max(4, Math.min(96, ((bias + 10) / 20) * 100));
      ticksHtml = `
        <span class="thermo-tick" style="left:30%" title="-4% 美股深度低估 (1.5x)"></span>
        <span class="thermo-tick" style="left:50%" title="0% 标普60日均线低估起买"></span>
        <span class="thermo-tick" style="left:90%" title="+8% 美股偏贵止盈线"></span>
      `;
    } else if (!isDefensive) {
      // STAR 50 / MA60 equity scale [-12%, +12%]: -10% -> 8.3%, -6% -> 25%, -3% -> 37.5%, +10% -> 91.7%
      dotPct = Math.max(4, Math.min(96, ((bias + 12) / 24) * 100));
      ticksHtml = `
        <span class="thermo-tick" style="left:25%" title="-6% 深度低估 (1.5x)"></span>
        <span class="thermo-tick" style="left:37.5%" title="-3% 低估起买线"></span>
        <span class="thermo-tick" style="left:50%" title="0% 60日均线"></span>
        <span class="thermo-tick" style="left:91.7%" title="+10% 偏贵止盈线"></span>
      `;
    } else if (row.asset_class === "gold") {
      // Gold scale [-8%, +12%]: 0% -> 40%, +8% -> 80%
      dotPct = Math.max(4, Math.min(96, ((bias + 8) / 20) * 100));
      ticksHtml = `
        <span class="thermo-tick" style="left:40%" title="0% 60日均线"></span>
        <span class="thermo-tick" style="left:80%" title="+8% 黄金超涨止盈线"></span>
      `;
    } else {
      // Policy bond scale [-4%, +4%]: 0% -> 50%
      dotPct = Math.max(4, Math.min(96, ((bias + 4) / 8) * 100));
      ticksHtml = `<span class="thermo-tick" style="left:50%" title="0% 60日均线 · 防守底仓"></span>`;
    }

    const st = radarShortStatus(row.status_label);
    const pillCls = isPiggySave
      ? "action-pill is-piggy"
      : isBuy
      ? "action-pill is-buy"
      : isSell
      ? "action-pill is-sell"
      : isBlocked
      ? "action-pill is-blocked"
      : "action-pill";
    const buyAmt = Number(row.buy_amount || 100);
    const mult = Number(row.multiplier || 1);
    const legCnt = Number(row.basket_leg_count || 0);
    let pillTxt = "观望";
    if (isPiggySave) {
      pillTxt = `存${buyAmt.toFixed(0)}元`;
    } else if (isBuy) {
      if (legCnt > 1) {
        pillTxt = `+${buyAmt.toFixed(0)}元·拼盘${legCnt}只`;
      } else {
        pillTxt = mult > 1 ? `+${buyAmt.toFixed(0)}元(${mult}x)` : `+${buyAmt.toFixed(0)}元`;
      }
    } else if (isReload) {
      pillTxt = action.replace(" ", "");
    } else if (isSell) {
      pillTxt = "减2成";
    } else if (isBlocked) {
      pillTxt = "急拉跳过";
    }
    const rowCls = isPiggySave ? "is-piggy" : isBuy ? "is-buy" : isSell ? "is-sell" : isBlocked ? "is-blocked" : "";
    let metricTxt = "";
    if (isShortBond) {
      metricTxt = `全贵存100 · 深跌抽25%`;
    } else if (!isDefensive && row.pe5y !== null && row.pe5y !== undefined) {
      metricTxt = `PE分位 ${Number(row.pe5y).toFixed(1)}% · <50%低估`;
    } else if (!isDefensive && (row.track_id === "sp500" || row.track_name === "美股宽基" || row.track_name === "标普500")) {
      metricTxt = `60日偏离 ${bias >= 0 ? "+" : ""}${bias.toFixed(1)}% · ≤0%低估`;
    } else if (!isDefensive) {
      metricTxt = `60日偏离 ${bias >= 0 ? "+" : ""}${bias.toFixed(1)}% · ≤-3%低估`;
    } else if (row.asset_class === "gold") {
      metricTxt = `60日偏离 ${bias >= 0 ? "+" : ""}${bias.toFixed(1)}% · ≥+8%止盈`;
    } else {
      metricTxt = `60日偏离 ${bias >= 0 ? "+" : ""}${bias.toFixed(1)}% · 防守底仓`;
    }
    const jumpHtml = row.pe5y_jump_alert
      ? `<span class="jump-badge workbench-only" title="近5年PE分位单日大幅跳变，发文前请核查口径">跳变核查</span>`
      : "";

    return `
      <div class="radar-row ${rowCls}">
        <div class="radar-left">
          <div class="radar-left-top">
            <span class="radar-name">${esc(row.track_name)}</span>
            <span class="radar-tag ${st.cls}">${esc(st.text)}</span>
            ${jumpHtml}
          </div>
          <div class="radar-metric num">${esc(metricTxt)}</div>
        </div>

        <div class="radar-bar">
          <div class="thermo-track ${trackCls}">
            ${ticksHtml}
            <div class="thermo-dot" style="left:${dotPct.toFixed(1)}%"></div>
          </div>
        </div>

        <div class="radar-act">
          <span class="${pillCls} num">${pillTxt}</span>
        </div>
      </div>
    `;
  }

  function renderRadar(data) {
    const box = document.getElementById("radarContent");
    const dec = data.latest_decision || {};
    const pulse = data.market_pulse || {};
    const board = dec.board || [];
    const totalCnt = board.length || Number(data.pool_count || 9);

    const equities = board.filter((r) => r.asset_class === "equity");
    const defensives = board.filter((r) => r.asset_class !== "equity");
    const avgTemp =
      pulse.equity_avg_pe5y !== null && pulse.equity_avg_pe5y !== undefined
        ? Number(pulse.equity_avg_pe5y)
        : null;

    const qm = data.us_quota_monitor || dec.us_quota_monitor || null;
    let quotaStripHtml = "";
    if (qm && qm.summary_line) {
      const isCapped = qm.mode === "capped_100" || Number(qm.core_avail || 0) < 100;
      const canExpand = !state.shotMode && Array.isArray(qm.funds) && qm.funds.length > 0;
      const expanded = canExpand && Boolean(state.usQuotaExpanded);
      const drawerRows = expanded
        ? qm.funds
            .map((f) => {
              const limTxt = f.open_for_buy
                ? f.unlimited || Number(f.daily_limit || 0) >= 99999
                  ? "不限额"
                  : `${Number(f.daily_limit || 0).toFixed(0)}元/日`
                : "暂停";
              const stCls = f.open_for_buy ? "is-open" : "is-closed";
              return `
                <div class="us-quota-fund-row">
                  <span class="uq-tier">T${esc(f.tier)}</span>
                  <span class="uq-name">${esc(f.short_name || f.name)} <small class="muted num">${esc(f.code)}</small></span>
                  <span class="uq-status ${stCls}">${esc(f.purchase_status || "--")}</span>
                  <span class="uq-limit num ${stCls}">${esc(limTxt)}</span>
                </div>
              `;
            })
            .join("")
        : "";
      quotaStripHtml = `
        <div class="us-quota-wrap">
          <div class="us-quota-strip ${isCapped ? "is-capped" : "is-open"} ${canExpand ? "is-clickable" : ""}" id="usQuotaToggle" ${canExpand ? 'role="button" tabindex="0"' : ""}>
            <span class="us-quota-badge">${esc(qm.status_badge || (isCapped ? "限额紧张 · 封顶100" : "额度充裕 · 买满即止"))}</span>
            <span class="us-quota-text num">${esc(qm.summary_line)}</span>
            ${canExpand ? `<span class="us-quota-chevron">${expanded ? "收起 ▴" : "全池 ▾"}</span>` : ""}
          </div>
          ${expanded ? `<div class="us-quota-drawer">${drawerRows}</div>` : ""}
        </div>
      `;
    }

    box.innerHTML = `
      <div class="radar-head">
        <div class="radar-head-top">
          <h2 class="card-title">${totalCnt} 大资产估值水位</h2>
          <span class="radar-date num">${esc(dec.trade_date || "--")}</span>
        </div>
        <div class="radar-head-sub">
          <div class="card-sub">A股宽基看近 5 年 PE 分位 · 科创50/美股宽基/金债看 60 日均线 · 单日封顶 ${Number(data.max_daily_budget || 300).toFixed(0)} 元</div>
          ${avgTemp !== null ? `<span class="radar-temp-pill num">宽基均温 <strong>${avgTemp.toFixed(1)}°</strong></span>` : ""}
        </div>
      </div>

      <div class="radar-group">
        <div class="radar-group-head">
          <span>权益进攻（${equities.length} 只 · 越跌买越重 1x/1.5x/2x）</span>
          <span class="radar-scale-hint">便宜 ← 水位 → 偏贵</span>
        </div>
        <div class="radar-table">
          ${equities.map((r) => renderRadarRow(r, false)).join("")}
        </div>
      </div>

      <div class="radar-group">
        <div class="radar-group-head">
          <span>防守底仓 &amp; 超短债存钱罐（${defensives.length} 只）</span>
        </div>
        <div class="radar-table">
          ${defensives.map((r) => renderRadarRow(r, true)).join("")}
        </div>
      </div>

      ${quotaStripHtml}

      <div class="card-watermark">
        <span class="wm-brand">两点半不看盘</span>
        <span>个人实盘记录 · 非投资建议</span>
      </div>
    `;

    const toggleEl = document.getElementById("usQuotaToggle");
    if (toggleEl && !state.shotMode) {
      const onToggle = () => {
        state.usQuotaExpanded = !state.usQuotaExpanded;
        renderRadar(data);
      };
      toggleEl.addEventListener("click", onToggle);
      toggleEl.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onToggle();
        }
      });
    }
  }

  function buildMonthWeekdayCells(monthKey, dayMap) {
    const parts = monthKey.split("-").map(Number);
    const year = parts[0];
    const month = parts[1]; // 1..12
    const daysInMonth = new Date(year, month, 0).getDate();
    const cells = [];

    let firstWeekdayCol = null;
    for (let d = 1; d <= daysInMonth; d++) {
      const wd = new Date(year, month - 1, d).getDay(); // 0=Sun, 1=Mon..5=Fri, 6=Sat
      if (wd === 0 || wd === 6) continue;
      if (firstWeekdayCol === null) {
        firstWeekdayCol = wd - 1; // 0..4
        for (let pad = 0; pad < firstWeekdayCol; pad++) {
          cells.push({ empty: true });
        }
      }
      const dateStr = `${year}-${String(month).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
      cells.push({ empty: false, day: d, date: dateStr, rec: dayMap[dateStr] || null });
    }
    return cells;
  }

  function renderCalendar(data) {
    const box = document.getElementById("calendarContent");
    if (!box) return;
    const rs = data.returns_summary || {};
    const calDays = rs.calendar_days || [];
    const fallbackDate = (data.latest_decision || {}).trade_date || rs.latest_date || new Date().toISOString().slice(0, 10);
    const monthsSet = new Set(calDays.map((x) => String(x.date || "").slice(0, 7)).filter((m) => m.length === 7));
    if (monthsSet.size === 0) monthsSet.add(String(fallbackDate).slice(0, 7));
    const months = Array.from(monthsSet).sort();

    if (!state.calMonth || !months.includes(state.calMonth)) {
      state.calMonth = months[months.length - 1];
    }
    const monthIdx = months.indexOf(state.calMonth);
    const monthDays = calDays.filter((x) => String(x.date || "").startsWith(state.calMonth));
    const dayMap = {};
    for (const d of monthDays) dayMap[d.date] = d;

    if (!state.calSelectedDate || !dayMap[state.calSelectedDate]) {
      state.calSelectedDate = monthDays.length > 0 ? monthDays[monthDays.length - 1].date : null;
    }

    const cells = buildMonthWeekdayCells(state.calMonth, dayMap);
    const [yStr, mStr] = state.calMonth.split("-");
    const monthLabel = `${yStr}年${Number(mStr)}月`;

    let monthProfit = 0;
    let monthRetDelta = 0;
    let winDays = 0;
    let lossDays = 0;
    let buyDays = 0;
    let skipDays = 0;
    let pnlCount = 0;

    for (const d of monthDays) {
      if (d.has_pnl) {
        pnlCount++;
        const dp = Number(d.daily_profit || 0);
        const dr = Number(d.daily_return_delta || 0);
        monthProfit += dp;
        monthRetDelta += dr;
        if (dp > 0) winDays++;
        else if (dp < 0) lossDays++;
      }
      if (Number(d.buy_count || 0) > 0) buyDays++;
      else if (d.action_badge === "观望") skipDays++;
    }

    const gridHtml = cells
      .map((c) => {
        if (c.empty) return `<div class="cal-day-cell is-pad"></div>`;
        const rec = c.rec;
        if (!rec) {
          return `
            <div class="cal-day-cell is-idle">
              <div class="cal-day-top"><span class="cal-day-num num">${c.day}</span></div>
              <div class="cal-day-val num muted">--</div>
            </div>
          `;
        }
        const isSel = state.calSelectedDate === c.date;
        let toneCls = "is-pending";
        let valTxt = "没收益";
        if (rec.has_pnl) {
          const v = state.calMetric === "pct" ? Number(rec.daily_return_delta || 0) : Number(rec.daily_profit || 0);
          toneCls = v > 0 ? "is-win" : v < 0 ? "is-loss" : "is-flat";
          if (state.calMetric === "pct") {
            valTxt = v === 0 ? "0.00%" : fmtPct(v, 2);
          } else {
            valTxt = v === 0 ? "0.0" : (v > 0 ? "+" : "") + v.toFixed(1);
          }
        }
        const badge = rec.action_badge || "--";
        const badgeCls =
          badge === "拦截"
            ? "is-block"
            : badge === "止盈"
            ? "is-sell"
            : badge.startsWith("买")
            ? "is-buy"
            : "is-skip";

        return `
          <button type="button" class="cal-day-cell ${toneCls} ${isSel ? "is-selected" : ""}" data-cal-date="${esc(c.date)}">
            <div class="cal-day-top">
              <span class="cal-day-num num">${c.day}</span>
              ${badge !== "--" ? `<span class="cal-act-badge ${badgeCls}">${esc(badge)}</span>` : ""}
            </div>
            <div class="cal-day-val num">${esc(valTxt)}</div>
          </button>
        `;
      })
      .join("");

    const selRec = state.calSelectedDate ? dayMap[state.calSelectedDate] : null;
    let detailHtml = "";
    if (selRec) {
      const pnlPart = selRec.has_pnl
        ? `日收益 <strong class="${Number(selRec.daily_profit || 0) >= 0 ? "up" : "down"}">${fmtPct(selRec.daily_return_delta, 2)} (${fmtSignedMoney(selRec.daily_profit)})</strong>`
        : `<span class="muted">当日暂无已结算收益</span>`;
      const alphaPart =
        selRec.has_pnl && selRec.alpha_delta != null
          ? ` · 相对沪深300 <strong class="${Number(selRec.alpha_delta) >= 0 ? "up" : "down"}">${fmtPct(selRec.alpha_delta, 2)}</strong>`
          : "";
      const basketPart = selRec.basket_detail
        ? `<div class="cal-detail-basket">美股拼盘：${esc(selRec.basket_detail)}</div>`
        : "";
      detailHtml = `
        <div class="cal-detail-strip">
          <div class="cal-detail-top num">
            <strong>${esc(selRec.date.slice(5))} 交易日明细</strong>
            <span>${pnlPart}${alphaPart}</span>
          </div>
          <div class="cal-detail-desc">${esc(selRec.action_detail || "")}</div>
          ${basketPart}
        </div>
      `;
    } else {
      detailHtml = `
        <div class="cal-detail-strip">
          <div class="cal-detail-desc muted">开启实盘后，每日 14:15 发车记录与次日 09:00 结算盈亏将自动点亮对应交易日。</div>
        </div>
      `;
    }

    const activePnlDays = winDays + lossDays;
    const winRateTxt = activePnlDays > 0 ? `${((winDays / activePnlDays) * 100).toFixed(1)}%` : "--";
    const monthValTxt =
      pnlCount === 0
        ? "没收益"
        : state.calMetric === "pct"
        ? fmtPct(monthRetDelta, 2)
        : fmtSignedMoney(monthProfit);
    const monthValCls = pnlCount === 0 ? "muted" : (state.calMetric === "pct" ? monthRetDelta : monthProfit) >= 0 ? "up" : "down";

    box.innerHTML = `
      <div class="cal-header">
        <div class="card-title-wrap">
          <div class="card-kicker">周一至周五交易日历 · 盈亏与操作双叠加</div>
          <h2 class="card-title">实盘盈亏与发车日历</h2>
        </div>
        <div class="cal-controls">
          <div class="cal-month-nav">
            <button type="button" class="cal-nav-btn" id="calPrevBtn" ${monthIdx <= 0 ? "disabled" : ""} aria-label="上个月">◀</button>
            <span class="cal-month-label num">${esc(monthLabel)}</span>
            <button type="button" class="cal-nav-btn" id="calNextBtn" ${monthIdx >= months.length - 1 ? "disabled" : ""} aria-label="下个月">▶</button>
          </div>
          <div class="cal-metric-toggle" role="group" aria-label="盈亏指标切换">
            <button type="button" class="cal-metric-btn ${state.calMetric === "pct" ? "is-active" : ""}" data-cal-metric="pct">收益率%</button>
            <button type="button" class="cal-metric-btn ${state.calMetric === "amt" ? "is-active" : ""}" data-cal-metric="amt">盈亏额</button>
          </div>
        </div>
      </div>

      <div class="cal-weekdays">
        <span>周一</span><span>周二</span><span>周三</span><span>周四</span><span>周五</span>
      </div>
      <div class="cal-month-grid">${gridHtml}</div>

      ${detailHtml}

      <div class="cal-summary-strip num">
        <span>本月 <strong class="${monthValCls}">${monthValTxt}</strong></span>
        <span>胜率 <strong>${winRateTxt}</strong>（${winDays}红/${lossDays}绿）</span>
        <span>发车 <strong>${buyDays}</strong>天 · 观望 <strong>${skipDays}</strong>天</span>
      </div>

      <div class="card-watermark">
        <span class="wm-brand">两点半不看盘 · 盈亏发车日历</span>
        <span>${state.calMetric === "pct" ? "日收益率% 口径" : "日盈亏额(元) 口径"} · 仅指数口径</span>
      </div>
    `;

    const prevBtn = document.getElementById("calPrevBtn");
    const nextBtn = document.getElementById("calNextBtn");
    if (prevBtn) {
      prevBtn.addEventListener("click", () => {
        if (monthIdx > 0) {
          state.calMonth = months[monthIdx - 1];
          state.calSelectedDate = null;
          renderCalendar(state.data);
        }
      });
    }
    if (nextBtn) {
      nextBtn.addEventListener("click", () => {
        if (monthIdx < months.length - 1) {
          state.calMonth = months[monthIdx + 1];
          state.calSelectedDate = null;
          renderCalendar(state.data);
        }
      });
    }
    box.querySelectorAll(".cal-metric-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.calMetric = btn.dataset.calMetric;
        renderCalendar(state.data);
      });
    });
    box.querySelectorAll(".cal-day-cell[data-cal-date]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.calSelectedDate = btn.dataset.calDate;
        renderCalendar(state.data);
      });
    });
  }

  function layoutEndLabels(items, minY, maxY, minGap) {
    const sorted = items.map((it) => ({ ...it })).sort((a, b) => a.y - b.y);
    for (let i = 0; i < sorted.length; i++) {
      sorted[i].adjY = Math.max(minY, Math.min(maxY, sorted[i].y));
    }
    for (let i = 1; i < sorted.length; i++) {
      if (sorted[i].adjY - sorted[i - 1].adjY < minGap) {
        sorted[i].adjY = sorted[i - 1].adjY + minGap;
      }
    }
    if (sorted.length > 0 && sorted[sorted.length - 1].adjY > maxY) {
      sorted[sorted.length - 1].adjY = maxY;
      for (let i = sorted.length - 2; i >= 0; i--) {
        if (sorted[i + 1].adjY - sorted[i].adjY < minGap) {
          sorted[i].adjY = sorted[i + 1].adjY - minGap;
        }
      }
    }
    const result = {};
    for (const item of sorted) result[item.key] = item.adjY;
    return result;
  }

  function renderReturns(data) {
    const box = document.getElementById("returnsContent");
    const rs = data.returns_summary || {};
    const liveCurve = data.live_curve || [];
    const k = data.kpis || {};
    const hasData = Boolean(rs.has_data || liveCurve.length > 0);
    const liveDays = Number(rs.live_days || liveCurve.length || k.live_days || 0);
    const isLiveMode = data.mode === "live" || liveDays > 0;

    const totalProfit = Number(rs.total_profit !== undefined ? rs.total_profit : k.total_profit || 0);
    const totalRet = Number(rs.total_return_pct !== undefined ? rs.total_return_pct : k.total_return_pct || 0);
    const hasProfit = hasData || Number(k.confirmed_invested || 0) > 0;
    const profitCls = !hasProfit ? "muted" : totalProfit > 0 ? "up" : totalProfit < 0 ? "down" : "";
    const profitTxt = !hasProfit ? "--" : fmtSignedMoney(totalProfit);
    const retTxt = !hasProfit ? "--" : fmtPct(totalRet);

    const alphaHs = rs.alpha_vs_hs300_pct;
    const alphaCls = alphaHs == null ? "muted" : Number(alphaHs) >= 0 ? "up" : "down";
    const alphaTxt = alphaHs == null ? "--" : fmtPct(alphaHs);

    const periods = rs.periods || {};
    const periodCells = [
      { label: "近 5 日", val: periods.last_5d_pct },
      { label: "近 20 日", val: periods.last_20d_pct },
      { label: "成立以来", val: periods.since_inception_pct },
      { label: "最大回撤", val: hasData && liveCurve.length >= 2 ? rs.max_drawdown_pct : null, neutral: true },
      { label: "日胜率", val: rs.win_rate_pct, suffix: "%", unsigned: true },
    ];

    const contribs = rs.fund_contributions || [];
    let contribHtml = "";
    if (contribs.length > 0) {
      const maxAbs = Math.max(0.1, ...contribs.map((c) => Math.abs(Number(c.profit_pct || 0))));
      contribHtml = `
        <div class="contrib-list">
          ${contribs
            .map((c) => {
              const p = Number(c.profit || 0);
              const pct = Number(c.profit_pct || 0);
              const cls = pct > 0 ? "up" : pct < 0 ? "down" : "flat";
              const wPct = Math.max(6, Math.min(100, (Math.abs(pct) / maxAbs) * 100));
              const valDisplay = Math.abs(p) >= 10 ? `${fmtPct(pct)} (${fmtSignedMoney(p)})` : fmtPct(pct);
              return `
                <div class="contrib-row">
                  <div class="contrib-head">
                    <span class="contrib-name">${esc(indexTrackName(c.code, c.track_name, c.short_name))}</span>
                    <span class="${cls} num" style="font-weight:800;">${valDisplay}</span>
                  </div>
                  <div class="contrib-bar-track">
                    <div class="contrib-bar-fill ${cls}" style="width:${wPct.toFixed(1)}%"></div>
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>
      `;
    } else {
      contribHtml = `<div class="ret-sub-empty">T+1 确认持仓份额后显示各赛道收益率贡献</div>`;
    }

    const badgePill = hasData
      ? `<span class="pill is-live num">已结算 ${liveCurve.length} 天</span>`
      : isLiveMode
      ? `<span class="pill is-warn">待 T+1 确认出曲线</span>`
      : `<span class="pill">未开启实盘</span>`;

    box.innerHTML = `
      <div class="card-header">
        <div class="card-title-wrap">
          <div class="card-kicker">真实盈亏统计 · 与历史回测严格分离</div>
          <h2 class="card-title">实盘收益率对比 &amp; 赛道贡献</h2>
        </div>
        ${badgePill}
      </div>

      <div class="ret-kpis-compact">
        <div class="ret-kpi-box is-highlight">
          <div class="ret-kpi-label">累计收益率</div>
          <div class="ret-kpi-val num ${profitCls}">${retTxt}</div>
          <div class="ret-kpi-sub num">${Math.abs(totalProfit) >= 10 ? profitTxt : `已确认 ${fmtMoney(k.confirmed_invested || 0)}`}</div>
        </div>
        <div class="ret-kpi-box">
          <div class="ret-kpi-label">跑赢沪深 300</div>
          <div class="ret-kpi-val num ${alphaCls}">${alphaTxt}</div>
          <div class="ret-kpi-sub num">${rs.alpha_vs_eq_pct != null ? `相对${Number(data.pool_count || 9)}只等权 ${fmtPct(rs.alpha_vs_eq_pct)}` : "同日同额扣款对标"}</div>
        </div>
      </div>

      <div class="ret-panel" style="margin-top:12px;">
        <div class="ret-panel-head">
          <span class="ret-panel-title">实盘累计收益率走势</span>
          <div class="ret-panel-legend">
            <span><i class="line-swatch red"></i> 实盘</span>
            <span><i class="line-swatch navy"></i> ${Number(data.pool_count || 9)}只等权</span>
            <span><i class="line-swatch slate"></i> 沪深300</span>
          </div>
        </div>
        <div class="ret-chart-wrap">
          <svg id="liveCurveSvg" viewBox="0 0 560 185" preserveAspectRatio="xMidYMid meet"></svg>
        </div>
        <div class="period-strip period-strip-5">
          ${periodCells
            .map((cell) => {
              const hasV = cell.val !== null && cell.val !== undefined;
              let cls = "muted";
              let txt = "--";
              if (hasV) {
                const n = Number(cell.val);
                if (cell.unsigned) {
                  cls = "navy";
                  txt = n.toFixed(1) + (cell.suffix || "%");
                } else if (cell.neutral) {
                  cls = n < 0 ? "down" : "";
                  txt = n.toFixed(2) + "%";
                } else {
                  cls = n > 0 ? "up" : n < 0 ? "down" : "";
                  txt = fmtPct(n);
                }
              }
              return `
                <div class="period-cell">
                  <div class="period-cell-label">${esc(cell.label)}</div>
                  <div class="period-cell-val num ${cls}">${txt}</div>
                </div>
              `;
            })
            .join("")}
        </div>
      </div>

      <div class="ret-panel" style="margin-top:10px;flex:1;">
        <div class="ret-panel-head">
          <span class="ret-panel-title">赛道收益率贡献榜</span>
          <span class="muted num" style="font-size:11px;">${contribs.length > 0 ? `${contribs.length} 个持仓赛道` : "暂无持仓"}</span>
        </div>
        ${contribHtml}
      </div>

      <div class="card-watermark">
        <span class="wm-brand">两点半不看盘 · 实盘投资收益</span>
        <span>仅统计真实持仓与净值，严禁混入回测数据</span>
      </div>
    `;

    renderLiveCurveSvg(liveCurve);
  }

  function renderLiveCurveSvg(liveCurve) {
    const svg = document.getElementById("liveCurveSvg");
    if (!svg) return;
    const W = 560, H = 185, padL = 42, padR = 72, padT = 16, padB = 24;

    if (!liveCurve || liveCurve.length === 0) {
      const zeroY = padT + (H - padT - padB) / 2;
      svg.innerHTML = `
        <line x1="${padL}" y1="${padT}" x2="${W - padR}" y2="${padT}" stroke="#EFEDE8" stroke-width="1" />
        <line x1="${padL}" y1="${zeroY}" x2="${W - padR}" y2="${zeroY}" stroke="#CBD5E1" stroke-dasharray="4 3" />
        <line x1="${padL}" y1="${H - padB}" x2="${W - padR}" y2="${H - padB}" stroke="#EFEDE8" stroke-width="1" />
        <text x="${padL - 6}" y="${zeroY + 4}" text-anchor="end" font-size="11" fill="#7B8494">0%</text>
        <rect x="78" y="${zeroY - 18}" width="404" height="36" rx="18" fill="#FFFFFF" stroke="#E8E5DE" />
        <text x="280" y="${zeroY + 4}" text-anchor="middle" font-size="12" font-weight="600" fill="#475467">开启实盘并在 T+1 份额确认后，每日 09:00 自动绘制真实收益曲线</text>
      `;
      return;
    }

    if (liveCurve.length === 1) {
      const pt = liveCurve[0];
      const r = Number(pt.return_pct || 0);
      const zeroY = padT + (H - padT - padB) / 2;
      const midX = (padL + W - padR) / 2;
      svg.innerHTML = `
        <line x1="${padL}" y1="${zeroY}" x2="${W - padR}" y2="${zeroY}" stroke="#CBD5E1" stroke-dasharray="4 3" />
        <text x="${padL - 6}" y="${zeroY + 4}" text-anchor="end" font-size="11" fill="#7B8494">0%</text>
        <circle cx="${midX}" cy="${zeroY}" r="5" fill="#DB2142" />
        <text x="${midX}" y="${zeroY - 14}" text-anchor="middle" font-size="12" font-weight="700" fill="#1F3A5F">${esc(pt.trade_date)} 实盘第 1 天基准已记录 (${fmtPct(r)})，次日起自动连线</text>
      `;
      return;
    }

    const points = liveCurve.map((p) => ({
      date: p.trade_date,
      strat: Number(p.return_pct || 0),
      eq: Number(p.bench_eq_return_pct || 0),
      hs: Number(p.bench_hs300_return_pct || 0),
    }));
    const allVals = points.flatMap((p) => [p.strat, p.eq, p.hs]);
    let minV = Math.min(0, ...allVals);
    let maxV = Math.max(1, ...allVals);
    const span = Math.max(1, maxV - minV);
    minV -= span * 0.12;
    maxV += span * 0.12;

    const xOf = (i) => padL + (i / (points.length - 1)) * (W - padL - padR);
    const yOf = (v) => padT + (1 - (v - minV) / (maxV - minV)) * (H - padT - padB);
    const pathOf = (key) =>
      points.map((p, i) => `${i === 0 ? "M" : "L"}${xOf(i).toFixed(1)},${yOf(p[key]).toFixed(1)}`).join(" ");
    const areaPath = `${pathOf("strat")} L${xOf(points.length - 1).toFixed(1)},${yOf(minV).toFixed(1)} L${xOf(0).toFixed(1)},${yOf(minV).toFixed(1)} Z`;

    let grid = "";
    for (let i = 0; i <= 2; i++) {
      const val = minV + ((maxV - minV) * i) / 2;
      const y = yOf(val);
      grid += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="#EFEDE8" stroke-width="1" />`;
      grid += `<text x="${padL - 7}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="#7B8494">${val.toFixed(1)}%</text>`;
    }
    const zeroY = yOf(0);
    grid += `<line x1="${padL}" y1="${zeroY.toFixed(1)}" x2="${W - padR}" y2="${zeroY.toFixed(1)}" stroke="#CBD5E1" stroke-dasharray="3 3" />`;

    const lastPt = points[points.length - 1];
    const lastX = xOf(points.length - 1);
    const yStrat = yOf(lastPt.strat);
    const yEq = yOf(lastPt.eq);
    const yHs = yOf(lastPt.hs);
    const adjY = layoutEndLabels(
      [
        { key: "strat", y: yStrat },
        { key: "eq", y: yEq },
        { key: "hs", y: yHs },
      ],
      padT + 8,
      H - padB - 4,
      18
    );

    svg.innerHTML = `
      <defs>
        <linearGradient id="liveRedFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#DB2142" stop-opacity="0.16" />
          <stop offset="100%" stop-color="#DB2142" stop-opacity="0.0" />
        </linearGradient>
      </defs>
      ${grid}
      <text x="${padL}" y="${H - 6}" text-anchor="start" font-size="11" fill="#7B8494">${esc(points[0].date.slice(5))}</text>
      <text x="${lastX.toFixed(1)}" y="${H - 6}" text-anchor="end" font-size="11" fill="#7B8494">${esc(lastPt.date.slice(5))}</text>
      <path d="${areaPath}" fill="url(#liveRedFill)" />
      <path d="${pathOf("hs")}" fill="none" stroke="#94A3B8" stroke-width="1.8" stroke-dasharray="2 3" />
      <path d="${pathOf("eq")}" fill="none" stroke="#1F3A5F" stroke-width="2" stroke-dasharray="5 3" />
      <path d="${pathOf("strat")}" fill="none" stroke="#DB2142" stroke-width="2.6" />
      <circle cx="${lastX.toFixed(1)}" cy="${yHs.toFixed(1)}" r="3" fill="#94A3B8" />
      <circle cx="${lastX.toFixed(1)}" cy="${yEq.toFixed(1)}" r="3.2" fill="#1F3A5F" />
      <circle cx="${lastX.toFixed(1)}" cy="${yStrat.toFixed(1)}" r="4" fill="#DB2142" />
      <text x="${(lastX + 8).toFixed(1)}" y="${(adjY.strat + 4).toFixed(1)}" font-size="12" font-weight="800" fill="#DB2142">${fmtPct(lastPt.strat)}</text>
      <text x="${(lastX + 8).toFixed(1)}" y="${(adjY.eq + 4).toFixed(1)}" font-size="11.5" font-weight="700" fill="#1F3A5F">${fmtPct(lastPt.eq)}</text>
      <text x="${(lastX + 8).toFixed(1)}" y="${(adjY.hs + 4).toFixed(1)}" font-size="11.5" font-weight="600" fill="#64748B">${fmtPct(lastPt.hs)}</text>
    `;
  }

  function renderPerf(data) {
    const box = document.getElementById("perfContent");
    const bt = data.backtest || {};
    const s = bt.summary || {};

    const points = (bt.series || []).map((p) => ({
      date: p.date,
      strat: Number(p.strategy_ret || 0),
      eq: Number(p.eq_ret || 0),
      hs: Number(p.hs300_ret || 0),
    }));

    const stratVal = Number(s.strategy_return_pct || 0);
    const eqVal = Number(s.eq_return_pct || 0);
    const hsVal = Number(s.hs300_return_pct || 0);
    const alphaHs = Number(s.alpha_vs_hs300_pct || 0);
    const buckets = s.day_buckets || {};
    const poolCnt = Number(s.pool_count || data.pool_count || 9);
    const piggyDays = Number(s.piggybank_days || 0);
    const xirrVal = s.strategy_xirr_pct != null ? Number(s.strategy_xirr_pct) : null;
    const footLeft = `两点半不看盘 · ${s.start_date || "--"} ~ ${s.end_date || "--"}（${s.trading_days || "--"} 个交易日历史净值模拟）`;

    box.innerHTML = `
      <div class="card-header">
        <div class="card-title-wrap">
          <div class="card-kicker">V${esc(data.strategy_version || "2.0")} 策略历史回测参考 · 单日封顶 ${Number(data.max_daily_budget || 300).toFixed(0)} 元</div>
          <h2 class="card-title">近 3 年历史回测 vs 双基准</h2>
        </div>
        <span class="pill is-warn">历史回测 · 非实盘</span>
      </div>

      <div class="perf-kpis">
        <div class="perf-kpi-box is-primary">
          <div class="perf-kpi-label"><span class="line-swatch red"></span><span>本方法回测</span></div>
          <div class="perf-kpi-val num up">${fmtPct(stratVal)}</div>
        </div>
        <div class="perf-kpi-box">
          <div class="perf-kpi-label"><span class="line-swatch navy"></span><span>${poolCnt} 只等权基准</span></div>
          <div class="perf-kpi-val num navy">${fmtPct(eqVal)}</div>
        </div>
        <div class="perf-kpi-box">
          <div class="perf-kpi-label"><span class="line-swatch slate"></span><span>同期沪深 300</span></div>
          <div class="perf-kpi-val num muted">${fmtPct(hsVal)}</div>
        </div>
      </div>

      <div class="perf-chart-wrap">
        <svg id="curveSvg" viewBox="0 0 640 224" preserveAspectRatio="xMidYMid meet"></svg>
      </div>

      <div class="perf-stats-grid">
        <div class="perf-stat">
          <div class="perf-stat-label">${xirrVal != null ? "年化 XIRR / 超300" : "跑赢沪深 300"}</div>
          <div class="perf-stat-val num up">${xirrVal != null ? `${fmtPct(xirrVal)} · ${fmtPct(alphaHs)}` : fmtPct(alphaHs)}</div>
        </div>
        <div class="perf-stat">
          <div class="perf-stat-label">最大回撤对比</div>
          <div class="perf-stat-val num">${Number(s.strategy_mdd_pct || 0).toFixed(1)}% vs ${Number(s.hs300_mdd_pct || 0).toFixed(1)}%</div>
        </div>
        <div class="perf-stat">
          <div class="perf-stat-label">日均模拟投入</div>
          <div class="perf-stat-val num">${Number(s.avg_daily_invest || 0).toFixed(0)} 元/天</div>
        </div>
        <div class="perf-stat">
          <div class="perf-stat-label">高切低 / 抽弹药</div>
          <div class="perf-stat-val num">${s.rebalance_count || 0} 次</div>
        </div>
      </div>

      <div class="bucket-strip num">
        <span>3 年发车节奏分布：</span>
        <span>0元观望 <strong>${buckets["0"] || 0}</strong>天${piggyDays > 0 ? ` · 存短债 <strong>${piggyDays}</strong>天` : ""} · 买1只 <strong>${buckets["1"] || 0}</strong>天 · 买2只 <strong>${buckets["2"] || 0}</strong>天 · 买3只 <strong>${buckets["3"] || 0}</strong>天</span>
      </div>

      <div class="card-watermark">
        <span class="wm-brand">${esc(footLeft)}</span>
        <span>历史回测不代表实盘与未来收益</span>
      </div>
    `;

    const svg = document.getElementById("curveSvg");
    if (points.length < 2) {
      svg.innerHTML = '<text x="320" y="112" text-anchor="middle" fill="#7B8494" font-size="13">暂无足够曲线数据</text>';
      return;
    }

    const W = 640, H = 224, padL = 44, padR = 78, padT = 18, padB = 26;
    const allVals = points.flatMap((p) => [p.strat, p.eq, p.hs]);
    let minV = Math.min(0, ...allVals);
    let maxV = Math.max(5, ...allVals);
    const span = Math.max(2, maxV - minV);
    minV -= span * 0.08;
    maxV += span * 0.1;

    const xOf = (i) => padL + (i / (points.length - 1)) * (W - padL - padR);
    const yOf = (v) => padT + (1 - (v - minV) / (maxV - minV)) * (H - padT - padB);
    const pathOf = (key) =>
      points.map((p, i) => `${i === 0 ? "M" : "L"}${xOf(i).toFixed(1)},${yOf(p[key]).toFixed(1)}`).join(" ");
    const areaPath = `${pathOf("strat")} L${xOf(points.length - 1).toFixed(1)},${yOf(minV).toFixed(1)} L${xOf(0).toFixed(1)},${yOf(minV).toFixed(1)} Z`;

    let grid = "";
    for (let i = 0; i <= 3; i++) {
      const val = minV + ((maxV - minV) * i) / 3;
      const y = yOf(val);
      grid += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="#EFEDE8" stroke-width="1" />`;
      grid += `<text x="${padL - 7}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="#7B8494">${val.toFixed(0)}%</text>`;
    }
    const zeroY = yOf(0);
    grid += `<line x1="${padL}" y1="${zeroY.toFixed(1)}" x2="${W - padR}" y2="${zeroY.toFixed(1)}" stroke="#CBD5E1" stroke-dasharray="3 3" />`;

    const lastPt = points[points.length - 1];
    const lastX = xOf(points.length - 1);
    const yStrat = yOf(lastPt.strat);
    const yEq = yOf(lastPt.eq);
    const yHs = yOf(lastPt.hs);

    const adjY = layoutEndLabels(
      [
        { key: "strat", y: yStrat },
        { key: "eq", y: yEq },
        { key: "hs", y: yHs },
      ],
      padT + 8,
      H - padB - 4,
      18
    );

    const midPt = points[Math.floor(points.length / 2)];
    const midX = xOf(Math.floor(points.length / 2));

    svg.innerHTML = `
      <defs>
        <linearGradient id="perfRedFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#DB2142" stop-opacity="0.16" />
          <stop offset="100%" stop-color="#DB2142" stop-opacity="0.0" />
        </linearGradient>
      </defs>
      ${grid}
      <text x="${padL}" y="${H - 6}" text-anchor="start" font-size="11" fill="#7B8494">${points[0].date.slice(0, 7)}</text>
      <text x="${midX.toFixed(1)}" y="${H - 6}" text-anchor="middle" font-size="11" fill="#7B8494">${midPt.date.slice(0, 7)}</text>
      <text x="${lastX.toFixed(1)}" y="${H - 6}" text-anchor="end" font-size="11" fill="#7B8494">${lastPt.date.slice(0, 7)}</text>

      <path d="${areaPath}" fill="url(#perfRedFill)" />
      <path d="${pathOf("hs")}" fill="none" stroke="#94A3B8" stroke-width="1.8" stroke-dasharray="2 3" />
      <path d="${pathOf("eq")}" fill="none" stroke="#1F3A5F" stroke-width="2" stroke-dasharray="5 3" />
      <path d="${pathOf("strat")}" fill="none" stroke="#DB2142" stroke-width="2.6" />

      <circle cx="${lastX.toFixed(1)}" cy="${yHs.toFixed(1)}" r="3" fill="#94A3B8" />
      <circle cx="${lastX.toFixed(1)}" cy="${yEq.toFixed(1)}" r="3.2" fill="#1F3A5F" />
      <circle cx="${lastX.toFixed(1)}" cy="${yStrat.toFixed(1)}" r="4" fill="#DB2142" />

      <text x="${(lastX + 8).toFixed(1)}" y="${(adjY.strat + 4).toFixed(1)}" font-size="12" font-weight="800" fill="#DB2142">${fmtPct(lastPt.strat)}</text>
      <text x="${(lastX + 8).toFixed(1)}" y="${(adjY.eq + 4).toFixed(1)}" font-size="11.5" font-weight="700" fill="#1F3A5F">${fmtPct(lastPt.eq)}</text>
      <text x="${(lastX + 8).toFixed(1)}" y="${(adjY.hs + 4).toFixed(1)}" font-size="11.5" font-weight="600" fill="#64748B">${fmtPct(lastPt.hs)}</text>
    `;
  }

  function renderHoldings(data) {
    const box = document.getElementById("holdingsContent");
    const holdings = data.holdings || [];
    const inTransit = (data.allocation || {}).in_transit_orders || [];
    const kpis = data.kpis || {};
    const boardMap = buildBoardMap(data);

    const grouped = Array.isArray(data.holdings_grouped) && data.holdings_grouped.length > 0 ? data.holdings_grouped : null;
    const merged = [];
    if (grouped) {
      grouped.forEach((g) => {
        merged.push({
          key: String(g.track_id || g.track_name || g.code || ""),
          code: String(g.code || ""),
          trackName: String(g.track_name || indexTrackName(g.code, "", g.short_name)),
          fundLabel: String(g.short_name || shortName(g.code, "", "")),
          mv: Number(g.market_value || 0),
          inTransitBuy: Number(g.in_transit_buy || 0),
          totalAmt: Number(g.total_amount || 0),
          pnl: Number(g.profit || 0),
          pct: g.profit_pct === null || g.profit_pct === undefined ? null : Number(g.profit_pct),
          confirmed: Boolean(g.confirmed),
          isBasket: Boolean(g.is_basket) && Array.isArray(g.children) && g.children.length > 0,
          children: Array.isArray(g.children) ? g.children : [],
          compactSummary: String(g.compact_summary || ""),
        });
      });
    } else {
      // Aggregate in-transit buy amounts by fund code so both confirmed & brand-new in-transit positions are shown.
      const transitByCode = {};
      inTransit.forEach((o) => {
        const c = String(o.fund_code || "");
        if (!c) return;
        if (!transitByCode[c]) {
          transitByCode[c] = {
            code: c,
            track_name: indexTrackName(c, "", o.short_name),
            fundLabel: shortName(c, o.fund_name, o.short_name),
            amount: 0,
            status: o.status || "已受理，待T+1确认",
          };
        }
        transitByCode[c].amount += Number(o.amount || 0);
      });

      const seenCodes = new Set();
      holdings.forEach((h) => {
        const c = String(h.code || "");
        seenCodes.add(c);
        const mv = Number(h.market_value || 0);
        const tAmt = Math.max(Number(h.in_transit_buy || 0), Number(transitByCode[c] ? transitByCode[c].amount : 0));
        const totalAmt = mv + tAmt;
        const pnl = Number(h.profit || 0);
        const pct = Number(h.profit_pct || 0);
        merged.push({
          key: c,
          code: c,
          trackName: indexTrackName(c, h.track_name, shortName(c, h.name, h.short_name)),
          fundLabel: shortName(c, h.name, h.short_name),
          mv,
          inTransitBuy: tAmt,
          totalAmt,
          pnl,
          pct,
          confirmed: true,
          isBasket: false,
          children: [],
          compactSummary: "",
        });
      });

      Object.keys(transitByCode).forEach((c) => {
        if (seenCodes.has(c)) return;
        const t = transitByCode[c];
        merged.push({
          key: c,
          code: c,
          trackName: t.track_name,
          fundLabel: t.fundLabel || t.track_name,
          mv: 0,
          inTransitBuy: t.amount,
          totalAmt: t.amount,
          pnl: 0,
          pct: null,
          confirmed: false,
          isBasket: false,
          children: [],
          compactSummary: "",
        });
      });

      merged.sort((a, b) => b.totalAmt - a.totalAmt);
    }

    if (merged.length > 0) {
      const sumTotal = merged.reduce((acc, item) => acc + item.totalAmt, 0);
      const sumMv = merged.reduce((acc, item) => acc + item.mv, 0);
      const sumTransit = merged.reduce((acc, item) => acc + item.inTransitBuy, 0);
      const sumPnl = Number(kpis.total_profit != null ? kpis.total_profit : merged.reduce((acc, item) => acc + item.pnl, 0));
      const sumRetPct = Number(kpis.total_return_pct != null ? kpis.total_return_pct : 0);
      const sumPnlCls = sumPnl > 0 ? "up" : sumPnl < 0 ? "down" : "muted";
      const totalAssetsDisp = Number(kpis.total_assets != null ? kpis.total_assets : sumTotal);

      const summaryHtml = `
        <div class="holdings-summary-strip">
          <div class="holdings-kpi">
            <span class="holdings-kpi-label">总持仓（含在途）</span>
            <span class="holdings-kpi-val num">${fmtMoney(totalAssetsDisp)}</span>
          </div>
          <div class="holdings-kpi">
            <span class="holdings-kpi-label">已确认市值</span>
            <span class="holdings-kpi-val num">${fmtMoney(sumMv)}${sumTransit > 0 ? `<small class="muted"> · 在途 +${sumTransit.toFixed(0)}元</small>` : ""}</span>
          </div>
          <div class="holdings-kpi">
            <span class="holdings-kpi-label">持仓累计盈亏</span>
            <span class="holdings-kpi-val num ${sumPnlCls}">${fmtSignedMoney(sumPnl)} (${fmtPct(sumRetPct)})</span>
          </div>
        </div>
      `;

      const rowsHtml = merged
        .map((item) => {
          const wt = sumTotal > 0 ? (item.totalAmt / sumTotal) * 100 : 0;
          const cls = item.pnl > 0 ? "up" : item.pnl < 0 ? "down" : "muted";
          const b = boardMap[item.code];
          const stHtml = b
            ? `<span class="status-tag ${statusClass(b.status_label)}" style="font-size:10.5px;padding:1px 6px;">${esc(b.status_label)}</span>`
            : "";
          const subExtra = item.confirmed
            ? item.inTransitBuy > 0
              ? ` · 已确认 ${item.mv.toFixed(2)}元 + 在途 ${item.inTransitBuy.toFixed(0)}元`
              : ""
            : " · 今日在途，待T+1确认";
          const pnlHtml = item.confirmed
            ? `<div class="data-row-pnl ${cls}">${fmtSignedMoney(item.pnl)} (${fmtPct(item.pct)})</div>`
            : `<div class="data-row-pnl muted">待确认份额</div>`;

          const isExpanded = !state.shotMode && item.isBasket && Boolean(state.expandedHoldingTracks[item.key]);
          const titleHtml = item.isBasket
            ? state.shotMode
              ? `<span>${esc(item.trackName)}（拼盘 ${item.children.length}只）</span>`
              : `<button type="button" class="holding-basket-toggle" data-holding-toggle="${esc(item.key)}">${esc(item.trackName)} <span class="basket-arrow">${isExpanded ? "▾" : "▸"}</span> <span class="basket-cnt">(${item.children.length}只)</span></button>`
            : `<span>${esc(item.trackName)}</span>`;

          const fundLineHtml = item.isBasket
            ? `<div class="holding-basket-compact muted num">在持：${esc(item.compactSummary || item.children.map((ch) => `${ch.short_name} ${Number(ch.total_amount || 0).toFixed(0)}元`).join(" + "))}</div>`
            : `<div class="data-row-fund muted num" style="font-size:11.5px;margin-top:2px;">${esc(item.fundLabel)} · ${esc(item.code)}</div>`;

          let childrenHtml = "";
          if (isExpanded) {
            const cRows = item.children
              .map((ch) => {
                const cPnl = Number(ch.profit || 0);
                const cCls = cPnl > 0 ? "up" : cPnl < 0 ? "down" : "muted";
                const cPnlTxt = ch.confirmed
                  ? `${fmtSignedMoney(cPnl)} (${fmtPct(ch.profit_pct)})`
                  : "在途待确认";
                return `
                  <div class="holding-child-row">
                    <div class="holding-child-left">
                      ${ch.tier ? `<span class="uq-tier">T${esc(ch.tier)}</span>` : ""}
                      <span class="holding-child-name">${esc(ch.short_name)}</span>
                      <span class="holding-child-code muted num">${esc(ch.code)}</span>
                    </div>
                    <div class="holding-child-right num">
                      <span>${fmtMoney(ch.total_amount)}</span>
                      <span class="${cCls}">${cPnlTxt}</span>
                    </div>
                  </div>
                `;
              })
              .join("");
            childrenHtml = `<div class="holding-children-panel">${cRows}</div>`;
          }

          return `
            <div class="data-row-block">
              <div class="data-row">
                <div class="data-row-main">
                  <div class="data-row-title">
                    ${titleHtml}
                    ${stHtml}
                  </div>
                  ${fundLineHtml}
                  <div class="data-row-sub num">仓位占比 ${wt.toFixed(1)}%${subExtra}</div>
                  <div class="weight-bar"><div class="weight-bar-fill" style="width:${Math.min(100, wt).toFixed(1)}%"></div></div>
                </div>
                <div class="data-row-right num">
                  <div class="data-row-val">${fmtMoney(item.totalAmt)}</div>
                  ${pnlHtml}
                </div>
              </div>
              ${childrenHtml}
            </div>
          `;
        })
        .join("");

      const badgeText = sumTransit > 0
        ? `持有 ${merged.length} 个方向 · 含在途`
        : `持有 ${merged.length} 个方向`;

      box.innerHTML = `
        <div class="card-header">
          <div class="card-title-wrap">
            <div class="card-kicker">真实持仓 · 摊开记账</div>
            <h2 class="card-title">当前实盘持仓明细</h2>
          </div>
          <span class="pill is-live num">${badgeText}</span>
        </div>
        ${summaryHtml}
        <div class="data-list">${rowsHtml}</div>
        <div class="card-watermark">
          <span class="wm-brand">每日实盘账本</span>
          <span>合计持仓 ${fmtMoney(totalAssetsDisp)} · 实盘持仓记录，不构成投资建议</span>
        </div>
      `;

      box.querySelectorAll("[data-holding-toggle]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const k = btn.dataset.holdingToggle;
          state.expandedHoldingTracks[k] = !state.expandedHoldingTracks[k];
          renderHoldings(data);
        });
      });
      return;
    }

    box.innerHTML = `
      <div class="card-header">
        <div class="card-title-wrap">
          <div class="card-kicker">真实持仓 · 摊开记账</div>
          <h2 class="card-title">当前实盘持仓明细</h2>
        </div>
        <span class="pill">待确认持仓</span>
      </div>
      <div class="empty-box">
        <span class="empty-dot"></span>
        <span>开启实盘并在 T+1 确认份额后，这里将展示各方向持仓金额、占比与累计盈亏明细。</span>
      </div>
      <div class="card-watermark">
        <span class="wm-brand">每日实盘账本</span>
        <span>演练模式不写入模拟持仓</span>
      </div>
    `;
  }

  function renderLedger(data) {
    const box = document.getElementById("ledgerContent");
    const orders = data.recent_orders || [];

    if (orders.length > 0) {
      const rowsHtml = orders
        .slice(0, 12)
        .map((o) => {
          const isSell = String(o.side).toUpperCase() === "SELL";
          const sName = shortName(o.fund_code, o.fund_name, o.short_name);
          const status = String(o.status || "已提交");
          const isConfirmed = status.includes("确认成功");
          const isCancel = status.includes("撤单") || status.includes("失败");
          const stCls = isConfirmed ? "is-live" : isCancel ? "is-warn" : "";
          return `
            <div class="data-row">
              <div class="data-row-main">
                <div class="data-row-title">
                  <span>${esc(sName)}</span>
                  <span class="muted num" style="font-size:12px;font-weight:500;">${esc(o.fund_code)}</span>
                </div>
                <div class="data-row-sub num">${esc(o.trade_date)} · ${isSell ? "高切低卖出" : "低吸买入"}</div>
              </div>
              <div class="data-row-right num">
                <div class="data-row-val ${isSell ? "down" : "up"}">${isSell ? "-" : "+"}${Number(o.amount || 0).toFixed(0)} 元</div>
                <div class="data-row-pnl"><span class="pill ${stCls}" style="padding:1px 7px;font-size:11px;">${esc(status)}</span></div>
              </div>
            </div>
          `;
        })
        .join("");

      box.innerHTML = `
        <div class="card-header">
          <div class="card-title-wrap">
            <div class="card-kicker">爱基金真实委托流水（严格过滤演练记录）</div>
            <h2 class="card-title">实盘交易记录</h2>
          </div>
          <span class="pill is-live num">共 ${orders.length} 笔</span>
        </div>
        <div class="data-list">${rowsHtml}</div>
        <div class="card-watermark">
          <span class="wm-brand">两点半不看盘</span>
          <span>最近 ${Math.min(12, orders.length)} 笔实盘记录</span>
        </div>
      `;
      return;
    }

    box.innerHTML = `
      <div class="card-header">
        <div class="card-title-wrap">
          <div class="card-kicker">爱基金真实委托流水（严格过滤演练记录）</div>
          <h2 class="card-title">实盘交易记录</h2>
        </div>
        <span class="pill">暂无实盘成交</span>
      </div>
      <div class="empty-box">
        <span class="empty-dot"></span>
        <span>开启实盘后，每日 14:15 自动委托的申购/调仓单与 T+1 确认状态会同步记录在此。</span>
      </div>
      <div class="card-watermark">
        <span class="wm-brand">两点半不看盘</span>
        <span>严禁演练记录混入实盘账本</span>
      </div>
    `;
  }

  function renderAll(data) {
    state.data = data;
    const modeBadge = document.getElementById("modeBadge");
    const isLive = data.mode === "live" || Number((data.kpis || {}).live_days || 0) > 0;
    modeBadge.textContent = isLive ? "实盘运行中" : "演练预览模式";
    modeBadge.classList.toggle("is-live", isLive);

    renderRiskStrip(data);
    renderDailyPoster(data);
    renderDisciplineCard(data);
    renderRadar(data);
    renderCalendar(data);
    renderReturns(data);
    renderPerf(data);
    renderHoldings(data);
    renderLedger(data);
  }

  function initControls() {
    const params = new URLSearchParams(window.location.search);
    const shot = params.get("shot");
    const preset = params.get("preset");
    const wParam = Number(params.get("w") || 0);

    if (preset && PRESET_WIDTHS[preset]) {
      state.preset = preset;
    }
    if (shot && CARD_LABELS[shot]) {
      state.shotMode = true;
      state.focusCard = shot;
      state.shotWidth = wParam >= 320 && wParam <= 1280 ? wParam : (PRESET_WIDTHS[state.preset] || 680);
    }

    applyLayoutState();

    document.querySelectorAll(".view-toggle-group .studio-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.viewMode = btn.dataset.viewMode;
        applyLayoutState();
      });
    });

    document.querySelectorAll(".preset-group .studio-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.preset = btn.dataset.preset;
        applyLayoutState();
      });
    });

    document.querySelectorAll(".drawer-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.drawerTab = btn.dataset.drawerTab;
        applyDrawerTab();
      });
    });

    const selectEl = document.getElementById("focusSelect");
    selectEl.addEventListener("change", () => {
      state.focusCard = selectEl.value;
      state.shotMode = false;
      applyLayoutState();
    });

    document.getElementById("btnPureShot").addEventListener("click", () => {
      openPureShot(state.focusCard);
    });

    document.getElementById("btnOpenPureFromBar").addEventListener("click", () => {
      openPureShot(state.focusCard);
    });

    document.getElementById("btnExitFocus").addEventListener("click", () => {
      state.focusCard = "all";
      state.shotMode = false;
      applyLayoutState();
    });

    document.querySelectorAll(".card-shot-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        openPureShot(btn.dataset.shotTarget);
      });
    });
  }

  initControls();

  fetch("/data/dashboard.json?ts=" + Date.now())
    .then((r) => r.json())
    .then((json) => renderAll(json))
    .catch((err) => {
      document.getElementById("dailyPosterContent").innerHTML =
        `<h1 class="poster-headline">数据加载失败</h1><p class="muted">${esc(err)}</p>`;
    });
})();
