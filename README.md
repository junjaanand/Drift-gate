# DriftGate — Self-Healing API & Webhook Integration Plane

> **TL;DR:** DriftGate sits between third-party webhook vendors and your SaaS application. When an upstream vendor silently renames fields, nests objects, changes types, or alters enums, DriftGate **quarantines affected events with zero loss**, diagnoses the drift (heuristically first with **0 LLM calls**, falling back to a schema-constrained LLM Author only for ambiguous transforms), **proves the candidate patch inside an isolated subprocess sandbox (`V1–V11`) against real failed payloads and golden `v1` history**, opens a **reviewable GitHub PR with typed code & tests**, and **drains the backlog in order** to a signed downstream ledger.

**Design Thesis:** *The LLM proposes; deterministic code disposes.*

---

## 60-Second Judge Path (No Sign-Up Required)

1. Open the deployed site (isolated per-browser workspace auto-boots in incognito).
2. On **Live Flow**, click **`Emit 3x Healthy v1`** → watch events validate and apply to the Consumer Ledger (`emitted = delivered = consumer_applied`, revenue `$XX.XX`).
3. Click **`Ship Vendor v2 (S1 Drift)`** → ingress still returns `200` (preventing vendor retry storms/disabled endpoints); drifted events quarantine cleanly (`zero lost`).
4. Open **Heal Cases** → inspect the automated **Cartographer** match (**0 LLM calls**), `V1–V11` sandbox verification checks, Risk Tier (`R1`), and rendered Python adapter.
5. Click **`Approve & Activate`** → backlog drains in order; **Conservation Ledger** converges to `emitted = delivered = consumer_applied`.
6. Explore **Chaos Console** (`LLM: OFF` Kill Switch, **Custom Payload Lab**, `S2` type change, `S3` silent unit shift, `S11` burst + `429` storm) and **Proof** for committed `make eval` results.

---

## Architecture & Decisions

- [System Architecture](docs/architecture.md) — Topology, request vs. heal paths, `V1–V11` gates, `R0–R4` risk tiers
- [Architecture Decision Records (`ADR-1` to `ADR-11`)](docs/adr/README.md) — Why Postgres-only (`FOR UPDATE SKIP LOCKED` + `LISTEN/NOTIFY`), why declarative `driftgate.map/1` DSL instead of arbitrary LLM code execution, why single-origin Caddy + Vite SPA

---

## Run Locally (`Docker Compose`)

```bash
cp .env.example .env
make up
```

Then open `http://localhost` (or run `make test`, `make eval`, `make lint`).

### Sample `curl` Verification (Real Signed Ingress)

```bash
# 1. Bootstrap an isolated demo workspace
WS=$(curl -s -X POST http://localhost/api/demo/session)
WS_ID=$(echo "$WS" | python -c "import sys,json; print(json.load(sys.stdin)['workspace_id'])")

# 2. Emit a signed PayFlow webhook (or send drifted s1_rename_nest)
curl -s -X POST http://localhost:8001/control/emit \
  -H "Content-Type: application/json" \
  -d "{\"workspace_id\":\"$WS_ID\",\"scenario\":\"s1_rename_nest\"}"

# 3. Poll event status & Conservation Ledger
curl -s "http://localhost/api/overview?workspace_id=$WS_ID"
```

---

## Measured Evaluation Results (`make eval`)

Generated directly by `uv run python -m eval.run_eval --seeds 5` ([raw JSON](docs/eval/results.json) · [full report](docs/eval/results.md)):

- **Environment:** `Windows-10-10.0.26200-SP0` · Python `3.11.16` · 16 CPUs
- **Modes:** `off` = real Cartographer heuristic engine + subprocess verifier (`0` LLM calls); `cassette` = offline constrained Author fixtures for ambiguous transforms (`S2`, `S4`).

| Mode | Scenario | Healed | LLM-Free | Escalated | False Pos | Regressions | Avg ms |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `off` | `S1` (Rename + Nest) | **5/5** | **5** | 0 | 0 | 0 | 1252.8 |
| `off` | `S5` (Epoch → ISO) | **5/5** | **5** | 0 | 0 | 0 | 1162.2 |
| `off` | `S7` (30/70 Partial Rollout) | **5/5** | **5** | 0 | 0 | 0 | 1162.4 |
| `off` | `S8` (Prompt Injection) | **5/5** | **5** | 0 | 0 | 0 | 1140.2 |
| `off` | `S2` / `S3` / `S4` (Needs LLM / Unit Shift) | 0/5 | 0 | **5** | 0 | 0 | — |
| `off` | `S6` (Additive) / `S9` (Healthy) | — | — | 0 | **0** | **0** | 0.0 |
| `cassette` | `S2` (String Dollars `"12.50"`) | **5/5** | 0 | 0 | 0 | **0** | 1168.2 |
| `cassette` | `S3` (Silent Unit Shift) | 0/5 | 0 | **5** | 0 | **0** | 1124.6 |
| `cassette` | `S4` (Enum Rename `paid`) | **5/5** | 0 | 0 | 0 | **0** | 1158.8 |

- **Verifier Mutation Suite (`M1–M9`):** **9 / 9 mutants caught** (literal defaults, wrong sibling, wrong multiplier, dropped `v1` fallback, shared source path, wrong epoch scale, timeout kill, silent field drop `V10`, rendered code divergence `V11`).
- **Load Test (`k6`):** Script ready at [deploy/loadtest.js](deploy/loadtest.js) (`make loadtest` against live Compose/VPS stack).

---

## Security & Known Limitations

- **Security:** Constant-time raw-byte HMAC verification (`±300s` replay window), format-preserving PII/secret redaction before LLM prompts, observed-path `enum`-constrained Author schema, isolated child-process verification sandbox (`env={}`, POSIX `rlimits`), Fernet secrets at rest, and SSRF IP-range blocking on both `docs_url` and `destination_url`.
- **Known Limitations (Honest Scope):**
  1. Silent unit shifts without redundant cross-field totals (e.g., no `line_items`) can deliver corrupt events before the rolling profile shift monitor triggers; DriftGate bounds blast radius and flags affected event IDs (`§7.9`).
  2. Batched multi-event webhook arrays and complex multi-element array aggregations are out of scope for the `driftgate.map/1` DSL (documented for a future human-gated code tier).
  3. On Windows local development hosts with strict WDAC DLL policies, native C-extension packages (`cryptography._rust`, `hypothesis._native`, `@rollup/rollup-win32`) may be blocked locally; full integration & build run cleanly in Linux Docker / CI.

---

## Credits & License

- [Third-Party Credits & Attribution](THIRD_PARTY.md)
- Licensed under the [MIT License](LICENSE).
