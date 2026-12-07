# MedPulse AI - Medicine Supply Intelligence

> Prevent essential-medicine stock-outs **before** they happen: predict shortages, cut expiry waste, redistribute stock between facilities, and plan procurement - with explainable AI and a human approval step.

Built for the *Last-Mile Healthcare Crisis* challenge. Runs entirely on simulated, seeded data (no PHI).

## What it does (maps 1:1 to the five core features)

| # | Core feature | How it works | Where |
|---|---|---|---|
| 1 | **Predictive stock-out intelligence** | Weekday-seasonal, damped-trend Holt forecaster with a change-point guard (catches outbreaks within days), probabilistic uncertainty that widens with horizon, FEFO inventory simulation -> expected and P90 *days-to-stock-out* and P(stock-out before a standard order can arrive). Honest 28-day hold-out accuracy shown. | `app/forecast.py`, `app/inventory.py`, `app/analysis.py` |
| 2 | **Medicine expiry intelligence** | Simulates dispensing batch-by-batch (first-expiry-first-out) so only stock that will *really* expire is flagged, values it, and recommends redistribute / dispense-first / return / escalate. | `app/expiry.py` |
| 3 | **Smart resource redistribution** | Donors = surplus above safe-keep level **or** units that would expire; receivers = predicted shortages. Hard constraints: distance, cold chain, faster than emergency procurement, shelf life on arrival. A **min-cost max-flow** solver allocates scarce stock to the most urgent sites; each pick is then **verified by re-simulating donor and receiver** (binary search for the largest safe quantity). | `app/redistribution.py` |
| 4 | **Intelligent procurement** | (s, S) policy on expiry-adjusted net inventory (after planned transfers), service level by criticality, supplier lead times, needs pooled per medicine and rounded to MOQ, expedite flags. | `app/procurement.py` |
| 5 | **AI decision intelligence** | Explains *why* (drivers with impact levels), *who* is affected, *what* to do first; natural-language analyst chat; optional Gemini phrasing from verified numbers only. | `app/insights.py`, `app/llm.py` |

**Human in the loop:** transfers are *proposals*. An authorised approver approves/rejects (name + role recorded in an audit log); approval moves stock in-transit and instantly re-computes every risk. A stale-plan guard (HTTP 409) prevents approving something that has changed.

## Try it (2 minutes)
1. **Overview** - AI briefing, KPIs, risk heatmap (toggle *Today* / *After plan*).
2. Switch **Dataset** to *Problem-statement example*: the exact A/B/C x X/Y/Z table from the brief. Facility A runs out of Medicine X in ~3-4 days; Facility B's surplus (part of which would expire) is proposed as a transfer.
3. **Redistribution** - review the checks, then **Approve**. Watch risk fall.
4. **Simulate outbreak** (top right) - inject a demand surge; forecasts and the plan update live.
5. **AI analyst** - ask "What is at risk right now?" or "Which batches will expire?".

## Run locally
```bash
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8080      # http://localhost:8080  (API docs: /docs)
pip install -r requirements-dev.txt && pytest -q && ruff check app tests
```

## Deploy to Google Cloud Run
```bash
./deploy.sh <your-gcp-project-id> asia-south1
```
Uses `gcloud run deploy --source .` (Dockerfile included). `--max-instances 1` keeps the demo's in-memory approval state consistent. Optional: set `GEMINI_API_KEY` (and `GEMINI_MODEL`) to have Gemini phrase explanations; everything works without it.

## Architecture
```
data.py (seeded simulation) -> forecast.py (probabilistic demand) -> inventory.py (FEFO sim)
   -> analysis.py (risk per facility x medicine) -> redistribution.py (min-cost flow + verification)
   -> procurement.py ((s,S), MOQ pooling) + expiry.py -> snapshot.py (cached, versioned)
   -> insights.py / llm.py (explain + chat) -> main.py (FastAPI REST) -> static/ (dashboard)
```
Efficiency: the whole 88-series network re-plans in ~0.1 s; the snapshot is cached and only rebuilt after a state change.

## Key design decisions
- **Explainable by construction**: every number on screen traces to a forecast, a simulation or a stated rule - no black box deciding medicine movement.
- **Verify, don't trust**: the optimiser proposes, a simulator checks (donor keeps safe cover, receiver consumes before expiry).
- **Uncertainty-aware**: severity uses P(stock-out before replenishment can arrive), not just a point estimate.
- **Safe defaults**: transfers need approval; rate-limited writes; CSP and security headers; non-root container; no PHI.

## Limitations / next steps
Simulated data; demo state is in-memory (swap `AppState` for Firestore/Cloud SQL for multi-instance); approver identity is self-declared (use IAP/SSO in production); connect real HMIS/e-Aushadhi/LMIS feeds; add route optimisation for multi-stop trips.
