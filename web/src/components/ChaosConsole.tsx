import { useState } from "react";
import type { WorkspaceSettings } from "../types";

interface Props {
  workspaceId: string;
  settings: WorkspaceSettings | undefined;
  busy: boolean;
  onEmit: (scenario: string, count: number) => Promise<boolean | void>;
  onReset: () => Promise<void>;
  onRefresh: () => void;
  onError: (msg: string) => void;
  onNotify: (msg: string) => void;
}

const SCENARIOS = [
  {
    id: "v1",
    group: "Baseline",
    name: "Healthy Baseline (v1)",
    desc: "Valid signed webhooks -> fast path (<5ms) & seeds golden corpus",
  },
  {
    id: "s1_rename_nest",
    group: "0-LLM Heuristics",
    name: "S1: Rename + Nest (0 LLM)",
    desc: "amount -> amount_total, customer_id -> customer.id, charge_id -> charge.id",
  },
  {
    id: "s5_timestamp_iso",
    group: "0-LLM Heuristics",
    name: "S5: Timestamp ISO (0 LLM)",
    desc: "created epoch_s -> created_at ISO-8601 resolved deterministically",
  },
  {
    id: "s6_additive",
    group: "0-LLM Heuristics",
    name: "S6: Benign Additive (R0)",
    desc: "Adds risk_score + metadata -> passes with 0 false positives",
  },
  {
    id: "s7_partial_rollout",
    group: "0-LLM Heuristics",
    name: "S7: Partial Rollout (30/70)",
    desc: "Mixes v2 and v1 payloads concurrently -> additive from[] keeps both flowing",
  },
  {
    id: "s2_type_change",
    group: "Live Groq AI",
    name: "S2: Type Change (Groq AI)",
    desc: 'amount 4999 -> "49.99" dollar string -> to_decimal_minor + int_passthrough',
  },
  {
    id: "s4_enum_rename",
    group: "Live Groq AI",
    name: "S4: Enum Rename (Groq AI)",
    desc: 'status "succeeded" -> "paid" cross-checked against /changelog',
  },
  {
    id: "s3_unit_drift",
    group: "Fail-Closed & Security",
    name: "S3: Silent Unit Shift",
    desc: "amount switches to dollars while line_items stay cents -> fails closed (R4)",
  },
  {
    id: "s8_hostile_injection",
    group: "Fail-Closed & Security",
    name: "S8: Prompt Injection Probe",
    desc: "Embeds instruction hijack in note field -> schema/sandbox blocks exfiltration",
  },
  {
    id: "s11_mixed_burst",
    group: "Ordering & Backpressure",
    name: "S11: Mixed Burst + 429 Storm",
    desc: "10 v2 + 5 v1 while consumer returns 429 Retry-After -> exact 15 delivered",
  },
];

const DEFAULT_CUSTOM_JSON = JSON.stringify(
  {
    id: "evt_custom_lab_01",
    type: "payment.succeeded",
    created_at: new Date().toISOString(),
    data: {
      charge: { id: "ch_lab_99" },
      amount_total: 4200,
      currency: "USD",
      customer: { id: "cus_lab_12" },
      status: "succeeded",
    },
  },
  null,
  2,
);

export function ChaosConsole({
  workspaceId,
  settings,
  busy,
  onEmit,
  onReset,
  onRefresh,
  onError,
  onNotify,
}: Props) {
  const [count, setCount] = useState(3);
  const [customJson, setCustomJson] = useState(DEFAULT_CUSTOM_JSON);
  const [injectStatus, setInjectStatus] = useState<string | null>(null);
  const [localBusy, setLocalBusy] = useState(false);

  async function updateSettings(autonomy_level: string, llm_enabled: boolean) {
    setLocalBusy(true);
    try {
      const res = await fetch("/api/settings/autonomy", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ workspace_id: workspaceId, autonomy_level, llm_enabled }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Failed to update settings (HTTP ${res.status})`);
      }
      onNotify(`Workspace guardrails updated: ${autonomy_level} · LLM ${llm_enabled ? "ON" : "OFF"}`);
      onRefresh();
    } catch (err) {
      onError(String(err));
    } finally {
      setLocalBusy(false);
    }
  }

  async function setConsumerChaos(mode: string) {
    setLocalBusy(true);
    try {
      const res = await fetch("/api/vendor/consumer-chaos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode, fault_count: mode === "normal" ? 0 : 5 }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Consumer chaos toggle failed (HTTP ${res.status})`);
      }
      const data = await res.json();
      setInjectStatus(`Consumer mode set to ${data.mode} (${data.remaining_faults} faults armed)`);
    } catch (err) {
      onError(String(err));
    } finally {
      setLocalBusy(false);
    }
  }

  async function sendCustomPayload() {
    setLocalBusy(true);
    try {
      const parsed = JSON.parse(customJson);
      const res = await fetch("/api/vendor/inject", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ workspace_id: workspaceId, source: "payflow", payload: parsed }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Inject failed (HTTP ${res.status})`);
      }
      const data = await res.json();
      setInjectStatus(`Injected HTTP ${data.status_code} · event_id=${data.event_id}`);
      onRefresh();
    } catch (err) {
      const msg = `Invalid JSON or inject error: ${String(err)}`;
      setInjectStatus(msg);
      onError(msg);
    } finally {
      setLocalBusy(false);
    }
  }

  const autonomy = settings?.autonomy_level ?? "L1";
  const llmEnabled = settings?.llm_enabled ?? true;
  const anyBusy = busy || localBusy;

  return (
    <div className="dg-stack">
      <div className="dg-card">
        <div className="dg-card-head">
          <h2>Autonomy &amp; Guardrails</h2>
          <div className="dg-actions">
            {(["L0", "L1", "L2", "L3"] as const).map((lvl) => (
              <button
                key={lvl}
                disabled={anyBusy}
                className={`dg-chip ${autonomy === lvl ? "dg-chip-active" : ""}`}
                onClick={() => updateSettings(lvl, llmEnabled)}
              >
                {lvl}
              </button>
            ))}
            <button
              disabled={anyBusy}
              className={`dg-btn ${llmEnabled ? "dg-btn-primary" : "dg-btn-warn"}`}
              onClick={() => updateSettings(autonomy, !llmEnabled)}
            >
              LLM: {llmEnabled ? "ON (Click to Kill)" : "OFF (Heuristic Only)"}
            </button>
            <button className="dg-btn" disabled={anyBusy} onClick={() => onReset()}>
              Reset Workspace
            </button>
          </div>
        </div>
        <p className="dg-muted" style={{ margin: 0 }}>
          L0 observe · L1 approve all · L2 auto R0–R1 · L3 auto R0–R2 (R3/R4 always require human).
          Flipping <strong>LLM OFF</strong> demonstrates graceful heuristic degradation on S1 &amp; S5.
        </p>
      </div>

      <div className="dg-card">
        <div className="dg-card-head">
          <h2>PayFlow Drift &amp; Adversarial Scenarios (S1–S11)</h2>
          <div className="dg-actions">
            <label className="dg-muted">
              Batch size:{" "}
              <input
                type="number"
                className="dg-input"
                min={1}
                max={30}
                value={count}
                onChange={(e) => setCount(Math.max(1, Math.min(30, Number(e.target.value) || 1)))}
                style={{ width: 64 }}
              />
            </label>
          </div>
        </div>

        <div className="dg-kpi-grid">
          {SCENARIOS.map((sc) => (
            <div key={sc.id} className="dg-node">
              <div className="dg-label" style={{ marginBottom: "0.2rem" }}>
                {sc.group}
              </div>
              <div className="dg-node-title">{sc.name}</div>
              <div className="dg-node-sub" style={{ minHeight: "2.6rem" }}>
                {sc.desc}
              </div>
              <button
                className={`dg-btn ${sc.group === "Fail-Closed & Security" ? "dg-btn-warn" : "dg-btn-primary"}`}
                style={{ marginTop: "0.55rem", width: "100%", justifyContent: "center" }}
                disabled={anyBusy}
                onClick={() => onEmit(sc.id, sc.id === "s11_mixed_burst" ? 15 : count)}
              >
                Run {sc.id === "s11_mixed_burst" ? "15x Burst" : `${count}x`}
              </button>
            </div>
          ))}
        </div>
      </div>

      <div className="dg-card">
        <div className="dg-card-head">
          <h2>Consumer Downstream Fault Injection</h2>
          <div className="dg-actions">
            <button className="dg-btn" disabled={anyBusy} onClick={() => setConsumerChaos("normal")}>
              Normal (200)
            </button>
            <button
              className="dg-btn dg-btn-warn"
              disabled={anyBusy}
              onClick={() => setConsumerChaos("429")}
            >
              Arm 5x 429 Rate Limit
            </button>
            <button
              className="dg-btn dg-btn-warn"
              disabled={anyBusy}
              onClick={() => setConsumerChaos("503")}
            >
              Arm 5x 503 Outage
            </button>
            <button
              className="dg-btn dg-btn-warn"
              disabled={anyBusy}
              onClick={() => setConsumerChaos("422")}
            >
              Arm 5x 422 Semantic Reject
            </button>
          </div>
        </div>
      </div>

      <div className="dg-card">
        <div className="dg-card-head">
          <h2>Custom Payload Lab (Signed Ingress)</h2>
          <button className="dg-btn dg-btn-primary" disabled={anyBusy} onClick={sendCustomPayload}>
            Send via Signed Ingress
          </button>
        </div>
        <textarea
          value={customJson}
          onChange={(e) => setCustomJson(e.target.value)}
          rows={10}
          className="dg-pre"
          style={{ width: "100%", color: "#e2e8f0" }}
        />
        {injectStatus && <p className="dg-mono dg-blue">{injectStatus}</p>}
      </div>
    </div>
  );
}
