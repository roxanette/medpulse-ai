"""Core behavioural tests. Run: pytest -q"""

import pytest
from fastapi.testclient import TestClient

from app import data
from app.config import PARAMS as P
from app.forecast import fit
from app.inventory import simulate
from app.main import app, state
from app.redistribution import MinCostFlow, haversine_km, logistics
from app.snapshot import build_snapshot


def _snap(name):
    ds = data.build(name)
    fcs = {k: fit(ds.history[k], ds.start_dow) for k in ds.series}
    return ds, fcs, build_snapshot(ds, fcs, set(), 1)


# ------------------------------------------------------------------ simulation
def test_fefo_consumes_earliest_expiry_first_and_reports_waste():
    # lot0 expires day 5 (100 units), lot1 day 100 (100 units); demand 10/day
    sim = simulate([(100, 5, 0), (100, 100, 0)], [10] * 30)
    assert sim.waste == {0: 50}              # 5 days * 10 consumed from lot0, rest expires
    assert sim.stockout_day == pytest.approx(15)   # 150 usable units at 10/day


def test_stockout_day_is_fractional_and_inbound_respected():
    sim = simulate([(25, 100, 0)], [10] * 10)
    assert sim.stockout_day == pytest.approx(2.5)
    sim2 = simulate([(25, 100, 0), (100, 100, 4)], [10] * 10)
    assert sim2.stockout_day == pytest.approx(2.5)  # arrives too late to prevent first gap
    assert sim2.unmet == pytest.approx(15)


# ------------------------------------------------------------------ forecast
def test_forecast_tracks_level_and_detects_surge():
    y = [10.0] * 90
    fc = fit(y, 0)
    assert fc.cum_mean(7) / 7 == pytest.approx(10, rel=0.05)
    y2 = y + [30.0] * 8
    assert fit(y2, 0).cum_mean(7) / 7 > 22      # change-point guard reacts within a week


def test_forecast_uncertainty_grows_with_horizon():
    fc = fit([5.0, 7.0, 4.0, 6.0] * 30, 0)
    assert fc.cum_sd(14) > fc.cum_sd(7) > fc.cum_sd(1) > 0


# ------------------------------------------------------------------ challenge example
def test_example_matches_brief():
    ds, fcs, snap = _snap("example")
    inv = {(f, m): sum(lot.qty for lot in ds.lots[(f, m)]) for f, m in ds.series}
    assert inv[("A", "X")] == 5 and inv[("B", "X")] == 100 and inv[("C", "X")] == 20
    assert inv[("A", "Y")] == 80 and inv[("B", "Y")] == 10 and inv[("C", "Y")] == 15
    assert inv[("A", "Z")] == 20 and inv[("B", "Z")] == 15 and inv[("C", "Z")] == 120
    a = snap.before[("A", "X")]
    assert a.severity == "critical" and 2.5 < a.dts < 5.5           # "may run out in four days"
    assert snap.before[("B", "X")].waste_units > 0                  # B's stock partly expires
    t = next(p for p in snap.proposals if p.medicine_id == "X" and p.to_id == "A" and p.from_id == "B")
    assert t.donor_waste_avoided > 0 and t.receiver_dts_after > 14
    assert snap.kpis["critical_after"] < snap.kpis["critical"]


# ------------------------------------------------------------------ constraints
def test_every_proposal_respects_constraints():
    ds, fcs, snap = _snap("network")
    assert snap.proposals
    for p in snap.proposals:
        med = ds.medicines[p.medicine_id]
        a, b = ds.facilities[p.from_id], ds.facilities[p.to_id]
        km, _, eta = logistics(ds, p.from_id, p.to_id)
        assert p.from_id != p.to_id and p.qty > 0
        assert km <= P.max_transfer_km and eta < med.lead_time
        if med.cold_chain:
            assert a.cold_chain and b.cold_chain
        assert all(x["life_on_arrival"] >= P.min_shelf_after_arrival for x in p.lots)
        assert all(c["passed"] for c in p.checks)
        assert sum(x["qty"] for x in p.lots) == p.qty


def test_plan_never_creates_stock_or_pushes_donor_into_shortage():
    ds, fcs, snap = _snap("network")
    for mid in ds.medicines:
        tot_b = sum(lot.qty for k in ds.series if k[1] == mid for lot in ds.lots[k])
        tot_a = sum(lot.qty for k in ds.series if k[1] == mid for lot in snap.work_lots[k])
        assert tot_a == pytest.approx(tot_b)        # transfers conserve stock (in transit counted)
    donors = {(p.from_id, p.medicine_id) for p in snap.proposals}
    for k in donors:
        s = snap.after[k]
        assert s.dts is None or s.dts >= ds.medicines[k[1]].lead_time + P.donor_floor_extra_days


def test_min_cost_flow_prefers_cheaper_edge_and_respects_caps():
    g = MinCostFlow(4)
    g.add(0, 1, 10, 0)
    e_cheap = g.add(1, 2, 6, 1)
    e_dear = g.add(1, 2, 6, 5)
    g.add(2, 3, 8, 0)
    assert g.run(0, 3) == 8
    assert g.flow_on(e_cheap) == 6 and g.flow_on(e_dear) == 2


def test_haversine_sanity():
    assert haversine_km(0, 0, 0, 1) == pytest.approx(111.19, rel=0.01)


def test_procurement_rounds_to_moq_and_nets_out_transfers():
    ds, fcs, snap = _snap("network")
    for o in snap.procurement["orders"]:
        assert o["po_qty"] % o["moq"] == 0 and o["po_qty"] >= o["need"]
        assert sum(lot["alloc_qty"] for lot in o["lines"]) == o["po_qty"]
    atr = next(o for o in snap.procurement["orders"] if o["medicine_id"] == "ATR")
    assert atr["expedite"]                           # network-wide shortage cannot be solved by transfers


# ------------------------------------------------------------------ API
@pytest.fixture()
def client():
    state.load("network")
    return TestClient(app)


def test_api_overview_and_series(client):
    o = client.get("/api/overview").json()
    assert o["kpis"]["critical"] >= 1 and o["alerts"]
    a = o["alerts"][0]
    s = client.get("/api/series", params={"facility": a["facility_id"], "medicine": a["medicine_id"]}).json()
    assert len(s["forecast"]["mean"]) == 35 and len(s["history"]["values"]) == 56
    assert client.get("/api/series", params={"facility": "NOPE", "medicine": "X"}).status_code == 404


def test_approval_workflow_updates_inventory_and_blocks_stale_plan(client):
    r = client.get("/api/redistribution").json()
    p, v = r["pending"][0], r["version"]
    assert client.post(f"/api/proposals/{p['id']}/approve", json={"approver": "A"}).status_code == 422
    assert client.post(f"/api/proposals/{p['id']}/approve", json={"approver": "Dr Rao", "plan_version": v + 9}).status_code == 409
    ok = client.post(f"/api/proposals/{p['id']}/approve", json={"approver": "Dr Rao", "plan_version": v})
    assert ok.status_code == 200
    r2 = client.get("/api/redistribution").json()
    assert r2["executed"][0]["id"] == p["id"] and r2["log"][0]["kind"] == "approved"
    st = client.get("/api/series", params={"facility": p["to_id"], "medicine": p["medicine_id"]}).json()
    assert st["state"]["inbound"] > 0                # approved stock is now in transit


def test_reject_excludes_pair_and_surge_changes_forecast(client):
    r = client.get("/api/redistribution").json()
    p = r["pending"][0]
    client.post(f"/api/proposals/{p['id']}/reject", json={"approver": "Dr Rao"})
    ids = [x["id"] for x in client.get("/api/redistribution").json()["pending"]]
    assert p["id"] not in ids
    before = client.get("/api/series", params={"facility": "SAT", "medicine": "PCM"}).json()["state"]["daily"]
    client.post("/api/scenario/surge", json={"medicine_id": "PCM", "multiplier": 3, "days": 7})
    after = client.get("/api/series", params={"facility": "SAT", "medicine": "PCM"}).json()["state"]["daily"]
    assert after > before * 1.5


def test_ask_and_security_headers(client):
    r = client.post("/api/ask", json={"question": "what is at risk for insulin?"})
    assert r.status_code == 200 and "Insulin" in r.json()["answer"]
    assert client.post("/api/ask", json={"question": "x"}).status_code == 422
    assert client.get("/").headers["x-content-type-options"] == "nosniff"
