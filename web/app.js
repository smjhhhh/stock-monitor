// Stock Monitor 前端逻辑
const POLL_INTERVAL_MS = 5000;

let lastSnapshot = null;

async function fetchState() {
  const res = await fetch("/api/state");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function postJSON(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`HTTP ${res.status}: ${txt}`);
  }
  return res.json();
}

function fmt(v, digits = 4) {
  if (v == null || isNaN(v)) return "—";
  return Number(v).toFixed(digits);
}

function fmtMarketCap(v) {
  if (!v) return "—";
  if (v >= 1e12) return "$" + (v / 1e12).toFixed(2) + "T";
  if (v >= 1e9)  return "$" + (v / 1e9 ).toFixed(2) + "B";
  if (v >= 1e6)  return "$" + (v / 1e6 ).toFixed(2) + "M";
  return "$" + v.toFixed(0);
}

function fmtPct(p) {
  if (p == null) return "—";
  return (p * 100).toFixed(2) + "%";
}

function fmtTime(ts) {
  if (!ts) return "—";
  try {
    const d = new Date(ts);
    return d.toLocaleTimeString("zh-CN", { hour12: false });
  } catch {
    return ts;
  }
}

function renderTopbar(snap) {
  const dot = document.getElementById("statusDot");
  const text = document.getElementById("statusText");
  dot.className = "status-dot";
  if (snap.last_poll_status === "ok") { dot.classList.add("ok"); text.textContent = "运行中"; }
  else if (snap.last_poll_status === "market_closed") { dot.classList.add("closed"); text.textContent = "盘外（待机）"; }
  else if (snap.last_poll_status === "error") { dot.classList.add("error"); text.textContent = "错误（看日志）"; }
  else { text.textContent = snap.last_poll_status; }

  document.getElementById("marketStatus").textContent = snap.market_open ? "盘中 🟢" : "已收盘";
  document.getElementById("lastPoll").textContent = fmtTime(snap.last_poll_at);
  document.getElementById("currentDate").textContent = snap.current_date || "—";
}

function renderGlobalThresholds(snap) {
  const g = snap.global_thresholds;
  // 仅在用户没有正在编辑时填充（避免每5秒清空输入）
  for (const [id, key] of [
    ["dropLarge", "drop_large"],
    ["dropSmall", "drop_small"],
    ["riseLarge", "rise_large"],
    ["riseSmall", "rise_small"],
  ]) {
    const el = document.getElementById(id);
    if (document.activeElement !== el) {
      el.value = (g[key] * 100).toFixed(2);
    }
  }
}

function renderTickers(snap) {
  const body = document.getElementById("tickersBody");
  document.getElementById("tickerCount").textContent =
    `(${snap.tickers.length} 只，启用 ${snap.tickers.filter(t => t.enabled).length})`;

  body.innerHTML = "";
  for (const t of snap.tickers) {
    const tr = document.createElement("tr");
    if (!t.enabled) tr.classList.add("disabled");

    const dropCls = t.drop_pct > 0 ? "red" : "";
    const riseCls = t.rise_pct > 0 ? "green" : "";
    const dropArmed = t.drop_armed ? '<span class="armed">●武装</span>' : '<span class="triggered">○已触发</span>';
    const riseArmed = t.rise_armed ? '<span class="armed">●武装</span>' : '<span class="triggered">○已触发</span>';

    tr.innerHTML = `
      <td><b>${t.symbol}</b></td>
      <td>${t.name}</td>
      <td><span class="badge ${t.cap}">${t.cap === 'large' ? '大盘' : '小盘'}</span></td>
      <td class="num">${fmtMarketCap(t.market_cap)}</td>
      <td class="num">${fmt(t.last_price)}</td>
      <td class="num">${fmt(t.day_high)}</td>
      <td class="num">${fmt(t.day_low)}</td>
      <td class="num pct ${dropCls}">${fmtPct(t.drop_pct)}</td>
      <td class="num pct ${riseCls}">${fmtPct(t.rise_pct)}</td>
      <td class="num input-cell">
        <input type="number" step="any" min="0.01" max="50"
               value="${(t.drop_threshold * 100).toFixed(2)}"
               data-sym="${t.symbol}" data-field="drop_threshold" />%
      </td>
      <td class="num input-cell">
        <input type="number" step="any" min="0.01" max="50"
               value="${(t.rise_threshold * 100).toFixed(2)}"
               data-sym="${t.symbol}" data-field="rise_threshold" />%
      </td>
      <td>下:${dropArmed}<br/>上:${riseArmed}</td>
      <td>
        <input type="checkbox" ${t.enabled ? "checked" : ""}
               data-sym="${t.symbol}" data-field="enabled" />
      </td>
      <td><button data-sym="${t.symbol}" class="save-btn">保存</button></td>
      <td><button data-sym="${t.symbol}" class="del-btn" style="color:var(--red); border-color:#5a1f24;">删除</button></td>
    `;
    body.appendChild(tr);
  }

  // 绑定保存/删除按钮
  body.querySelectorAll(".save-btn").forEach(btn => {
    btn.addEventListener("click", () => saveTicker(btn.dataset.sym));
  });
  body.querySelectorAll(".del-btn").forEach(btn => {
    btn.addEventListener("click", () => deleteTicker(btn.dataset.sym));
  });
}

async function addTicker() {
  const input = document.getElementById("addSymbol");
  const sym = (input.value || "").trim().toUpperCase();
  if (!sym) { toast("请输入股票代码", "error"); return; }
  try {
    const res = await fetch("/api/tickers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol: sym }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    const t = await res.json();
    toast(`已添加 ${t.symbol} (${t.name})`, "ok");
    input.value = "";
    refresh();
  } catch (e) {
    toast(`添加失败: ${e.message}`, "error");
  }
}

async function deleteTicker(symbol) {
  if (!confirm(`确认删除 ${symbol}？`)) return;
  try {
    const res = await fetch(`/api/tickers/${symbol}`, { method: "DELETE" });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    toast(`已删除 ${symbol}`, "ok");
    refresh();
  } catch (e) {
    toast(`删除失败: ${e.message}`, "error");
  }
}

function renderEvents(snap) {
  const body = document.getElementById("eventsBody");
  const empty = document.getElementById("eventsEmpty");
  const events = snap.todays_events || [];
  document.getElementById("eventCount").textContent = `(${events.length})`;

  body.innerHTML = "";
  if (events.length === 0) {
    empty.style.display = "block";
    return;
  }
  empty.style.display = "none";
  for (const ev of events) {
    const tr = document.createElement("tr");
    const cls = ev.type === "drop" ? "ev-drop" : "ev-rise";
    const arrow = ev.type === "drop" ? "↓ 下跌" : "↑ 反弹";
    tr.innerHTML = `
      <td>${fmtTime(ev.ts)}</td>
      <td class="${cls}">${arrow}</td>
      <td><b>${ev.symbol}</b></td>
      <td>${ev.name}</td>
      <td class="num">${fmt(ev.extreme_price)}</td>
      <td class="num">${fmt(ev.current_price)}</td>
      <td class="num ${cls}">${fmtPct(ev.pct)}</td>
    `;
    body.appendChild(tr);
  }
}

async function saveGlobal() {
  const payload = {
    drop_large: parseFloat(document.getElementById("dropLarge").value) / 100,
    drop_small: parseFloat(document.getElementById("dropSmall").value) / 100,
    rise_large: parseFloat(document.getElementById("riseLarge").value) / 100,
    rise_small: parseFloat(document.getElementById("riseSmall").value) / 100,
    apply_to_all: document.getElementById("applyAll").checked,
  };
  try {
    await postJSON("/api/settings/global", payload);
    toast("全局阈值已保存", "ok");
    refresh();
  } catch (e) {
    toast("保存失败: " + e.message, "error");
  }
}

async function saveTicker(symbol) {
  const dropEl = document.querySelector(`input[data-sym="${symbol}"][data-field="drop_threshold"]`);
  const riseEl = document.querySelector(`input[data-sym="${symbol}"][data-field="rise_threshold"]`);
  const enEl   = document.querySelector(`input[data-sym="${symbol}"][data-field="enabled"]`);
  const payload = {
    drop_threshold: parseFloat(dropEl.value) / 100,
    rise_threshold: parseFloat(riseEl.value) / 100,
    enabled: enEl.checked,
  };
  try {
    await postJSON(`/api/settings/ticker/${symbol}`, payload);
    toast(`${symbol} 已保存`, "ok");
    refresh();
  } catch (e) {
    toast(`${symbol} 保存失败: ${e.message}`, "error");
  }
}

function toast(msg, kind) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = `toast show ${kind || ""}`;
  setTimeout(() => { el.className = "toast"; }, 2500);
}

async function refresh() {
  try {
    const snap = await fetchState();
    lastSnapshot = snap;
    renderTopbar(snap);
    renderGlobalThresholds(snap);
    renderTickers(snap);
    renderEvents(snap);
  } catch (e) {
    document.getElementById("statusText").textContent = "连接失败: " + e.message;
    document.getElementById("statusDot").className = "status-dot error";
  }
}

window.saveGlobal = saveGlobal;
window.addTicker = addTicker;

// 让 addSymbol 输入框按 Enter 也能添加
document.addEventListener("DOMContentLoaded", () => {
  const inp = document.getElementById("addSymbol");
  if (inp) inp.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); addTicker(); }
  });
});

refresh();
setInterval(refresh, POLL_INTERVAL_MS);
