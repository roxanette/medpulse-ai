🚑 What if a hospital never ran out of essential medicine - because the AI saw it coming?

For the #Hack2Skill Last-Mile Healthcare Crisis challenge I built **MedPulse AI**: a medicine supply intelligence platform that predicts stock-outs *before* they happen.

The insight: the medicine often exists - just sitting unused (and soon expiring) in a facility 60 km away. The problem is visibility and coordination.

What it does:
📉 Predicts days-to-stock-out per facility & medicine (probabilistic forecast + expiry-aware simulation)
⏳ Flags batches that will *actually* expire - and puts a rupee value on the waste
🔄 Matches surplus/near-expiry stock to predicted shortages with a min-cost-flow optimiser, checked against distance, cold-chain, shelf-life and donor-safety constraints
🛒 Plans procurement on what's left after redistribution (MOQ-pooled, lead-time aware)
🧠 Explains every alert in plain language - and a human approves every transfer

In the demo network, redistribution alone cut critical risks from 6 → 1 and avoided ~₹22k of expiry waste, with zero extra purchasing.

Built with Python + FastAPI, deployed on Google Cloud Run. Simulated data only.

🔗 Live demo: <PASTE CLOUD RUN URL>
💻 Code: <PASTE GITHUB URL>

#HealthcareAI #SupplyChain #GoogleCloud #CloudRun #Hack2Skill #GenAI #PublicHealth
