# DriftGate Architecture

> **Design Thesis:** *The LLM proposes; deterministic code disposes.* Models never execute arbitrary code and are never trusted on production paths. Every candidate patch is declarative data (`driftgate.map/1`), verified against real failed payloads and golden history inside an isolated subprocess before touching production traffic.

---

## 1. Component Topology

```mermaid
flowchart LR
    UP["Vendor Simulator (PayFlow) / Producers"] -->|"POST /i/workspace/source (HMAC)"| GW["Ingress API (FastAPI)"]
    GW -->|"Persist raw bytes + dedup + notify"| PG[("PostgreSQL 16")]
    PG -->|"FOR UPDATE SKIP LOCKED + 30s lease"| PW["Pipeline Workers"]
    PW -->|"Signed X-DriftGate-* delivery"| CONS["Downstream Consumer Ledger"]
    PW -->|"Contract / Canonical / Invariant / 422 fail"| SENT["Sentinel (Single-Flight Detector)"]
    SENT -->|"Open heal_case + debounce"| HW["Healing Engine Worker"]
    HW -->|"1. Cartographer (0 LLM)"| CARTO["Hungarian + KS Heuristic Matcher"]
    CARTO -->|"Unresolved fields only"| LLM["Resilient LLM Author (Observed Enum Schema)"]
    CARTO -->|"All resolved"| SBX["Verifier Sandbox (V1-V11)"]
    LLM -->|"Constrained MappingPatch"| SBX
    SBX -->|"Fail < 3 attempts"| LLM
    SBX -->|"Pass -> Risk Tier R0-R4"| REL["Release & Atomic Drain"]
    REL -->|"Async PR"| OB["Outbox Worker -> GitHub"]
    PG -->|"LISTEN/NOTIFY SSE"| UI["React SPA (Caddy Single Origin)"]
```

---

## 2. Two Deliberately Separated Paths

1. **Request Path (Deterministic, Zero LLM):**
   - Resolve `workspace` + `source` → stream-read raw body (`1 MB` cap) → verify exact-byte HMAC (`±300s` window) → extract `dedup_key` (event ID or `sha256(raw_body)`) → `INSERT ... ON CONFLICT DO NOTHING` + `pg_notify('dg_events')` → return `200` with `X-DriftGate-Event-Id`.
   - Poison/unauthenticated traffic stops at the edge (`edge_rejections`) and never triggers healing.
2. **Pipeline & Heal Path (Asynchronous, Crash-Resumable):**
   - `worker-pipeline` claims leased batches (`FOR UPDATE SKIP LOCKED`, `30s` lease, `10s` crash reaper), checks per-key ordering (`held`), parses with `Decimal`, evaluates declarative `driftgate.map/1` DSL, validates canonical Pydantic (`StrictInt` for money) + declarative invariants (`temporal_window`, `line_items_sum`), and delivers with `X-DriftGate-Signature`, `Idempotency-Key`, circuit breaker, and exponential backoff (`429`/`5xx`).
   - Only structural/canonical/semantic/422-rejection failures open a single-flight `heal_cases` row (`heal_one_open_per_stream` partial unique index). Every state transition is persisted in `heal_steps`.

---

## 3. Verification Gates (`V1–V11`) & Risk Tiers (`R0–R4`)

| Gate | Kind | What It Asserts |
| :--- | :--- | :--- |
| `V1` | Hard | 100% of quarantined payloads in case map cleanly |
| `V2` | Hard | 100% of outputs validate against canonical Pydantic / JSON Schema |
| `V3` | Hard | Cross-field invariants (`line_items_sum`) & `temporal_window` pass |
| `V4` | Hard | Golden corpus (`v1` history) produces byte-identical canonical JSON |
| `V5` | Hard | Non-degeneracy: no literal defaults on required fields, unique IDs |
| `V6` | Hard | Provenance: every path exists in payloads; no unapproved shared source paths |
| `V7` | Soft | Profile conformance (KS + median ratio); warning raises risk to `R3` |
| `V8` | Hard | Determinism: double evaluation yields identical output hash |
| `V9` | Hard | Sandbox wall-clock time and mapping byte size within limits |
| `V10` | Soft | Source-key coverage ratio; flags unconsumed source leaves |
| `V11` | Hard | Deterministically rendered Python adapter matches DSL output byte-for-byte |

- **Autonomy Levels:** `L0` observe only · `L1` human approval required (demo default) · `L2` auto `R0–R1` · `L3` auto `R0–R2` with canary (`R3` and `R4` **never** auto-activate).
