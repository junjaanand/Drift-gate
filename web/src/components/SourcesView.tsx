import { useCallback, useEffect, useState } from "react";
import type { SinkDelivery, SourceTemplate, WorkspaceSource } from "../types";

interface Props {
  workspaceId: string;
  streamTick: number;
  onRefresh: () => void;
  onError: (msg: string) => void;
  onNotify: (msg: string) => void;
}

export function SourcesView({ workspaceId, streamTick, onRefresh, onError, onNotify }: Props) {
  const [templates, setTemplates] = useState<SourceTemplate[]>([]);
  const [sources, setSources] = useState<WorkspaceSource[]>([]);
  const [deliveries, setDeliveries] = useState<SinkDelivery[]>([]);
  const [selectedTpl, setSelectedTpl] = useState<string>("stripe_charge");
  const [sourceName, setSourceName] = useState("stripe_live");
  const [eventType, setEventType] = useState("charge.succeeded");
  const [signingSecret, setSigningSecret] = useState("whsec_demo_secret_123");
  const [destUrl, setDestUrl] = useState("");
  const [schemaText, setSchemaText] = useState("");
  const [mappingText, setMappingText] = useState("");
  const [busy, setBusy] = useState(false);

  const loadSources = useCallback(async () => {
    try {
      const r = await fetch(`/api/sources?workspace_id=${encodeURIComponent(workspaceId)}`);
      if (!r.ok) return;
      const d = await r.json();
      setSources(d.items ?? []);
      setDeliveries(d.sink_deliveries ?? []);
    } catch {
      /* ignore transient fetch failure */
    }
  }, [workspaceId]);

  useEffect(() => {
    fetch("/api/sources/templates")
      .then((r) => (r.ok ? r.json() : { items: [] }))
      .then((d) => {
        const list: SourceTemplate[] = d.items ?? [];
        setTemplates(list);
        const first = list[0];
        if (first) {
          setSelectedTpl(first.id);
          setSourceName(first.source_name);
          setEventType(first.event_type);
          setSchemaText(JSON.stringify(first.canonical_schema, null, 2));
          setMappingText(JSON.stringify(first.baseline_mapping, null, 2));
        }
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    loadSources();
  }, [loadSources, streamTick]);

  function applyTemplate(tpl: SourceTemplate) {
    setSelectedTpl(tpl.id);
    setSourceName(tpl.source_name);
    setEventType(tpl.event_type);
    setSchemaText(JSON.stringify(tpl.canonical_schema, null, 2));
    setMappingText(JSON.stringify(tpl.baseline_mapping, null, 2));
  }

  async function registerSource() {
    setBusy(true);
    try {
      const parsedSchema = JSON.parse(schemaText);
      const parsedMapping = JSON.parse(mappingText);
      const tpl = templates.find((t) => t.id === selectedTpl);
      const res = await fetch("/api/sources", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          workspace_id: workspaceId,
          name: sourceName,
          event_type: eventType,
          signing_secret: signingSecret,
          destination_url: destUrl.trim() || null,
          ordering_key_paths: tpl?.ordering_key_paths ?? [],
          canonical_schema: parsedSchema,
          baseline_mapping: parsedMapping,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Failed to connect source (HTTP ${res.status})`);
      }
      onNotify(`Connected source '${sourceName}' cleanly. Send baseline or drifted events below!`);
      await loadSources();
      onRefresh();
    } catch (err) {
      onError(String(err));
    } finally {
      setBusy(false);
    }
  }

  async function sendTemplateSample(srcName: string, kind: "v1" | "drifted") {
    setBusy(true);
    try {
      const tpl =
        templates.find((t) => t.source_name === srcName) ??
        templates.find((t) => t.id === selectedTpl);
      if (!tpl) throw new Error("Select a preset template to emit sample traffic");
      const base = kind === "v1" ? tpl.sample_v1 : tpl.sample_drifted;
      const uniquePayload = { ...base, id: `${base.id}_${Date.now().toString(36)}` };
      const res = await fetch("/api/sources/test-send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          workspace_id: workspaceId,
          source: srcName,
          payload: uniquePayload,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Webhook send failed (HTTP ${res.status})`);
      }
      onNotify(`Sent signed ${kind} event to '/i/${workspaceId.slice(0, 8)}/${srcName}'!`);
      await loadSources();
      onRefresh();
    } catch (err) {
      onError(String(err));
    } finally {
      setBusy(false);
    }
  }

  const originBase = typeof window !== "undefined" ? window.location.origin : "http://localhost:5173";

  return (
    <div className="dg-stack">
      <div className="dg-card">
        <div className="dg-card-head">
          <div>
            <h2>Connect Real Webhook Source &amp; Schema</h2>
            <p className="dg-muted" style={{ margin: "0.2rem 0 0" }}>
              Register any Stripe, GitHub, Shopify, or custom JSON Schema stream alongside built-in PayFlow.
            </p>
          </div>
          <div className="dg-actions">
            {templates.map((tpl) => (
              <button
                key={tpl.id}
                className={`dg-chip ${selectedTpl === tpl.id ? "dg-chip-active" : ""}`}
                onClick={() => applyTemplate(tpl)}
              >
                {tpl.label}
              </button>
            ))}
          </div>
        </div>

        <div className="dg-split" style={{ marginBottom: "0.85rem" }}>
          <div className="dg-stack" style={{ gap: "0.55rem" }}>
            <label className="dg-label">Source Name (URL slug)</label>
            <input
              className="dg-input dg-mono"
              value={sourceName}
              onChange={(e) => setSourceName(e.target.value)}
            />
            <label className="dg-label">Canonical Event Type</label>
            <input
              className="dg-input dg-mono"
              value={eventType}
              onChange={(e) => setEventType(e.target.value)}
            />
            <label className="dg-label">Upstream HMAC Secret</label>
            <input
              className="dg-input dg-mono"
              value={signingSecret}
              onChange={(e) => setSigningSecret(e.target.value)}
            />
            <label className="dg-label">
              Downstream Destination URL (leave blank for built-in signed sink)
            </label>
            <input
              className="dg-input dg-mono"
              placeholder={`${originBase}/api/sources/sink/${workspaceId}`}
              value={destUrl}
              onChange={(e) => setDestUrl(e.target.value)}
            />
          </div>

          <div className="dg-stack" style={{ gap: "0.55rem" }}>
            <label className="dg-label">Canonical JSON Schema</label>
            <textarea
              className="dg-pre"
              style={{ width: "100%", color: "#e2e8f0" }}
              rows={7}
              value={schemaText}
              onChange={(e) => setSchemaText(e.target.value)}
            />
            <label className="dg-label">Baseline v1 Mapping (`driftgate.map/1`)</label>
            <textarea
              className="dg-pre"
              style={{ width: "100%", color: "#e2e8f0" }}
              rows={6}
              value={mappingText}
              onChange={(e) => setMappingText(e.target.value)}
            />
          </div>
        </div>

        <div className="dg-actions">
          <button className="dg-btn dg-btn-primary" disabled={busy} onClick={registerSource}>
            + Connect Webhook Source
          </button>
        </div>
      </div>

      <div className="dg-card">
        <h3>Connected Workspace Sources ({sources.length})</h3>
        <div className="dg-table-wrap">
          <table className="dg-table">
            <thead>
              <tr>
                <th>Source</th>
                <th>Ingest Endpoint</th>
                <th>Streams</th>
                <th>Test Real / Drifted Webhook</th>
              </tr>
            </thead>
            <tbody>
              {sources.map((s) => (
                <tr key={s.id}>
                  <td className="dg-mono">
                    <strong>{s.name}</strong>
                  </td>
                  <td className="dg-mono" style={{ fontSize: "0.76rem" }}>
                    POST {originBase}
                    {s.ingest_path}
                    <div className="dg-muted">Secret: {s.signing_secret}</div>
                  </td>
                  <td className="dg-mono">{s.event_types.join(", ") || "—"}</td>
                  <td>
                    {s.name !== "payflow" ? (
                      <div className="dg-actions">
                        <button
                          className="dg-btn dg-btn-primary"
                          disabled={busy}
                          onClick={() => sendTemplateSample(s.name, "v1")}
                        >
                          Send Healthy v1
                        </button>
                        <button
                          className="dg-btn dg-btn-warn"
                          disabled={busy}
                          onClick={() => sendTemplateSample(s.name, "drifted")}
                        >
                          Send Drifted v2
                        </button>
                      </div>
                    ) : (
                      <span className="dg-muted">Built-in simulator (use Mission Control)</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="dg-card">
        <div className="dg-card-head">
          <h3>Verified Custom Sink Receipts ({deliveries.length})</h3>
          <span className="dg-muted">Verified via `X-DriftGate-Signature` HMAC-SHA256</span>
        </div>
        {deliveries.length === 0 ? (
          <p className="dg-muted" style={{ margin: 0 }}>
            Connect Stripe/GitHub/Shopify above and send an event to inspect signed canonical delivery JSON here.
          </p>
        ) : (
          <div className="dg-stack">
            {deliveries.slice(0, 6).map((d) => (
              <div key={d.id} className="dg-node">
                <div className="dg-actions" style={{ marginBottom: "0.4rem" }}>
                  <span className="dg-badge dg-badge-delivered">
                    {d.detail.adapter_version || "v1"}
                  </span>
                  {d.detail.healed && <span className="dg-badge dg-badge-held">HEALED</span>}
                  {d.detail.replay && <span className="dg-badge dg-badge-quarantined">REPLAY</span>}
                  <span className="dg-mono dg-muted">{d.at}</span>
                </div>
                <pre className="dg-pre">{JSON.stringify(d.detail.canonical, null, 2)}</pre>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
