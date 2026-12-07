// Dependency-free SVG charts with hover tooltips. Colors come from CSS variables.
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtDate = (iso) => new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short" });

/**
 * lineChart(el, {labels, series:[{name,color,values,dash,band:[lo,hi]}], vlines:[{i,label}], unit, h})
 * values may contain null (gaps). Shows a crosshair + tooltip and a legend.
 */
export function lineChart(el, { labels, series, vlines = [], unit = "", h = 260, zeroLine = false }) {
  const W = 760, H = h, m = { l: 44, r: 14, t: 12, b: 26 };
  const n = labels.length;
  let max = 0;
  for (const s of series) for (const v of [...s.values, ...(s.band ? s.band[1] : [])]) if (v != null && v > max) max = v;
  max = niceMax(max || 1);
  const x = (i) => m.l + (i / Math.max(n - 1, 1)) * (W - m.l - m.r);
  const y = (v) => H - m.b - (v / max) * (H - m.t - m.b);
  const path = (vals) => {
    let d = "", pen = false;
    vals.forEach((v, i) => { if (v == null) { pen = false; return; } d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`; pen = true; });
    return d;
  };
  let g = "";
  for (let t = 0; t <= 4; t++) {
    const v = (max / 4) * t;
    g += `<line class="gridl" x1="${m.l}" x2="${W - m.r}" y1="${y(v)}" y2="${y(v)}"/><text x="${m.l - 6}" y="${y(v) + 4}" text-anchor="end">${fmtNum(v)}</text>`;
  }
  const step = Math.max(1, Math.round(n / 7));
  for (let i = 0; i < n; i += step) g += `<text x="${x(i)}" y="${H - 6}" text-anchor="middle">${fmtDate(labels[i])}</text>`;
  let body = "";
  for (const s of series) {
    if (s.band) {
      const up = s.band[1].map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
      const dn = s.band[0].map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).reverse().join(" ");
      body += `<polygon points="${up} ${dn}" fill="${s.color}" opacity=".16"/>`;
    }
    body += `<path d="${path(s.values)}" fill="none" stroke="${s.color}" stroke-width="2" ${s.dash ? 'stroke-dasharray="6 4"' : ""} stroke-linejoin="round" stroke-linecap="round"/>`;
  }
  for (const v of vlines) body += `<line x1="${x(v.i)}" x2="${x(v.i)}" y1="${m.t}" y2="${H - m.b}" stroke="var(--muted)" stroke-dasharray="3 3"/><text x="${x(v.i) + 4}" y="${m.t + 10}" style="fill:var(--muted);font-size:11px">${esc(v.label)}</text>`;
  if (zeroLine) body += `<line x1="${m.l}" x2="${W - m.r}" y1="${y(0)}" y2="${y(0)}" stroke="var(--crit)" stroke-width="1.5"/>`;
  el.innerHTML = `<div class="chart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(series.map((s) => s.name).join(", "))} chart"><g class="axis">${g}</g>${body}<line id="xh" y1="${m.t}" y2="${H - m.b}" stroke="var(--muted)" opacity="0"/></svg><div class="tip"></div></div>
  <div class="legend">${series.map((s) => `<span><i style="background:${s.color}${s.dash ? ";opacity:.7" : ""}"></i>${esc(s.name)}</span>`).join("")}</div>`;
  const svg = el.querySelector("svg"), tip = el.querySelector(".tip"), xh = el.querySelector("#xh");
  svg.addEventListener("mousemove", (e) => {
    const r = svg.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    const i = Math.max(0, Math.min(n - 1, Math.round(((px - m.l) / (W - m.l - m.r)) * (n - 1))));
    xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("opacity", ".6");
    tip.innerHTML = `<b>${fmtDate(labels[i])}</b>` + series.map((s) => s.values[i] == null ? "" : `<div><span style="color:${s.color}">&#9632;</span> ${esc(s.name)}: <b>${fmtNum(s.values[i])}${unit}</b></div>`).join("");
    tip.style.display = "block";
    const left = (x(i) / W) * r.width;
    tip.style.left = Math.min(left + 12, r.width - tip.offsetWidth - 4) + "px"; tip.style.top = "8px";
  });
  svg.addEventListener("mouseleave", () => { tip.style.display = "none"; xh.setAttribute("opacity", "0"); });
}

function niceMax(v) { const p = 10 ** Math.floor(Math.log10(v)); const f = v / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p; }
export function fmtNum(v) { return v >= 1000 ? Math.round(v).toLocaleString("en-IN") : v >= 100 ? v.toFixed(0) : v.toFixed(v % 1 ? 1 : 0); }

/** Network map: facilities on a projected lat/lon plane, proposals as curved arrows. */
export function networkMap(el, { facilities, sev, proposals, medName, facName, onPick }) {
  const W = 760, H = 380, pad = 60;
  const lats = facilities.map((f) => f.lat), lons = facilities.map((f) => f.lon);
  const [la0, la1, lo0, lo1] = [Math.min(...lats), Math.max(...lats), Math.min(...lons), Math.max(...lons)];
  const P = (f) => [pad + ((f.lon - lo0) / Math.max(lo1 - lo0, 1e-6)) * (W - 2 * pad), H - pad - ((f.lat - la0) / Math.max(la1 - la0, 1e-6)) * (H - 2 * pad)];
  const pos = Object.fromEntries(facilities.map((f) => [f.id, P(f)]));
  const col = { critical: "var(--crit)", high: "var(--high)", medium: "var(--med)", low: "var(--low)" };
  const icon = { critical: "▲", high: "◆", medium: "●", low: "✓" };
  let s = `<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="var(--brand)"/></marker></defs>`;
  proposals.forEach((p, k) => {
    const [x1, y1] = pos[p.from_id], [x2, y2] = pos[p.to_id];
    const mx = (x1 + x2) / 2 - (y2 - y1) * 0.18 + (k % 3) * 6, my = (y1 + y2) / 2 + (x2 - x1) * 0.18;
    const w = 1.2 + Math.min(2, Math.log10(p.value + 10) / 3);
    s += `<path data-pid="${p.id}" d="M${x1},${y1} Q${mx},${my} ${x2},${y2}" fill="none" stroke="var(--brand)" stroke-width="${w}" opacity=".55" marker-end="url(#ah)" style="cursor:pointer"><title>${esc(p.id)}: ${p.qty.toLocaleString("en-IN")} ${esc(medName(p.medicine_id))}, ${esc(facName(p.from_id))} to ${esc(facName(p.to_id))}</title></path>`;
  });
  for (const f of facilities) {
    const [cx, cy] = pos[f.id], sv = sev[f.id] || "low";
    s += `<g><circle cx="${cx}" cy="${cy}" r="15" fill="var(--surface)" stroke="${col[sv]}" stroke-width="3"/><text x="${cx}" y="${cy + 4}" text-anchor="middle" style="font-size:12px;fill:${col[sv]};font-weight:700">${icon[sv]}</text>
      <text x="${cx}" y="${cy + 31}" text-anchor="middle" style="font-size:11px;fill:var(--text)">${esc(f.name)}</text><title>${esc(f.name)} - worst risk: ${sv}</title></g>`;
  }
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Facility network with proposed transfers" style="width:100%;height:auto">${s}</svg>
    <div class="legend"><span>Node: worst current risk (▲ critical ◆ high ● medium ✓ low)</span><span>Arrow: proposed transfer, width = value</span></div>`;
  el.querySelectorAll("path[data-pid]").forEach((p) => p.addEventListener("click", () => onPick(p.dataset.pid)));
}
