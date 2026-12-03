import { useCallback, useEffect, useState } from "react";

interface AdapterSummary {
  id: string;
  event_type: string;
  active_version_no: number | null;
  origin: string | null;
  risk_tier: string | null;
  pr_url: string | null;
}

interface AdapterVersionItem {
  id: string;
  version_no: number;
  status: string;
  origin: string;
  risk_tier: string;
  mapping: Record<string, unknown>;
  rendered_code: string | null;
  pr_url: string | null;
  activated_at: string | null;
}

interface Props {
  workspaceId: string;
  streamTick: number;
  onError: (msg: string) => void;
  onNotify: (msg: string) => void;
}

export function AdaptersView({ workspaceId, streamTick, onError, onNotify }: Props) {
  const [adapters, setAdapters] = useState<AdapterSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [versions, setVersions] = useState<AdapterVersionItem[]>([]);
  const [busy, setBusy] = useState(false);

  const loadAdapters = useCallback(async () => {
    try {
      const r = await fetch(`/api/adapters?workspace_id=${encodeURIComponent(workspaceId)}`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const d = await r.json();
      const list: AdapterSummary[] = d.items ?? [];
      setAdapters(list);
      setSelectedId((prev) => (prev && list.some((a) => a.id === prev) ? prev : list[0]?.id ?? null));
    } catch (err) {
      onError(`Failed to load adapters: ${String(err)}`);
    }
  }, [workspaceId, onError]);

  const loadVersions = useCallback(async (adapterId: string | null) => {
    if (!adapterId) {
      setVersions([]);
      return;
    }
    try {
      const r = await fetch(`/api/adapters/${adapterId}/versions`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const d = await r.json();
      setVersions(d.items ?? []);
    } catch {
      setVersions([]);
    }
  }, []);

  useEffect(() => {
    loadAdapters();
  }, [loadAdapters, streamTick]);

  useEffect(() => {
    loadVersions(selectedId);
  }, [selectedId, loadVersions, streamTick]);

  async function rollback() {
    if (!selectedId) return;
    setBusy(true);
    try {
      const res = await fetch(`/api/adapters/${selectedId}/rollback`, { method: "POST" });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Rollback failed (HTTP ${res.status})`);
      }
      onNotify("Adapter rolled back to previous verified version.");
      await loadAdapters();
      await loadVersions(selectedId);
    } catch (err) {
      onError(String(err));
    } finally {
      setBusy(false);
    }
  }

  const active = versions.find((v) => v.status === "active") ?? versions[0];

  return (
    <div className="dg-stack">
      <div className="dg-card">
        <div className="dg-card-head">
          <h2>Adapter Registry ({adapters.length})</h2>
          {active && active.version_no > 1 && (
            <button className="dg-btn dg-btn-warn" disabled={busy} onClick={rollback}>
              Roll Back Active Adapter
            </button>
          )}
        </div>
        <div className="dg-actions">
          {adapters.map((a) => (
            <button
              key={a.id}
              className={`dg-chip ${selectedId === a.id ? "dg-chip-active" : ""}`}
              onClick={() => setSelectedId(a.id)}
            >
              {a.event_type} · v{a.active_version_no ?? 1} · {a.origin ?? "human"}
            </button>
          ))}
        </div>
      </div>

      {versions.length > 0 && (
        <div className="dg-card">
          <h3>Version History</h3>
          <div className="dg-table-wrap">
            <table className="dg-table">
              <thead>
                <tr>
                  <th>Version</th>
                  <th>Status</th>
                  <th>Origin</th>
                  <th>Risk</th>
                  <th>PR</th>
                </tr>
              </thead>
              <tbody>
                {versions.map((v) => (
                  <tr key={v.id}>
                    <td className="dg-mono">v{v.version_no}</td>
                    <td>
                      <span
                        className={`dg-badge ${
                          v.status === "active"
                            ? "dg-badge-delivered"
                            : v.status === "rolled_back"
                              ? "dg-badge-dead"
                              : "dg-badge-held"
                        }`}
                      >
                        {v.status}
                      </span>
                    </td>
                    <td>{v.origin}</td>
                    <td>{v.risk_tier}</td>
                    <td>
                      {v.pr_url ? (
                        <a href={v.pr_url} target="_blank" rel="noreferrer" className="dg-blue">
                          View PR
                        </a>
                      ) : (
                        "Local Bundle"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {active && (
        <div className="dg-card">
          <h3>Active Mapping (v{active.version_no})</h3>
          <div className="dg-split">
            <div>
              <h4>Declarative DSL (`driftgate.map/1`)</h4>
              <pre className="dg-pre">{JSON.stringify(active.mapping, null, 2)}</pre>
            </div>
            <div>
              <h4>Rendered Typed Python Adapter (V11 Verified)</h4>
              <pre className="dg-pre">
                {active.rendered_code || "Baseline v1 uses declarative DSL directly."}
              </pre>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
