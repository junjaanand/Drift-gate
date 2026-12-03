# Devpost Submission Draft — DriftGate

## Project Title & Tagline
- **Title:** **DriftGate**
- **Tagline:** Self-healing API & webhook integration plane: quarantine broken payloads with zero loss, synthesize proof-carrying fixes, verify by replaying real failed traffic, and drain in order.

## Elevator Pitch
When third-party APIs or webhooks silently change schemas, DriftGate keeps your endpoints returning `200`, quarantines drifted payloads without loss, heals them deterministically first (and with a schema-constrained LLM only when needed), proves every candidate fix in an isolated subprocess against real failed payloads and golden `v1` history, ships a typed PR, and drains the backlog in order.

## What It Does
- **Zero-Loss Persist-Then-Ack Ingress:** Verifies raw-byte HMAC signatures (`±300s` window), deduplicates via `ON CONFLICT DO NOTHING`, and persists raw bytes in PostgreSQL 16 before downstream delivery.
- **Heuristic-First + Constrained Author Cascade:** `Cartographer` resolves renames, nesting, and datetime formats deterministically via Hungarian assignment + Jaro-Winkler + KS stats (**0 LLM calls**). Only ambiguous coercions/enums invoke the PII-redacted, observed-path `enum`-constrained LLM Author (with 3-iteration verifier feedback).
- **Proof-Carrying Verification (`V1–V11`) & Conservation Ledger:** Patches are pure declarative JSON (`driftgate.map/1`) verified inside an isolated child process (`V1–V11`), risk-tiered (`R0–R4`), rendered to typed Python + `pytest` PRs via an idempotent outbox, and drained atomically in entity order.

## How We Built It
- **Backend:** Python 3.11/3.12, FastAPI, SQLAlchemy 2 (async `asyncpg`), Alembic, PostgreSQL 16 (`FOR UPDATE SKIP LOCKED` + `LISTEN/NOTIFY`), Pydantic v2 (`StrictInt`), `jsonschema`, `httpx`, `structlog`, `prometheus-client`.
- **Frontend:** React 18, TypeScript (strict), Vite SPA served on a single origin behind Caddy 2 (`SSE` live updates).
- **Simulated vs. Real (Transparency):** Ingestion, PostgreSQL state machine, workers, Cartographer, verification sandbox, LLM calls, and GitHub PR outbox are real. Upstream `PayFlow` (`S1–S11`) and the `Consumer Demo Ledger` are built-in simulators clearly labeled in the UI.

## Measured Results (`make eval`)
- Reproducible evaluation (`docs/eval/results.json` & `docs/eval/results.md`, `seeds=5` per scenario):
  - **LLM Kill Switch (`off` mode):** `S1` (5/5), `S5` (5/5), `S7` (5/5), `S8` (5/5) healed **LLM-free**; `0` false positives on `S6`/`S9`; `0` regressions.
  - **Offline Author (`cassette` mode):** `S2` type change & `S4` enum rename healed `5/5` with `0` regressions; `S3` silent unit shift failed closed `5/5`.
  - **Verifier Mutation Suite (`M1–M9`):** **9 / 9** deliberately broken patch mutants caught (`V1–V11`).

## Challenges & Edge Cases Solved
1. **Silent Unit Drift (`cents -> dollars`):** Caught via `StrictInt` canonical validation + safe cross-field invariants (`line_items_sum`) + `V7` profile shift alerts.
2. **Mixed `v1` + `v2` Gradual Rollouts:** Solved natively via additive candidate `from[]` path lists and `V4` golden-corpus regression checks.
3. **Thundering Herd / Stampede:** Single-flight partial unique index (`heal_one_open_per_stream`) + debounce window collapses concurrent bursts into one heal case.
4. **Causal Ordering When Keys Drift:** Per-key ordering holds (`held`) + Cartographer provisional ordering keys prevent refunds overtaking payments even when `charge_id` nests to `charge.id`.
5. **Replayed Payload Signature Breakage:** Transformed payloads are re-signed (`X-DriftGate-Signature`) with `X-DriftGate-*` provenance headers and `Idempotency-Key`.

## What's Next (P2 Roadmap)
- Live ground-truth oracle cross-checks via vendor REST APIs, TypeScript/Zod PR template rendering, PostgreSQL RLS, and an optional human-gated code tier for complex multi-element aggregations.

## Try It
- **Live URL:** `<INSERT_YOUR_DEPLOYED_HTTPS_URL>` (opens isolated per-browser workspace in incognito; see **Judge Guide** tab)
- **Repository:** `<INSERT_PUBLIC_GITHUB_REPO_URL>`
- **Credits:** See `THIRD_PARTY.md` in repository for complete third-party libraries, models, and licenses.
