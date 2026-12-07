import { esc, lineChart, networkMap, fmtNum } from "/static/charts.js";

const $ = (s, r = document) => r.querySelector(s);
const view = $("#view");
const S = { meta: null, tab: "overview", pair: null, heat: "before", chat: [] };
const SEV = { critical: ["▲", "Critical"], high: ["◆", "High"], medium: ["●", "Medium"], low: ["✓", "OK"] };

// ------------------------------------------------------------------ helpers
async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : undefined);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.detail || r.statusText), { status: r.status });
  return j;
}
const fac = (id) => S.meta.facilities.find((f) => f.id === id)?.name ?? id;
const med = (id) => S.meta.medicines.find((m) => m.id === id) ?? { name: id, unit: "units" };
const inr = (v) => "₹" + Math.round(v).toLocaleString("en-IN");
const days = (d) => (d == null ? ">90 d" : d < 1 ? "<1 d" : d.toFixed(1) + " d");
const dshort = (d) => (d == null ? "90+" : d < 1 ? "<1d" : Math.round(d) + "d");
const date = (iso) => new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
const chip = (sev) => `<span class="chip sev-${sev}"><span aria-hidden="true">${SEV[sev][0]}</span>${SEV[sev][1]}</span>`;
const toast = (msg) => { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("show"), 3500); };
const skeleton = () => (view.innerHTML = `<div class="grid kpis">${'<div class="skeleton"></div>'.repeat(6)}</div><div class="skeleton" style="height:300px"></div>`);
const store = { get: (k) => { try { return localStorage.getItem(k) || ""; } catch { return ""; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } } };
const openPair = (f, m) => { S.pair = { f, m }; go("forecast"); };

// ------------------------------------------------------------------ router
async function go(tab) {
  S.tab = tab;
  history.replaceState(null, "", "#" + tab);
  document.querySelectorAll("#tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === tab)));
  skeleton();
  try { await { overview, forecast, expiry, redistribution, procurement, analyst }[tab](); }
  catch (e) { view.innerHTML = `<div class="card empty">Something went wrong: ${esc(e.message)}</div>`; }
}

// ------------------------------------------------------------------ overview
async function overview() {
  const o = await api("/api/overview"), k = o.kpis;
  const kpi = (l, v, d) => `<div class="card kpi"><div class="l">${l}</div><div class="v">${v}</div><div class="d">${d}</div></div>`;
  const heat = heatmap(o);
  view.innerHTML = `
  <div class="card brief" style="margin-bottom:14px"><span class="tag-ai">AI briefing &middot; ${esc(date(S.meta.dataset.today))}</span>
    <h2>${esc(o.briefing.headline)}</h2><ul>${o.briefing.bullets.map((b) => `<li>${esc(b)}</li>`).join("")}</ul></div>
  <div class="grid kpis">
    ${kpi("Critical risks", `${k.critical} <span class="arrow">→</span> ${k.critical_after}`, "now → after approving the plan")}
    ${kpi("Stock-outs within 14 days", k.at_risk_14d, `of ${k.series} facility-medicine pairs`)}
    ${kpi("Expiry waste at risk", `${inr(k.waste_value_before)}`, `${inr(k.waste_value_before - k.waste_value_after)} avoidable by transfers`)}
    ${kpi("Transfers proposed", k.transfers, `${inr(k.transfer_value)} of stock reused`)}
    ${kpi("Purchase need", inr(k.procurement_cost), "after redistribution, MOQ-pooled")}
    ${kpi("Forecast accuracy", k.forecast_accuracy ? Math.round(k.forecast_accuracy * 100) + "%" : "n/a", "weekly demand, 28-day hold-out")}
  </div>
  <div class="card" style="margin-bottom:14px"><div class="row between"><div><h3>Risk heatmap</h3><span class="muted">Days to stock-out. Click a cell to open its forecast.</span></div>
    <div class="seg" role="group" aria-label="Heatmap view"><button aria-pressed="${S.heat === "before"}" data-h="before">Today</button><button aria-pressed="${S.heat === "after"}" data-h="after">After plan</button></div></div>
    <div class="scroll" id="heat">${heat}</div></div>
  <div class="card"><h3>Top alerts</h3>${o.alerts.length ? o.alerts.map((a) => `<div class="alert" data-f="${a.facility_id}" data-m="${a.medicine_id}" tabindex="0" role="button">
    ${chip(a.severity)}<div><b>${esc(med(a.medicine_id).name)}</b> at ${esc(fac(a.facility_id))}<br><span class="muted">${a.dts == null ? "no stock-out in 90 days" : `runs out in ${days(a.dts)} (${esc(date(a.stockout_date))})`} &middot; lead time ${med(a.medicine_id).lead_time} d &middot; ${a.waste_units >= 1 ? `${Math.round(a.waste_units).toLocaleString("en-IN")} units will expire` : `${(a.cover_days ?? 0).toFixed(0)} d cover`}</span></div>
    <span class="muted">${a.sev_after !== a.severity ? `after plan: ${SEV[a.sev_after][1]}` : ""}</span></div>`).join("") : '<div class="empty">No active alerts.</div>'}</div>`;
  const wire = () => {
    view.querySelectorAll("[data-h]").forEach((b) => b.addEventListener("click", () => { S.heat = b.dataset.h; $("#heat").innerHTML = heatmap(o); view.querySelectorAll("[data-h]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.h === S.heat))); wire2(); }));
    wire2();
  };
  const wire2 = () => view.querySelectorAll("[data-f]").forEach((el) => { const f = () => openPair(el.dataset.f, el.dataset.m); el.addEventListener("click", f); el.addEventListener("keydown", (e) => (e.key === "Enter" || e.key === " ") && f()); });
  wire();
}
function heatmap(o) {
  const { facilities, medicines, cells } = o.heatmap, after = S.heat === "after";
  return `<table class="heat"><thead><tr><th></th>${medicines.map((m) => `<th title="${esc(med(m).name)}">${esc(med(m).name.split(" ")[0])}</th>`).join("")}</tr></thead><tbody>${facilities.map((f) => `<tr><th class="rowh" scope="row">${esc(fac(f))}</th>${medicines.map((m) => {
    const c = cells[f]?.[m];
    if (!c) return `<td><span class="cell none">–</span></td>`;
    const sev = after ? c.sev_after : c.sev;
    return `<td><button class="cell sev-${sev}" data-f="${f}" data-m="${m}" aria-label="${esc(fac(f))}, ${esc(med(m).name)}: ${SEV[sev][1]}, ${days(c.dts)}">${SEV[sev][0]} ${after ? "" : dshort(c.dts)}<small>${after ? SEV[sev][1] : SEV[sev][1]}</small></button></td>`;
  }).join("")}</tr>`).join("")}</tbody></table>`;
}

// ------------------------------------------------------------------ forecast
async function forecast() {
  if (!S.pair) { const r = await api("/api/risks"); const a = r[0]; S.pair = { f: a.facility_id, m: a.medicine_id }; }
  const o = await api("/api/overview");
  const stocked = Object.entries(o.heatmap.cells).flatMap(([f, ms]) => Object.keys(ms).map((m) => [f, m]));
  const { f, m } = S.pair;
  const [d, ex] = await Promise.all([api(`/api/series?facility=${f}&medicine=${m}`), api(`/api/explain?facility=${f}&medicine=${m}`)]);
  const st = d.state, md = med(m);
  view.innerHTML = `<div class="row between"><div><h2>Stock-out forecast</h2><p class="sub">Probabilistic demand forecast and FEFO stock projection for one facility and medicine.</p></div>
    <div class="row"><label class="sel"><span>Facility</span><select id="p-f">${S.meta.facilities.filter((x) => stocked.some((s) => s[0] === x.id)).map((x) => `<option value="${x.id}" ${x.id === f ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>
    <label class="sel"><span>Medicine</span><select id="p-m">${S.meta.medicines.filter((x) => stocked.some((s) => s[0] === f && s[1] === x.id)).map((x) => `<option value="${x.id}" ${x.id === m ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label></div></div>
  <div class="grid kpis"><div class="card kpi"><div class="l">Risk</div><div class="v">${chip(st.severity)}</div><div class="d">P(stock-out before order arrives) ${(st.risk * 100).toFixed(0)}%</div></div>
    <div class="card kpi"><div class="l">Days to stock-out</div><div class="v">${days(st.dts)}</div><div class="d">pessimistic (P90): ${days(st.dts_pess)}</div></div>
    <div class="card kpi"><div class="l">On hand / inbound</div><div class="v">${Math.round(st.on_hand).toLocaleString("en-IN")}</div><div class="d">+${Math.round(st.inbound).toLocaleString("en-IN")} in transit &middot; ${md.unit}</div></div>
    <div class="card kpi"><div class="l">Forecast demand</div><div class="v">${st.daily.toFixed(1)}/d</div><div class="d">${st.trend_pct >= 0 ? "+" : ""}${st.trend_pct.toFixed(0)}% vs last 28 days</div></div>
    <div class="card kpi"><div class="l">Supplier lead time</div><div class="v">${d.lead_time} d</div><div class="d">an order placed today arrives ${esc(date(new Date(new Date(S.meta.dataset.today).getTime() + d.lead_time * 864e5).toISOString().slice(0, 10)))}</div></div></div>
  <div class="grid cols-2">
    <div class="card"><h3>Daily demand: history and 80% forecast band</h3><div id="c1"></div></div>
    <div class="card"><h3>Projected stock (FEFO, expiry-aware)</h3><div id="c2"></div></div></div>
  <div class="grid cols-2" style="margin-top:14px">
    <div class="card"><span class="tag-ai">AI decision intelligence${ex.source === "gemini" ? " &middot; Gemini" : ""}</span><h3>Why this is happening</h3><p>${esc(ex.narrative)}</p>
      <ul class="drivers">${ex.drivers.map((x) => `<li><b>${esc(x.label)}<span class="imp ${x.impact}">${x.impact}</span></b><span class="muted">${esc(x.detail)}</span></li>`).join("")}</ul></div>
    <div class="card"><h3>Recommended actions</h3><ol>${ex.actions.map((a) => `<li style="margin-bottom:6px">${esc(a.text)}</li>`).join("")}</ol>
      ${ex.exposed.length ? `<h3 style="margin-top:14px">Other facilities exposed</h3>${ex.exposed.map((e) => `<div class="alert" data-f="${e.facility_id}" data-m="${m}" role="button" tabindex="0">${chip(e.severity)}<span>${esc(fac(e.facility_id))}</span><span class="muted">${days(e.dts)}</span></div>`).join("")}` : ""}
      <h3 style="margin-top:14px">Batches</h3><div class="scroll"><table><thead><tr><th>Batch</th><th class="num">Qty</th><th>Expires</th><th class="num">Will expire unused</th></tr></thead><tbody>
      ${d.lots.map((l) => `<tr><td>${esc(l.id)}${l.arrives_in ? ` <span class="chip neutral">in transit, +${l.arrives_in}d</span>` : ""}</td><td class="num">${Math.round(l.qty).toLocaleString("en-IN")}</td><td>${esc(date(l.expiry_date))} (${l.expires_in} d)</td><td class="num">${l.waste ? `<b style="color:var(--high)">${l.waste.toLocaleString("en-IN")}</b>` : "–"}</td></tr>`).join("")}</tbody></table></div>
      <p class="muted" style="margin-top:8px">Model: damped-trend Holt + weekday index, change-point guard. Weekly accuracy ${d.model.accuracy == null ? "n/a" : Math.round(d.model.accuracy * 100) + "%"}.</p></div></div>`;
  const hl = d.history.dates.length, labels = [...d.history.dates, ...d.forecast.dates];
  const pad = (a, front) => (front ? [...Array(hl).fill(null), ...a] : [...a, ...Array(d.forecast.dates.length).fill(null)]);
  lineChart($("#c1"), { labels, unit: ` ${md.unit}`, series: [
    { name: "Actual daily use", color: "var(--s1)", values: pad(d.history.values, false) },
    { name: "Forecast", color: "var(--s2)", values: pad(d.forecast.mean, true), band: [pad(d.forecast.lo, true).map((v) => v ?? 0), pad(d.forecast.hi, true).map((v) => v ?? 0)] }], vlines: [{ i: hl, label: "today" }] });
  const nf = d.stock.dates.length;
  lineChart($("#c2"), { labels: d.stock.dates, unit: ` ${md.unit}`, zeroLine: true, series: [
    { name: "Expected", color: "var(--s1)", values: d.stock.expected },
    { name: "Pessimistic (P90 demand)", color: "var(--s1)", dash: true, values: d.stock.pessimistic },
    { name: "After redistribution plan", color: "var(--s3)", values: d.stock.after_plan }], vlines: d.lead_time < nf ? [{ i: d.lead_time, label: "earliest standard order" }] : [] });
  const nav = () => { S.pair = { f: $("#p-f").value, m: $("#p-m").value }; forecast(); };
  $("#p-f").addEventListener("change", () => { const ok = stocked.find((s) => s[0] === $("#p-f").value && s[1] === S.pair.m); S.pair = { f: $("#p-f").value, m: ok ? S.pair.m : stocked.find((s) => s[0] === $("#p-f").value)[1] }; forecast(); });
  $("#p-m").addEventListener("change", nav);
  view.querySelectorAll(".alert[data-f]").forEach((el) => el.addEventListener("click", () => openPair(el.dataset.f, el.dataset.m)));
}

// ------------------------------------------------------------------ expiry
const ACT = { redistribute: ["Redistribute", "low"], fefo: ["Dispense FEFO", "low"], return: ["Return / pause reorders", "medium"], escalate: ["Escalate now", "critical"] };
async function expiry() {
  const e = await api("/api/expiry"), s = e.summary;
  view.innerHTML = `<h2>Medicine expiry intelligence</h2><p class="sub">Batches are simulated forward with first-expiry-first-out dispensing, so only stock that will <em>really</em> expire is flagged.</p>
  <div class="grid kpis"><div class="card kpi"><div class="l">Units projected to expire</div><div class="v">${s.units_at_risk.toLocaleString("en-IN")}</div><div class="d">${s.at_risk_batches} batches</div></div>
  <div class="card kpi"><div class="l">Waste value at risk</div><div class="v">${inr(s.waste_value_before)}</div><div class="d">if nothing is done</div></div>
  <div class="card kpi"><div class="l">Avoidable with transfers</div><div class="v">${inr(s.avoided_value)}</div><div class="d">${inr(s.waste_value_after)} remains</div></div></div>
  <div class="card scroll"><table><thead><tr><th>Facility</th><th>Medicine</th><th>Batch</th><th>Expires</th><th class="num">Qty</th><th class="num">Will expire</th><th class="num">Value</th><th>Recommended action</th></tr></thead><tbody>
  ${e.rows.length ? e.rows.map((r) => `<tr><td>${esc(fac(r.facility_id))}</td><td>${esc(med(r.medicine_id).name)}</td><td>${esc(r.lot_id)}</td><td>${esc(date(r.expiry_date))}<br><span class="muted">${r.days_left} days</span></td>
  <td class="num">${Math.round(r.qty).toLocaleString("en-IN")}</td><td class="num">${r.waste_units ? `<b>${r.waste_units.toLocaleString("en-IN")}</b>${r.waste_after_units !== r.waste_units ? `<br><span class="muted">→ ${r.waste_after_units.toLocaleString("en-IN")} after plan</span>` : ""}` : "–"}</td><td class="num">${r.waste_value ? inr(r.waste_value) : "–"}</td>
  <td><span class="chip sev-${ACT[r.action][1]}">${ACT[r.action][0]}</span><br><span class="muted">${esc(r.recommendation)}</span></td></tr>`).join("") : `<tr><td colspan="8" class="empty">No batches near expiry.</td></tr>`}</tbody></table></div>`;
}

// ------------------------------------------------------------------ redistribution
async function redistribution() {
  const [r, o] = await Promise.all([api("/api/redistribution"), api("/api/overview")]);
  const worst = {}; const rank = ["critical", "high", "medium", "low"];
  for (const [f, ms] of Object.entries(o.heatmap.cells)) worst[f] = Object.values(ms).map((c) => c.sev).sort((a, b) => rank.indexOf(a) - rank.indexOf(b))[0];
  const who = store.get("approver");
  view.innerHTML = `<h2>Smart resource redistribution</h2><p class="sub">Min-cost flow matches surplus and near-expiry stock to predicted shortages under distance, cold-chain, shelf-life and safe-cover constraints. Nothing moves until an authorised person approves.</p>
  <div class="card" style="margin-bottom:14px"><div id="map"></div></div>
  <div class="row between" style="margin-bottom:8px"><h3>${r.pending.length} transfer proposal${r.pending.length === 1 ? "" : "s"} awaiting approval</h3>
  <div class="row"><label class="sel"><span>Approver name</span><input type="text" id="who" value="${esc(who)}" placeholder="e.g. Dr A. Rao" maxlength="60"></label>
  <label class="sel"><span>Role</span><select id="role"><option>Pharmacist-in-charge</option><option>Medical Superintendent</option><option>District Drug Controller</option></select></label></div></div>
  <div id="props">${r.pending.length ? r.pending.map((p) => proposalCard(p)).join("") : '<div class="card empty">No transfers needed. Network stock is balanced.</div>'}</div>
  ${r.executed.length ? `<h3 style="margin-top:20px">Approved transfers</h3><div class="card scroll"><table><thead><tr><th>ID</th><th>Transfer</th><th class="num">Qty</th><th>Approved by</th></tr></thead><tbody>${r.executed.map((p) => `<tr><td>${esc(p.id)}</td><td>${esc(med(p.medicine_id).name)}: ${esc(fac(p.from_id))} → ${esc(fac(p.to_id))}</td><td class="num">${p.qty.toLocaleString("en-IN")}</td><td>${esc(p.approved_by)} (${esc(p.role)})</td></tr>`).join("")}</tbody></table></div>` : ""}
  <h3 style="margin-top:20px">Audit log</h3><div class="card">${r.log.map((l) => `<div class="row" style="padding:4px 0;border-bottom:1px solid var(--line)"><span class="muted" style="min-width:140px">${esc(new Date(l.ts).toLocaleString())}</span><span class="chip neutral">${esc(l.kind)}</span><span>${esc(l.text)}</span><span class="muted">${esc(l.actor)}</span></div>`).join("")}</div>`;
  networkMap($("#map"), { facilities: S.meta.facilities, sev: worst, proposals: r.pending, medName: (i) => med(i).name, facName: fac,
    onPick: (id) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "center" }) });
  $("#who").addEventListener("input", (e) => store.set("approver", e.target.value));
  view.querySelectorAll("[data-decide]").forEach((b) => b.addEventListener("click", async () => {
    const name = $("#who").value.trim();
    if (name.length < 2) { $("#who").focus(); return toast("Enter the approver's name first."); }
    b.disabled = true;
    try {
      await api(`/api/proposals/${b.dataset.id}/${b.dataset.decide}`, { approver: name, role: $("#role").value, plan_version: r.version });
      toast(b.dataset.decide === "approve" ? `${b.dataset.id} approved: inventory updated, risks re-computed.` : `${b.dataset.id} rejected. The AI will look for alternatives.`);
    } catch (e) { toast(e.status === 409 ? "Plan changed since loaded: refreshed." : e.message); }
    redistribution();
  }));
}
function proposalCard(p) {
  const m = med(p.medicine_id);
  return `<div class="card prop" id="${p.id}"><h3>${p.id} ${chip(p.severity)} <span class="chip neutral">${esc(m.name)}</span></h3>
  <div class="flow"><span>${esc(fac(p.from_id))}</span><span class="arrow">→</span><span>${esc(fac(p.to_id))}</span><span class="muted">&middot; ${p.qty.toLocaleString("en-IN")} ${esc(m.unit)} &middot; ${p.km.toFixed(0)} km &middot; ~${p.eta_days.toFixed(1)} d</span></div>
  <p>${esc(p.rationale)}</p>
  <div class="impact"><div><b>${days(p.receiver_dts_before)} → ${days(p.receiver_dts_after)}</b><span>receiver days to stock-out</span></div>
  <div><b>${Math.min(100, Math.round((p.qty / p.receiver_need) * 100))}%</b><span>of receiver's need covered</span></div>
  <div><b>${p.donor_waste_avoided >= 1 ? Math.round(p.donor_waste_avoided).toLocaleString("en-IN") : "0"}</b><span>expiring units saved (${inr(p.waste_value_avoided)})</span></div>
  <div><b>${inr(p.value)}</b><span>stock value moved (not bought)</span></div></div>
  <ul class="checks">${p.checks.map((c) => `<li><span class="${c.passed ? "ok" : "bad"}">${c.passed ? "✓" : "✗"}</span> <b>${esc(c.name)}</b> <span class="muted">${esc(c.detail)}</span></li>`).join("")}</ul>
  <details><summary class="muted">Batches (${p.lots.length})</summary><table><tbody>${p.lots.map((l) => `<tr><td>${esc(l.lot_id)}</td><td class="num">${Math.round(l.qty).toLocaleString("en-IN")}</td><td>expires ${esc(date(l.expiry_date))}</td><td class="muted">${l.life_on_arrival} d left on arrival</td></tr>`).join("")}</tbody></table></details>
  <div class="decide"><button class="btn" data-decide="approve" data-id="${p.id}">Approve transfer</button><button class="btn danger" data-decide="reject" data-id="${p.id}">Reject</button><span class="muted">Generates a transfer order for ${esc(fac(p.from_id))} to dispatch.</span></div></div>`;
}

// ------------------------------------------------------------------ procurement
async function procurement() {
  const p = await api("/api/procurement"), s = p.summary;
  view.innerHTML = `<h2>Intelligent procurement planning</h2><p class="sub">Calculated after redistribution, on expiry-adjusted net inventory. Reorder point s = demand over lead time + z·σ; order-up-to S covers lead time + ${7}-day review. Needs are pooled per medicine and rounded to the supplier MOQ.</p>
  <div class="grid kpis"><div class="card kpi"><div class="l">Purchase orders</div><div class="v">${s.orders}</div><div class="d">${s.lines} facility lines</div></div>
  <div class="card kpi"><div class="l">Total spend</div><div class="v">${inr(s.total_cost)}</div><div class="d">after reusing network stock</div></div>
  <div class="card kpi"><div class="l">Need expedited supply</div><div class="v">${s.expedite}</div><div class="d">stock-out before lead time</div></div></div>
  ${p.orders.length ? p.orders.map((o) => `<div class="card" style="margin-bottom:14px"><div class="row between"><h3>${esc(med(o.medicine_id).name)} ${chip(o.priority)} ${o.expedite ? '<span class="chip sev-critical">Expedite</span>' : ""}</h3><b>${inr(o.cost)}</b></div>
  <p class="muted">Pooled need ${o.need.toLocaleString("en-IN")} → order ${o.po_qty.toLocaleString("en-IN")} (MOQ ${o.moq.toLocaleString("en-IN")}) &middot; lead time ${o.lead_time} d &middot; expected delivery ${esc(date(o.eta_date))}</p>
  <div class="scroll"><table><thead><tr><th>Facility</th><th>Status</th><th class="num">Net position</th><th class="num">Reorder pt</th><th class="num">Order-up-to</th><th class="num">Allocate</th><th>Order by</th></tr></thead><tbody>${o.lines.map((l) => `<tr><td>${esc(fac(l.facility_id))}</td><td>${l.status === "order_now" ? '<span class="chip sev-high">Order now</span>' : '<span class="chip neutral">Plan</span>'}${l.shortfall_days ? `<br><span class="muted">${l.shortfall_days} d gap even if ordered today</span>` : ""}</td><td class="num">${l.net_position.toLocaleString("en-IN")}</td><td class="num">${l.reorder_point.toLocaleString("en-IN")}</td><td class="num">${l.order_up_to.toLocaleString("en-IN")}</td><td class="num"><b>${l.alloc_qty.toLocaleString("en-IN")}</b></td><td>${esc(date(l.order_by_date))}</td></tr>`).join("")}</tbody></table></div></div>`).join("") : '<div class="card empty">No purchases needed in the next 7 days.</div>'}`;
}

// ------------------------------------------------------------------ analyst
const PROMPTS = ["What is at risk right now?", "Which batches will expire?", "Which transfers should I approve?", "What should I order?"];
async function analyst() {
  const r = await api("/api/risks?severity=critical");
  const top = r.slice(0, 4);
  view.innerHTML = `<h2>AI analyst</h2><p class="sub">Ask in plain language. Answers are built from the verified numbers on this dashboard${S.meta.llm ? " and phrased by Gemini" : ""}.</p>
  <div class="grid cols-2"><div class="card"><div class="suggest">${PROMPTS.map((p) => `<button>${esc(p)}</button>`).join("")}</div><div class="chat" id="chat" aria-live="polite">${S.chat.map(msg).join("") || '<div class="muted">Try a suggestion above, or ask e.g. “Which facilities will run out of insulin?”</div>'}</div>
  <form id="askf" class="row"><input type="search" id="q" style="flex:1" placeholder="Ask about shortages, expiry, transfers, orders..." maxlength="400" aria-label="Question"><button class="btn">Ask</button></form></div>
  <div class="card"><h3>Critical risks explained</h3>${top.length ? top.map((a) => `<details class="ex" data-f="${a.facility_id}" data-m="${a.medicine_id}"><summary>${chip(a.severity)} ${esc(med(a.medicine_id).name)} at ${esc(fac(a.facility_id))}</summary><div class="body muted">Loading…</div></details>`).join("") : '<div class="empty">No critical risks.</div>'}</div></div>`;
  const send = async (q) => {
    S.chat.push({ r: "u", t: q }); $("#chat").innerHTML = S.chat.map(msg).join(""); $("#q").value = "";
    try { const a = await api("/api/ask", { question: q }); S.chat.push({ r: "a", t: a.answer }); } catch (e) { S.chat.push({ r: "a", t: "Sorry: " + e.message }); }
    $("#chat").innerHTML = S.chat.map(msg).join(""); $("#chat").scrollTop = 1e6;
  };
  view.querySelectorAll(".suggest button").forEach((b) => b.addEventListener("click", () => send(b.textContent)));
  $("#askf").addEventListener("submit", (e) => { e.preventDefault(); const q = $("#q").value.trim(); if (q.length >= 3) send(q); });
  view.querySelectorAll("details.ex").forEach((d) => d.addEventListener("toggle", async () => {
    if (!d.open || d.dataset.done) return; d.dataset.done = 1;
    const ex = await api(`/api/explain?facility=${d.dataset.f}&medicine=${d.dataset.m}`);
    d.querySelector(".body").innerHTML = `<p style="color:var(--text)">${esc(ex.narrative)}</p><ol>${ex.actions.map((a) => `<li>${esc(a.text)}</li>`).join("")}</ol>`;
  }));
}
const msg = (m) => `<div class="msg ${m.r}">${esc(m.t)}</div>`;

// ------------------------------------------------------------------ boot
async function boot() {
  S.meta = await api("/api/meta");
  const ds = $("#dataset");
  ds.innerHTML = S.meta.datasets.map((d) => `<option value="${d.id}" ${d.id === S.meta.dataset.id ? "selected" : ""}>${esc(d.label)}</option>`).join("");
  ds.addEventListener("change", async () => { await api("/api/dataset", { name: ds.value }); S.pair = null; await refreshMeta(); go(S.tab); });
  $("#btn-reset").addEventListener("click", async () => { await api("/api/reset", {}); S.pair = null; S.chat = []; await refreshMeta(); toast("Simulation reset."); go(S.tab); });
  document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => go(b.dataset.tab)));
  setupSurge();
  go(location.hash.slice(1) in { overview, forecast, expiry, redistribution, procurement, analyst } ? location.hash.slice(1) : "overview");
}
async function refreshMeta() { S.meta = await api("/api/meta"); setupSurge(); }
function setupSurge() {
  const dlg = $("#dlg-surge"), md = $("#s-med"), fc = $("#s-fac");
  md.innerHTML = S.meta.medicines.map((m) => `<option value="${m.id}">${esc(m.name)}</option>`).join("");
  fc.innerHTML = `<option value="">All facilities</option>` + S.meta.facilities.map((f) => `<option value="${f.id}">${esc(f.name)}</option>`).join("");
  if (!setupSurge.done) {
    setupSurge.done = true;
    $("#btn-surge").addEventListener("click", () => dlg.showModal());
    $("#s-cancel").addEventListener("click", () => dlg.close());
    $("#s-mult").addEventListener("input", (e) => ($("#s-mult-o").textContent = e.target.value + "x"));
    $("#s-days").addEventListener("input", (e) => ($("#s-days-o").textContent = e.target.value + " days"));
    $("#form-surge").addEventListener("submit", async (e) => {
      e.preventDefault(); dlg.close();
      await api("/api/scenario/surge", { medicine_id: md.value, facility_id: fc.value || null, multiplier: +$("#s-mult").value, days: +$("#s-days").value });
      toast("Outbreak simulated. Forecasts and plan recomputed."); go(S.tab);
    });
  }
}
boot().catch((e) => (view.innerHTML = `<div class="card empty">Could not load: ${esc(e.message)}</div>`));
