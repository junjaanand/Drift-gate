# DriftGate — 3-Minute Demo Video Storyboard (`1080p`, Captioned)

> **Devpost Target:** 2–4 minutes (recommended ~3:00), Public or Unlisted on YouTube/Vimeo. Show the live deployed system running in a browser—no slide decks.

| Time | On-Screen Shot | Narration Beat |
| :--- | :--- | :--- |
| **0:00–0:15** | Open **Judge Guide / Live Flow** showing steady `v1` baseline | *"Third-party vendors silently rename fields, nest objects, or switch units—breaking webhooks at 2 AM. DriftGate sits in front of your app to close that loop autonomously."* |
| **0:15–0:40** | Click **`Emit 3x Healthy v1`**. Watch **Conservation Ledger** & **Revenue KPI** climb (`emitted = delivered = consumer_applied`). | *"Valid payloads flow straight through via raw-byte HMAC persistence with zero LLM cost. Notice the Conservation Ledger proves zero lost and zero duplicated events."* |
| **0:40–1:10** | Click **`Ship Vendor v2 (S1 Drift)`**. Quarantined counter climbs; vendor still gets `200`. | *"Now the vendor ships a breaking `v2` payload—renaming `amount` to `amount_total` and nesting `customer.id` and `charge.id`. Ingress still returns `200`, so the vendor never disables our webhook, while events quarantine safely."* |
| **1:10–1:50** | Open **Heal Cases** tab. Show state stepper, drift diff, Cartographer evidence (`0` LLM), `V1–V11` verification pills, `R1`, and click **`Approve & Activate`**. | *"Cartographer solves structural renames deterministically with zero LLM calls. Our isolated sandbox verifies 100% of quarantined traffic, golden `v1` history, and rendered Python equivalence before we click Approve."* |
| **1:50–2:15** | Show **Ordered Drain** finishing and **Live Flow** converging (`emitted = delivered = consumer_applied` + exact revenue total). | *"Activation and drain happen inside one atomic Postgres transaction, replaying held and quarantined events in order to the signed downstream ledger."* |
| **2:15–2:35** | Switch to **Chaos Console**, trigger **`S3: Silent Unit Shift`**, show invariant failing closed (`amount_cents != line_items sum`). | *"What schema validation misses—switching cents to whole dollars—our cross-field invariants catch on the very first event."* |
| **2:35–2:55** | Toggle **`LLM: OFF`** (or show `S2`/`Custom Lab`), then open **Proof** tab showing `make eval` & `9/9` verifier mutants caught. | *"With LLM switched off, structural drifts still heal deterministically; every metric on the Proof tab comes directly from our committed `make eval` harness."* |
| **2:55–3:00** | Show live URL & public GitHub repo link. | *"Try DriftGate in an incognito tab—no sign-up needed."* |
