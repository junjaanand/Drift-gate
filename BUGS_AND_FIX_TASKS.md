# DriftGate — Complete Bugs, Gaps & Fix Roadmap (Task-by-Task)

> **Purpose:** Single source of truth for every verified runtime bug, LLM/DSL defect, backend edge case, UI/UX weakness, and hackathon-judging gap discovered during live testing on **Dec 3, 2026** against the **Zyrelyx Global AI Hackathon** rubric (**35%** Technical Architecture, **25%** Innovation, **25%** Real-World Utility, **15%** Execution & Demo Clarity).
> Each issue below is isolated as **one actionable Task** with verified root cause, exact files/lines, perfect fix, and acceptance criteria.

---

## Summary Index

| Task | Severity | Area | Short Title |
|---|---|---|---|
| **Task 1** | Critical | Config / LLM | Fix decommissioned Groq model IDs (`404 Not Found`) |
| **Task 2** | Critical | DSL / Author | Fix LLM Author schema & prompt for `enum_map`, `mul`/`div`, and `to_decimal_minor` `int_passthrough` |
| **Task 3** | High | Observability / DB | Persist failed/rejected LLM calls & HTTP error bodies in `llm_calls` |
| **Task 4** | High | Heal State Machine | Fix `rollback_heal_case` re-heal infinite loop & hardcoded `"payflow"` PR file path |
| **Task 5** | High | Domain / Diffing | Replace hardcoded `amount_cents` type-change check with generic JSON Schema type drift detection |
| **Task 6** | High | Doc Analyst / Agent | Surface BM25 Doc Analyst citations & multi-iteration Verifier->Author critique history in DB/API |
| **Task 7** | High | API / Config | Fix `api/vendor.py` import-time env read, hardcoded `127.0.0.1:8000`, and `App.tsx` silent error swallowing |
| **Task 8** | High | Frontend Correctness | Replace `window.prompt()` in `HealCasesView.tsx` & add live SSE auto-refresh in `AdaptersView.tsx` |
| **Task 9** | High | Agent Trust UI | Add PII Redaction Diff Viewer, Iterative Self-Correction Timeline & Offline PR Bundle Preview (`pr_url == null`) |
| **Task 10** | Critical (UX) | Hackathon First Impression | Redesign `LiveFlow` into Mission Control with 1-Click Guided Autopilot Demo & Live Agent/Event Feed |
| **Task 11** | High (Utility) | Real-World SaaS | Add **"+ Connect Real Webhook / Schema"** flow (Stripe / GitHub / Shopify / Custom + copyable `curl`) |
| **Task 12** | Medium | Eval & Proof | Add `--llm-mode live` (Groq) to `eval/run_eval.py` and publish real LLM benchmark results in `ProofView` |
| **Task 13** | Medium | Reliability & Deploy | Persist Canary/Breaker state or add explicit test coverage, deploy HTTPS stack in Docker/Linux, and record 3-min video |

---

## Task 1 — Fix Decommissioned Groq Model IDs Causing Live `404 Not Found`

- **Severity:** `CRITICAL` (blocks all live LLM healing on `S2` and `S4`)
- **Observed Evidence:**
  - Triggering `s2_type_change` against the local API failed at `PROPOSING` and escalated with:
    `LLM failed across providers/retries: Client error '404 Not Found' for url 'https://api.groq.com/openai/v1/chat/completions'`
  - Querying `https://api.groq.com/openai/v1/models` with the active key returned active text/JSON models: `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`. Both `llama-3.3-70b-versatile` and `llama-3.1-8b-instant` returned `404`.
- **Files Involved:**
  - `driftgate/.env`
  - `driftgate/.env.example`
  - `driftgate/backend/driftgate/config.py`
  - `driftgate/backend/driftgate/adapters/llm/client.py`
- **Root Cause:** `.env` configured stale Groq model IDs, and `client.py` does not include a pre-flight or helpful model-not-found diagnostic when a provider returns HTTP 404.
- **Perfect Fix:**
  1. Update `.env` (and document Groq defaults cleanly in `.env.example` / `README.md`):
     ```env
     LLM_PROVIDER=groq
     LLM_MODEL_AUTHOR=openai/gpt-oss-120b
     LLM_MODEL_FAST=qwen/qwen3.8-27b
     LLM_MODEL_FALLBACK=openai/gpt-oss-20b
     ```
  2. In `ResilientLLMClient.generate_structured` (`adapters/llm/client.py` lines 113–120), when `code == 404` or `400`, surface the provider response body (`exc.response.text[:300]`) inside the exception message and allow trying `fallback_model` (already loops over `models_to_try`, so keep trying `fallback_model` on 404 instead of giving up only on `primary_model`—note currently `break` exits the retry loop per model and proceeds to next `m` in `models_to_try`, which is good, just include `exc.response.text` in `last_err`).
  3. Add a lightweight startup/health warning or `/api/proof` diagnostic flag showing `llm_configured`, `llm_provider`, and `llm_model_author`.
- **Acceptance Criteria:** Sending `s2_type_change` live invokes Groq (`openai/gpt-oss-120b`), returns HTTP `200`, and records a valid `LLMCall` row.

---

## Task 2 — Fix Author Schema & Prompt Contract (`enum_map`, `mul`/`div`, `to_decimal_minor` + `int_passthrough`)

- **Severity:** `CRITICAL` (live Groq `openai/gpt-oss-120b` failed sandbox verification on `S4` and is at risk on `S2`/`S3` golden tests)
- **Observed Evidence:**
  - Live test of `openai/gpt-oss-120b` against `build_mapping_patch_schema` + `build_author_prompt_bundle` produced:
    - **`S4` (`s4_enum_rename`):** `{"op": "enum_map", "mapping": {"paid": "succeeded"}}` -> **FAILED sandbox (`V1: 0/1 mapped`, `V2`, `V3`)** because `interpreter.py` line 115 reads `op_spec.get("map")`, NOT `"mapping"`.
    - **`S3` (`s3_unit_drift`):** `{"from": ["$.data.line_items[0].unit_cents", "$.data.line_items[0].qty"], "transforms": [{"op": "mul"}]}` -> missed `"k"` and misunderstood `from[]` as multi-arg inputs instead of fallback paths.
    - **`S2` (`s2_type_change`):** `{"transforms": [{"op": "to_decimal_minor"}]}` -> passed drifted payload without golden samples, **but** `interpreter.py` lines 85–100 require `"int_passthrough": true` or else golden `v1` integer `4999` gets multiplied by `100` (`499900`), causing **`V4` golden regression to FAIL** whenever golden `v1` samples exist!
- **Files Involved:**
  - `driftgate/backend/driftgate/domain/author/schema.py` (lines 26–162)
  - `driftgate/backend/driftgate/domain/dsl/interpreter.py` (lines 84–122)
- **Root Cause:**
  1. `transforms` schema in `build_mapping_patch_schema` uses `"additionalProperties": True` with only `"op"` constrained — it never shows the model the exact parameter keys per `op` (`map`, `k`, `scale`, `int_passthrough`, `formats`, `sep`, `index`, `value`).
  2. `build_author_prompt_bundle` mentions `to_decimal_minor` with `int_passthrough: true` briefly, but gives zero exact JSON examples for `enum_map`, `mul`/`div`, `parse_datetime`, or fallback `from[]` semantics.
  3. `validate_and_merge_author_patch` line 105 uses `old_from + item["from"]` unconditionally — if a stale path still exists on `v2` payloads while the new payload moved or fixed data elsewhere, keeping `old_from` in front ensures `old_from` always shadows `item["from"]`!
- **Perfect Fix:**
  1. Replace the generic `transforms.items` schema in `build_mapping_patch_schema` (`schema.py`) with explicit parameter guidance (either `oneOf` variants for `openai`/`anthropic`/`jsonschema` validation AND an explicit `"TRANSFORM PARAMETER CONTRACT"` block in `system_prompt` listing the exact keys for every op:
     - `enum_map`: `{"op": "enum_map", "map": {"<src>": "<target>"}}` (must include identity entries like `"succeeded": "succeeded"` when golden `v1` samples exist!)
     - `to_decimal_minor`: `{"op": "to_decimal_minor", "scale": 2, "int_passthrough": true}`
     - `mul` / `div`: `{"op": "mul" | "div", "k": 10 | 100 | 1000}`
     - `parse_datetime`: `{"op": "parse_datetime", "formats": ["epoch_s", "epoch_ms", "iso8601"]}` + `{"op": "to_iso"}`
     - Clarify explicitly that `from` is a **priority fallback list (first existing non-null path wins)**, never multiple arguments to an operator!)
  2. Enforce exact operator argument checks inside `validate_and_merge_author_patch` using `jsonschema` (`enum_map` requires `map` dict, `mul`/`div` require `k in {10,100,1000}`, etc.) BEFORE invoking the subprocess sandbox, returning crisp structured `ValueError` feedback on malformed op args.
  3. Preserve backward compatibility cleanly on `from`: if `old_from` paths are missing on `v2`, `old_from + new_from` keeps `v1` fast-path; when `old_from` is still present alongside a new preferred path (or explicitly replaced in `from`), validate that both `v1` golden samples and `v2` drifted samples pass before accepting order.
  4. Add unit + integration tests covering Groq-like outputs on `S2`, `S4`, and `S3` with real `golden_samples` populated.
- **Acceptance Criteria:** Running live `S2` and `S4` (with `v1` golden samples already recorded!) passes `V1–V11` (including `V4` golden regression) on Iteration 1–2 with zero `"mapping"`/`int_passthrough` mismatches; `S3` continues to fail closed (`ESCALATED` / `R4`).

---

## Task 3 — Persist Failed LLM Calls & Error Traces in `llm_calls`

- **Severity:** `HIGH` (hides AI failures & misleads operators/judges)
- **Observed Evidence:**
  - When Groq returned `404 Not Found` on `s2_type_change`, `heal_cases/{id}` returned `llm_calls: []`! Only successful cached/live calls in `heal_engine.py` lines 202–218 insert rows into `LLMCall`.
- **Files Involved:**
  - `driftgate/backend/driftgate/services/heal_engine.py` (lines 193–225, 401–435)
  - `driftgate/backend/driftgate/adapters/pg/models.py` & Alembic migration (check `LLMCall` columns for `status`/`error`)
  - `driftgate/backend/driftgate/api/heal_cases.py` (lines 139–151)
  - `driftgate/web/src/components/HealCasesView.tsx` (lines 312–342)
- **Root Cause:** `_run_author_with_cache` raises `LLMUnavailableError` before inserting an `LLMCall` record, and schema/serialization validation errors (`ValueError` from `validate_and_merge_author_patch`) also discard the raw LLM response from `llm_calls`.
- **Perfect Fix:**
  1. Record an `LLMCall` row (with `ok: false` or stored `error` / raw response preview in `response: {"error": ..., "raw_response": ...}` and `latency_ms`) whenever `llm_client.generate_structured` fails OR whenever `validate_and_merge_author_patch` rejects a bad LLM response!
  2. Return `status` / `error` / `response` fields in `GET /api/heal-cases/{case_id}` (`llm_calls[]`).
  3. Render failed attempts clearly in the UI LLM Trace Drawer (red badge + exact provider/schema error) so judges and operators see complete AI auditability.
- **Acceptance Criteria:** A rejected or errored LLM attempt always appears in `llm_calls` and the UI trace drawer with latency, model name, and redacted error/response details.

---

## Task 4 — Fix Rollback Infinite Re-Heal Loop & Hardcoded `"payflow"` PR Path

- **Severity:** `HIGH` (triggers infinite loop on manual/canary rollback and breaks multi-source PR generation)
- **Observed Evidence:**
  - `services/heal_engine.py` line 740 hardcodes `f"adapters/payflow/{case.event_type}.mapping.json"` instead of using `source.name`.
  - `services/heal_engine.py` line 826 sets `case.state = "OPENED"` inside `rollback_heal_case`. Because `workers/heal.py` polls `HealCase.state.in_(["OPENED", "ANALYZING", "PROPOSING", "VERIFYING"])` every `0.25s`, rolling back a bad version immediately restarts auto-healing on the exact same broken adapter!
  - Additionally, if new quarantined events arrive for that stream while `rollback_heal_case` ran, `sentinel_evaluate_and_open` partial unique index / state machine behavior needs an explicit terminal `"rolled_back"` / `"ESCALATED"` state.
- **Files Involved:**
  - `driftgate/backend/driftgate/services/heal_engine.py` (lines 729–761, 797–841)
  - `driftgate/backend/driftgate/services/detector.py` (lines 40–52)
- **Root Cause:** Copy-pasted `"payflow"` folder name in PR payload and transitioning a rolled-back case back into an active worker-polled `"OPENED"` state.
- **Perfect Fix:**
  1. Query `source = ...` in `approve_heal_case` and write PR path as `f"adapters/{source.name}/{case.event_type}.mapping.json"`.
  2. In `rollback_heal_case`, set `case.state = "ESCALATED"` (with `case.escalation_reason = f"Rolled back by {actor}; awaiting human review or retry"`, keeping candidate status `'rolled_back'`) instead of `"OPENED"`, and restore `cand.parent_id` as `active_version_id`. That keeps `heal_one_open_per_stream` preventing duplicate heal thrash while pausing automatic re-healing until an operator clicks **Retry with Note**!
  3. Add unit/integration test asserting that after `rollback_heal_case`, a worker tick does NOT immediately re-propose without operator action, and custom `source.name` appears in the `Outbox` PR payload.
- **Acceptance Criteria:** Rolling back from either UI or Canary leaves the case paused in `ESCALATED` with `v1` active; outbox PR files use the actual `source.name`.

---

## Task 5 — Generalize Structural Type-Change Detection Beyond Hardcoded `"amount_cents"`

- **Severity:** `HIGH` (breaks healing on any custom webhook contract or non-`amount_cents` numeric field)
- **Observed Evidence:**
  - `domain/diffing/structural.py` lines 59–66:
    ```python
    if field_name == "amount_cents" and isinstance(sample, str):
        type_changed.append(...)
    elif isinstance(enum_vals, list) and sample is not None and sample not in enum_vals:
        type_changed.append(...)
    ```
  - Only `amount_cents` stringification and explicit `enum` arrays trigger `type_changed`! Any other field (`unit_price`, `tax_cents`, `timestamp`, `quantity`, `is_active`, boolean->string, int->string, epoch->ISO on an existing path) has `type_changed == []`, leaving Cartographer/Author blind to the drift class.
- **Files Involved:**
  - `driftgate/backend/driftgate/domain/diffing/structural.py` (lines 50–67)
  - `driftgate/backend/driftgate/domain/matching/cartographer.py`
- **Root Cause:** Shortcut condition checking literal `field_name == "amount_cents"` instead of inspecting `schema_props[field_name]`.
- **Perfect Fix:**
  1. Inspect `f_schema.get("type")` (and handle Pydantic JSON Schema `anyOf` nullable types) and `f_schema.get("format")` (e.g., `date-time`) against observed leaf types/shapes (`infer_value_shape` / `isinstance` checks):
     - Expected `integer`/`number` vs observed `str`/`bool`
     - Expected `string` vs observed `int`/`float`/`bool`/`dict`/`list`
     - Expected `boolean` vs observed `str`/`int`
     - Expected `date-time` string vs observed epoch `int`/`float` (or invalid format)
     - Expected `enum` vs out-of-set value
  2. When a path exists in `all_leaves` AND triggers `type_changed`, pass those affected fields explicitly into `Cartographer` / `unresolved_fields` so custom schemas automatically invoke healing even when keys were not renamed.
- **Acceptance Criteria:** Custom contracts with integer/boolean/datetime/enum type drifts on arbitrary field names trigger `type_changed` in `ANALYZING` and invoke the Author cascade cleanly.

---

## Task 6 — Capture Doc Analyst Citations & Multi-Iteration Critique Loop History for UI

- **Severity:** `HIGH` (hides two core AI safety/agent differentiators)
- **Observed Evidence:**
  - `services/heal_engine.py` lines 501–523 runs `fetch_allowlisted_docs`, `rank_changelog_chunks`, and `check_docs_agreement`, computes only `docs_mismatch: bool`, silently ignores errors (`except Exception: pass`), and never saves retrieved excerpts or citations anywhere visible to the API/UI.
  - Similarly, when `VERIFYING` fails iteration 1 and loops back (`case.iteration < 3`), retry counterexamples are stuffed into a plain string inside `HealStep.error`, making it hard for the UI to display clean "Iteration 1 Failed Check -> Verifier Counterexample -> Iteration 2 Fixed" cards.
- **Files Involved:**
  - `driftgate/backend/driftgate/services/heal_engine.py` (lines 464–577)
  - `driftgate/backend/driftgate/api/heal_cases.py`
- **Root Cause:** Retrieval evidence (`ranked` changelog chunks + agreement verdict) was treated as an internal bool instead of first-class audit metadata.
- **Perfect Fix:**
  1. Save `doc_analysis` in the `VERIFYING` step's `output` JSON (`{"checked_url": ..., "top_chunks": ranked[:3], "declared_changes": declared, "agrees": agrees, "mismatch": docs_mismatch, "error": err_or_none}`).
  2. Include structured `failed_checks` (`id`, `detail`, `failing_sample`) in failed `VERIFYING` step `output` so the UI can render a crisp side-by-side critique loop timeline without regex-parsing error strings.
  3. Expose a clean top-level `doc_analysis` summary on `GET /api/heal-cases/{case_id}`.
- **Acceptance Criteria:** Opening any PayFlow drift heal case displays the matched `/changelog` excerpt + agreement badge and clean per-iteration verification status.

---

## Task 7 — Fix `api/vendor.py` Configuration & Frontend Silent API Error Swallowing

- **Severity:** `HIGH` (breaks non-default ports/containers and hides failures silently from users)
- **Observed Evidence:**
  - `api/vendor.py` lines 20–21 use raw `os.getenv("VENDOR_SIM_URL", ...)` at module import time instead of `settings.vendor_sim_url` / `settings.consumer_demo_url`.
  - `api/vendor.py` line 107 hardcodes `http://127.0.0.1:8000/i/...` (breaks when API runs on a custom port or inside `vendor-sim` container). Also `trigger_vendor_traffic` ignores HTTP errors cleanly when `r.json()` fails on non-JSON 500s.
  - `web/src/App.tsx` lines 71–84 (`handleEmit`) and `ChaosConsole.tsx` lines 84–101 (`updateSettings`, `setConsumerChaos`) never check `if (!res.ok)` or set `error`, silently swallowing backend/network errors!
- **Files Involved:**
  - `driftgate/backend/driftgate/api/vendor.py` (lines 18–115)
  - `driftgate/web/src/App.tsx` (lines 71–103)
  - `driftgate/web/src/components/ChaosConsole.tsx` (lines 84–117)
- **Root Cause:** Missing response status checks and inconsistent config sourcing.
- **Perfect Fix:**
  1. Use `settings.vendor_sim_url`, `settings.consumer_demo_url`, and `settings.driftgate_ingest_base` (with local loopback fallback matching `request.base_url`) in `api/vendor.py`; raise `HTTPException(status_code=502, ...)` with readable detail if downstream simulator/ingress calls fail.
  2. Check `res.ok` in every frontend action handler (`handleEmit`, `handleReset`, `updateSettings`, `setConsumerChaos`, `HealCasesView` `runAction`, `AdaptersView` `rollback`) and surface dismissible inline error/success toast banners.
- **Acceptance Criteria:** Any backend error renders a visible, actionable alert in the UI instead of silent spinner completion.

---

## Task 8 — Fix `HealCasesView.tsx` Native `window.prompt()` & `AdaptersView.tsx` Stale SSE Updates

- **Severity:** `HIGH` (breaks polish in demo videos & leaves Adapters tab stale)
- **Observed Evidence:**
  - `HealCasesView.tsx` line 36 calls `window.prompt("Optional guidance note for Author:")`, which pops an ugly native browser modal and blocks Playwright/headless captures.
  - `AdaptersView.tsx` lines 40–51 only fetch on mount/`workspaceId` change — clicking **Roll Back**, approving a heal case, or triggering canary rollback leaves the Adapters Registry version table stale until manual page refresh or tab switch.
- **Files Involved:**
  - `driftgate/web/src/components/HealCasesView.tsx` (lines 30–145)
  - `driftgate/web/src/components/AdaptersView.tsx` (lines 24–60)
  - `driftgate/web/src/App.tsx` (lines 187–197)
- **Root Cause:** Quick prototype UI shortcut (`window.prompt`) and omitted stream refresh trigger propagation to `AdaptersView`.
- **Perfect Fix:**
  1. Replace `window.prompt()` with an inline accessible retry drawer/popover inside `HealCasesView` (preset quick-hints like `"Use epoch_ms"` / `"Check minor currency units"` + free-text box + Submit/Cancel).
  2. Pass a monotonic `streamTick` or `overview` revision prop into `AdaptersView` (and `HealCasesView`) so SSE `pg_notify` events immediately refresh the active version history and PR links in real time.
- **Acceptance Criteria:** Zero native `alert`/`prompt`/`confirm` calls anywhere in `web/src/`; approving or rolling back updates `Adapters` tab immediately via SSE.

---

## Task 9 — Surface PII Redaction Proof, Critique Timeline & Local PR Bundle Preview (`pr_url == null`)

- **Severity:** `HIGH` (invisible AI safety controls & missing PR artifact viewer when `GITHUB_TOKEN` isn't set)
- **Observed Evidence:**
  - `HealCasesView.tsx` lines 297–306 hides the `Open GitHub PR` button whenever `candidate.pr_url` is `null` (which is always true in local/demo mode without a GitHub PAT), even though `approve_heal_case` builds the complete PR bundle (`mapping.json`, `*_adapter.py`, `test_*.py`, `REPLAY_REPORT.md`).
  - PII redaction happens cleanly (`redact_payload`) before LLM calls, but `HealCasesView.tsx` doesn't visually highlight the scrubbed fields (`email`, `card`, `phone`, secrets -> `[REDACTED_*]`) vs raw payload!
- **Files Involved:**
  - `driftgate/backend/driftgate/api/heal_cases.py` (expose `outbox` PR bundle preview + `rendered_tests` + redacted vs raw payload diff summary)
  - `driftgate/web/src/components/HealCasesView.tsx`
- **Root Cause:** UI only surfaced raw `rendered_code` and a bare `llm_calls` table, hiding `rendered_tests`, `REPLAY_REPORT.md`, and redaction proof.
- **Perfect Fix:**
  1. Return `pr_bundle` (branch name, title, `REPLAY_REPORT.md`, `rendered_tests`, and outbox status) in `GET /api/heal-cases/{case_id}` even when `GITHUB_TOKEN` is unset (`mode: "local_preview"` vs `"github_pr"`).
  2. Add a clean **3-Tab Code/PR Drawer** inside `HealCasesView`: **Mapping Diff**, **Typed Adapter (`py`) + Tests (`pytest`)**, and **PR Preview (`REPLAY_REPORT.md` + Copy/Download Zip)** — with live GitHub PR link shown when configured.
  3. Add a **PII Shield Preview** inside the Agent Reasoning panel showing original sensitive keys scrubbed -> exact JSON sent inside `<UNTRUSTED_DATA>`.
- **Acceptance Criteria:** Judges without a GitHub token can still inspect the exact verified PR branch, `REPLAY_REPORT.md`, typed adapter + `pytest` file, and exact PII-redacted LLM prompt payload in one click.

---

## Task 10 — Overhaul `LiveFlow` & Styling Into a High-Impact "Mission Control" + 1-Click Autopilot Demo

- **Severity:** `CRITICAL (HACKATHON DEMO & CLARITY — 15% RUBRIC + FIRST IMPRESSION)`
- **Observed Evidence:**
  - Current landing screen (`LiveFlow.tsx` + `index.css`) shows static `0 / 0 / 0 / $0.00` cards, 4 flat boxes, and no live event feed, no inline heal card, and no animated state flow.
  - During live local testing, first-time users clicked `Emit 3x Healthy v1`, toggled settings, checked tabs, and still had `0` heal cases because nothing guided them through Break -> Quarantine -> Heal -> Verify -> Approve -> Drain on a single screen!
- **Files Involved:**
  - `driftgate/web/src/index.css` (and optional Tailwind/Lucide or clean custom design tokens + responsive grid + diff highlighting)
  - `driftgate/web/src/components/LiveFlow.tsx`
  - `driftgate/web/src/App.tsx`
- **Root Cause:** UI was structured as 7 disconnected admin tabs instead of an interactive real-time incident command center.
- **Perfect Fix:**
  1. Redesign `LiveFlow` into a **Mission Control** 2-column dashboard:
     - **Hero Action Bar:** Include a prominent **"Run 60-Second Autopilot Demo"** button (cycles cleanly through: 1. Baseline `v1` -> 2. Ship Drift (`S1` Heuristic 0-LLM OR `S2` Groq LLM) -> 3. Show Quarantine + Sandbox Proof -> 4. Approve -> 5. Watch Ordered Drain to `100% Conserved`) alongside manual scenario triggers.
     - **Animated Pipeline Topology:** Live counters + active state pulse (`Quarantining`, `Cartographer/Groq Healing`, `V1-V11 Sandbox`, `Ordered Drain`, `Canary Watch`).
     - **Split Live Feed & Inline Active Heal Card:** Stream recent events (`delivered` / `quarantined` / `held`) on the left, AND show the active `HealCase` summary, **Before -> After Canonical Diff**, `V1–V11` pass badges, Risk Tier, and inline **`Approve & Drain`** / **`Reject`** buttons directly on `LiveFlow` without forcing tab switches!
  2. Upgrade visual craft (`index.css`): crisp typography (`Inter` + `JetBrains Mono` stack), layered cards, clean color-coded JSON diffs, animated progress bar for backlog draining, responsive layout, and clean clarity badge (`"Real Postgres + Sandbox Engine · Built-in PayFlow/Ledger or Connect Your Own"` instead of starting the top banner with `"Synthetic data..."`).
- **Acceptance Criteria:** Within 10 seconds of opening `http://localhost:5173`, a judge understands the problem, runs an end-to-end AI + deterministic self-heal, approves the proof-carrying fix, and watches conservation converge to 100% on one screen.

---

## Task 11 — Add "+ Connect Real Webhook Source & Schema" Wizard ("Autonomous SaaS" Proof)

- **Severity:** `HIGH (REAL-WORLD UTILITY — 25% RUBRIC)`
- **Observed Evidence:**
  - Currently `api/app.py` only provisions `payflow` via `POST /api/demo/session`. Users/judges cannot add a custom webhook source (e.g., Stripe, GitHub, Shopify, or custom API), define a canonical JSON Schema contract + signing secret + destination URL (`http://...` or built-in inspectable sink), or test real external webhook traffic via `curl` from the UI.
- **Files Involved:**
  - **New Backend Router:** `driftgate/backend/driftgate/api/sources.py` (mounted in `api/app.py`)
  - `driftgate/backend/driftgate/services/pipeline.py` (SSRF policy allows configured demo sink + valid public HTTPS endpoints; generic JSON Schema contract validation already works when `CANONICAL_MODELS.get(name)` is `None` via `jsonschema_validate`!)
  - **New Frontend Drawer/Tab:** `driftgate/web/src/components/ConnectSourceModal.tsx` (or section inside `AdaptersView` / `LiveFlow`)
- **Root Cause:** Core engine already supports arbitrary `Source` + `CanonicalType` + generic JSON Schema + custom `AdapterVersion` rows, but no API/UI endpoint exposed source creation to the workspace UI.
- **Perfect Fix:**
  1. Add `POST /api/sources` & `GET /api/sources` accepting `{workspace_id, name, signing_secret, destination_url, event_type, canonical_schema, baseline_mapping, ordering_key_paths}` plus curated 1-click templates (**Stripe Invoice/Charge**, **GitHub Pull Request**, **Shopify Order**, **Custom JSON Schema**).
  2. Provide a built-in inspectable workspace webhook sink endpoint (e.g. `POST /api/demo/sink/{workspace_id}` or allow safe external URLs) so judges without an external `webhook.site` URL can inspect exact delivered canonical payloads + `X-DriftGate-Signature` headers, OR paste their own endpoint URL!
  3. Render an instant **"Copy `curl` to Send Real / Drifted Webhook"** snippet (pre-signed HMAC header generator right in the UI) so judges can break and heal a *non-PayFlow* schema live!
- **Acceptance Criteria:** A user can create a `github_pr` or custom `order.created` source in the UI, send a renamed/type-shifted JSON payload via the generated `curl` command (or UI test button), watch DriftGate heal it cleanly, and inspect the signed delivered canonical JSON.

---

## Task 12 — Add Live Groq Mode (`--llm-mode live`) to `eval/run_eval.py` & `ProofView`

- **Severity:** `MEDIUM` (backs benchmark claims with real live LLM metrics instead of only `off` + `cassette`)
- **Observed Evidence:**
  - `backend/eval/run_eval.py` currently evaluates `off` (Kill Switch) and `cassette` fixtures only. Judges looking at the `Proof` tab want to see real Groq API evaluation results (`openai/gpt-oss-120b` latency, token usage, pass rate, and `S3` fail-closed safety) alongside deterministic `off` and reproducible `cassette` rows.
- **Files Involved:**
  - `driftgate/backend/eval/run_eval.py`
  - `driftgate/docs/eval/results.json` & `docs/eval/results.md`
  - `driftgate/web/src/components/ProofView.tsx`
- **Root Cause:** `run_eval.py` was built offline-first for CI determinism and didn't include an opt-in `--llm-mode live` benchmark runner.
- **Perfect Fix:**
  1. Add `--modes off,cassette,live` CLI option in `eval/run_eval.py` calling `ResilientLLMClient` (with the actual multi-iteration Verifier->Author critique loop of up to 3 iterations!).
  2. Run `eval/run_eval.py --modes off,cassette,live --seeds 3` using Groq (`openai/gpt-oss-120b`), commit the updated `docs/eval/results.json` & `results.md` (with zero secrets), and show mode filter pills (`Heuristic-Only (off)`, `Live Groq (openai/gpt-oss-120b)`, `CI Cassette`) + retry count + avg latency in `ProofView.tsx`.
- **Acceptance Criteria:** `Proof` tab displays verified real Groq `S1–S9` benchmark metrics (0 regressions, `S3` 100% fail-closed, `S1`/`S5` 0-LLM).

---

## Task 13 — Production Deployment, Windows Build Parity & Submission Package (`Pre-Dec 7`)

- **Severity:** `MEDIUM (MANDATORY TO QUALIFY & WIN)`
- **Observed Evidence:**
  - App currently runs only locally (`http://localhost:5173`).
  - Locally on Windows, Application Control (WDAC) blocks `rollup.win32-x64-msvc.node` (`vite build`), though `npx tsc -b --noEmit` and `vite dev` succeed cleanly — Docker/Linux builds must be verified clean.
  - `services/pipeline.py` keeps `_BREAKER_STATE` and `_CANARY_STATS` in module-level Python dicts (fine for single-process demo, resets on worker restart / won't coordinate across multi-replica workers).
  - Devpost submission (`docs/DEVPOST_SUBMISSION.md`) still needs live HTTPS URL, public GitHub URL, and recorded `2–4 min` demo video before **Dec 7, 2026 10:30 AM GMT+5:30**.
- **Files Involved:**
  - `driftgate/backend/driftgate/services/pipeline.py` (optional DB-backed or documented single-worker constraint for `_BREAKER_STATE` / `_CANARY_STATS`)
  - `driftgate/deploy/docker-compose.yml` & `deploy/Caddyfile`
  - `driftgate/README.md`, `driftgate/docs/DEVPOST_SUBMISSION.md`
- **Perfect Fix:**
  1. Move canary sample counters (`total`, `bad`) onto `AdapterVersion` JSON or a tiny Postgres query so canary window survives worker restarts cleanly across containers.
  2. Deploy the full stack via `deploy/docker-compose.yml` + Caddy TLS on a Linux VPS / Railway / Fly.io (verify clean `vite build` inside `deploy/Dockerfile.web` and verify `http(s)://<domain>` in an **incognito window**).
  3. Run `k6` load test (`deploy/loadtest.js`) against staging/prod and record actual throughput/p99 latency numbers into `README.md`.
  4. Record a tight **3-minute `1080p` video** following `docs/video/STORYBOARD.md` (showing live Groq S2/S4, 0-LLM S1, `S3` unit-drift fail-closed, `S8` prompt-injection resistance, Custom Webhook source, and Backlog Drain Conservation = 100%).
  5. Publish public GitHub repo (confirm zero `.env`/secrets with `gitleaks`) and submit on Devpost at least 12 hours before **Dec 7, 10:30 AM IST**.
- **Acceptance Criteria:** Public HTTPS URL passes incognito multi-tab test, GitHub repo passes CI green, video is uploaded (Public/Unlisted), and Devpost entry is submitted cleanly.
