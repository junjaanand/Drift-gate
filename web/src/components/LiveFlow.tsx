import { useState } from "react";
import type { EventItem, HealCaseDetail, HealCaseSummary, OverviewResponse } from "../types";

interface Props {
  overview: OverviewResponse | null;
  events: EventItem[];
  healCases: HealCaseSummary[];
  activeCaseDetail: HealCaseDetail | null;
  busy: boolean;
  onEmit: (scenario: string, count: number) => Promise<boolean | void>;
  onReset: () => Promise<void>;
  onApproveCase: (caseId: string) => Promise<void>;
  onRejectCase: (caseId: string) => Promise<void>;
  onOpenCase: (caseId: string) => void;
  onNavigate: (tab: "events" | "heal" | "sources" | "chaos" | "proof" | "guide") => void;
}

function formatUsd(cents: number): string {
  return `$${(cents / 100).toFixed(2)}`;
}

export function LiveFlow({
  overview,
  events,
  healCases,
  activeCaseDetail,
  busy,
  onEmit,
  onReset,
  onApproveCase,
  onRejectCase,
  onOpenCase,
  onNavigate,
}: Props) {
  const [tourStage, setTourStage] = useState<string | null>(null);
  const [tourBusy, setTourBusy] = useState(false);

  const l = overview?.ledger;
  const accounted = l
    ? l.delivered + l.quarantined + l.held + l.processing + l.received + l.dead
    : 0;
  const conserved = l ? l.emitted === accounted : true;

  async function runGuidedAutopilot(driftScenario: "s1_rename_nest" | "s2_type_change") {
    setTourBusy(true);
    try {
      setTourStage("1/3 · Emitting 3x Healthy v1 webhooks to build Golden Regression Corpus...");
      const ok1 = await onEmit("v1", 3);
      if (ok1 === false) {
        setTourStage(null);
        return;
      }
      await new Promise((r) => setTimeout(r, 1600));
      setTourStage(
        driftScenario === "s2_type_change"
          ? "2/3 · Shipping Breaking v2 Drift (amount cents → decimal string) for Groq AI + V1-V11 Sandbox..."
          : "2/3 · Shipping Breaking v2 Drift (renames + nesting) for 0-LLM Cartographer + V1-V11 Sandbox...",
      );
      const ok2 = await onEmit(driftScenario, 3);
      if (ok2 === false) {
        setTourStage(null);
        return;
      }
      setTourStage(
        "3/3 · Quarantine locked at 0 loss. Inspect synthesized patch on the right and click Approve & Drain!",
      );
    } finally {
      setTourBusy(false);
    }
  }

  const isBusy = busy || tourBusy;
  const activeCase = activeCaseDetail ?? null;
  const openCount = healCases.filter((c) => c.state !== "resolved" && c.state !== "closed").length;

  return (
    <div className="dg-stack">
      <section className="dg-kpi-grid">
        <div className="dg-card">
          <div className="dg-label">Emitted</div>
          <div className="dg-kpi">{l?.emitted ?? 0}</div>
        </div>
        <div className="dg-card">
          <div className="dg-label">Delivered</div>
          <div className="dg-kpi dg-green">{l?.delivered ?? 0}</div>
        </div>
        <div className="dg-card">
          <div className="dg-label">Quarantined (Zero Loss)</div>
          <div className="dg-kpi dg-amber">{l?.quarantined ?? 0}</div>
        </div>
        <div className="dg-card">
          <div className="dg-label">Held (Causal Order)</div>
          <div className="dg-kpi dg-blue">{l?.held ?? 0}</div>
        </div>
        <div className="dg-card">
          <div className="dg-label">Consumer Ledger Revenue</div>
          <div className="dg-kpi dg-green">{formatUsd(l?.consumer_revenue_cents ?? 0)}</div>
        </div>
      </section>

      <section className="dg-card dg-card-highlight">
        <div className="dg-card-head">
          <div>
            <h2>Mission Control · Self-Healing Pipeline</h2>
            <div className="dg-muted" style={{ marginTop: "0.2rem" }}>
              Heuristic-first Cartographer + PII-scrubbed Groq AI + Isolated `V1–V11` Subprocess Verifier
            </div>
          </div>
          <div className="dg-actions">
            <button
              className="dg-btn dg-btn-success"
              disabled={isBusy}
              onClick={() => runGuidedAutopilot("s2_type_change")}
            >
              ▶ Run Autopilot Demo (Groq AI)
            </button>
            <button
              className="dg-btn dg-btn-primary"
              disabled={isBusy}
              onClick={() => runGuidedAutopilot("s1_rename_nest")}
            >
              ▶ Run 0-LLM Heuristic Demo
            </button>
            <button className="dg-btn" disabled={isBusy} onClick={() => onEmit("v1", 3)}>
              + 3x Healthy v1
            </button>
            <button
              className="dg-btn dg-btn-warn"
              disabled={isBusy}
              onClick={() => onEmit("s8_hostile_injection", 3)}
            >
              Attack (S8 Injection)
            </button>
            <button className="dg-btn" disabled={isBusy} onClick={() => onNavigate("sources")}>
              + Connect Real Webhook
            </button>
            <button className="dg-btn" disabled={isBusy} onClick={() => onReset()}>
              Reset
            </button>
          </div>
        </div>

        {tourStage && (
          <div className="dg-toast-ok" style={{ margin: "0 0 0.85rem" }}>
            <span>
              <span className="dg-dot-live" style={{ marginRight: "0.5rem" }} />
              {tourStage}
            </span>
          </div>
        )}

        <div className="dg-flow">
          <div className={`dg-node ${(l?.emitted ?? 0) > 0 ? "dg-node-healthy" : ""}`}>
            <div className="dg-node-title">1. Signed Ingress</div>
            <div className="dg-node-sub">Exact-byte HMAC + Dedup</div>
            <div className="dg-node-count">{l?.emitted ?? 0} persisted</div>
          </div>
          <div className="dg-arrow">→</div>
          <div className={`dg-node ${(l?.quarantined ?? 0) > 0 ? "dg-node-active" : ""}`}>
            <div className="dg-node-title">2. Contract Gate</div>
            <div className="dg-node-sub">DSL + StrictInt + Invariants</div>
            <div className="dg-node-count dg-amber">{l?.quarantined ?? 0} quarantined</div>
          </div>
          <div className="dg-arrow">→</div>
          <div className={`dg-node ${openCount > 0 ? "dg-node-active" : ""}`}>
            <div className="dg-node-title">3. Heal Agent + Sandbox</div>
            <div className="dg-node-sub">Cartographer / Groq + V1–V11</div>
            <div className="dg-node-count dg-blue">
              {openCount} open · {overview?.heal_cases.resolved ?? 0} resolved
            </div>
          </div>
          <div className="dg-arrow">→</div>
          <div className={`dg-node ${(l?.delivered ?? 0) > 0 ? "dg-node-healthy" : ""}`}>
            <div className="dg-node-title">4. Ordered Consumer</div>
            <div className="dg-node-sub">Re-signed + Idempotency-Key</div>
            <div className="dg-node-count dg-green">{l?.delivered ?? 0} delivered</div>
          </div>
        </div>

        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: "0.5rem",
            marginTop: "0.85rem",
            paddingTop: "0.75rem",
            borderTop: "1px solid rgba(148, 163, 184, 0.14)",
          }}
        >
          <span className="dg-mono dg-muted" style={{ fontSize: "0.78rem" }}>
            Conservation: emitted ({l?.emitted ?? 0}) = delivered ({l?.delivered ?? 0}) +
            quarantined ({l?.quarantined ?? 0}) + held ({l?.held ?? 0}) + queued (
            {(l?.received ?? 0) + (l?.processing ?? 0)}) + dead ({l?.dead ?? 0})
          </span>
          <span className={`dg-badge ${conserved ? "dg-badge-delivered" : "dg-badge-dead"}`}>
            {conserved
              ? `ZERO-LOSS CONSERVATION (${accounted}/${l?.emitted ?? 0})`
              : "ACCOUNTING MISMATCH"}
          </span>
        </div>
      </section>

      <section className="dg-mission-grid">
        <div className="dg-card">
          <div className="dg-card-head">
            <h3>Live Event Feed ({events.length})</h3>
            <button className="dg-btn" onClick={() => onNavigate("events")}>
              Inspect All Events →
            </button>
          </div>
          {events.length === 0 ? (
            <p className="dg-muted" style={{ margin: 0 }}>
              No traffic yet. Click <strong>▶ Run Autopilot Demo (Groq AI)</strong> above to stream
              v1 traffic followed by a breaking schema drift in one click.
            </p>
          ) : (
            <div className="dg-table-wrap">
              <table className="dg-table">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Type</th>
                    <th>Status</th>
                    <th>Detail</th>
                  </tr>
                </thead>
                <tbody>
                  {events.slice(0, 8).map((ev) => (
                    <tr key={ev.id} onClick={() => onNavigate("events")}>
                      <td className="dg-mono" style={{ fontSize: "0.76rem" }}>
                        {ev.external_id || ev.id.slice(0, 10)}
                      </td>
                      <td className="dg-mono" style={{ fontSize: "0.76rem" }}>
                        {ev.event_type || "unknown"}
                      </td>
                      <td>
                        <span className={`dg-badge dg-badge-${ev.status}`}>{ev.status}</span>
                      </td>
                      <td className="dg-muted" style={{ fontSize: "0.75rem" }}>
                        {ev.error?.message?.slice(0, 56) || `order=${ev.ordering_key ?? "—"}`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="dg-card">
          <div className="dg-card-head">
            <h3>Active Heal Agent Inspector</h3>
            {activeCase && (
              <button className="dg-btn" onClick={() => onOpenCase(activeCase.id)}>
                Full Audit &amp; PR Bundle →
              </button>
            )}
          </div>

          {!activeCase ? (
            <div className="dg-stack" style={{ gap: "0.65rem" }}>
              <p className="dg-muted" style={{ margin: 0 }}>
                When schema drift hits ingress, DriftGate opens a single-flight heal case:
              </p>
              <div className="dg-stepper">
                <div className="dg-step">
                  <div className="dg-node-title">0-LLM First</div>
                  <div className="dg-node-sub">
                    Hungarian + Jaro-Winkler + KS resolves renames &amp; timestamps free
                  </div>
                </div>
                <div className="dg-step">
                  <div className="dg-node-title">PII-Scrubbed AI</div>
                  <div className="dg-node-sub">
                    Groq `openai/gpt-oss-120b` handles coercions &amp; enums under path enums
                  </div>
                </div>
                <div className="dg-step">
                  <div className="dg-node-title">Subprocess Proof</div>
                  <div className="dg-node-sub">
                    Checks V1–V11 replay + V4 golden compatibility + StrictInt invariants
                  </div>
                </div>
              </div>
            </div>
          ) : (
            <div className="dg-stack" style={{ gap: "0.75rem" }}>
              <div className="dg-actions">
                <span className="dg-badge dg-badge-held">
                  Case {activeCase.id.slice(0, 8)} · {activeCase.state}
                </span>
                <span
                  className={`dg-badge ${
                    activeCase.resolver_path === "heuristic"
                      ? "dg-badge-delivered"
                      : "dg-badge-quarantined"
                  }`}
                >
                  {activeCase.resolver_path === "heuristic"
                    ? "0-LLM Cartographer"
                    : activeCase.resolver_path === "llm"
                      ? "Live AI (Groq)"
                      : "Analyzing..."}
                </span>
                {activeCase.risk_tier && (
                  <span className="dg-badge dg-badge-quarantined">
                    Risk {activeCase.risk_tier}
                  </span>
                )}
                {activeCase.redaction && (
                  <span className="dg-badge dg-badge-delivered">
                    PII Shield: {activeCase.redaction.changes.length} scrubbed
                  </span>
                )}
                {activeCase.doc_analysis?.agrees && (
                  <span className="dg-badge dg-badge-delivered">Docs Confirmed</span>
                )}
              </div>

              {activeCase.candidate?.verification && (
                <div className="dg-actions">
                  {activeCase.candidate.verification.checks.slice(0, 8).map((ck) => (
                    <span
                      key={ck.id}
                      className={`dg-badge ${
                        ck.result === "pass"
                          ? "dg-badge-delivered"
                          : ck.result === "warn"
                            ? "dg-badge-quarantined"
                            : "dg-badge-dead"
                      }`}
                    >
                      {ck.id}: {ck.result}
                    </span>
                  ))}
                </div>
              )}

              {activeCase.candidate?.patch_diff && (
                <pre className="dg-pre" style={{ maxHeight: 190, overflowY: "auto" }}>
                  {activeCase.candidate.patch_diff.split("\n").map((line, i) => {
                    const cls = line.startsWith("+") && !line.startsWith("+++")
                      ? "dg-diff-add"
                      : line.startsWith("-") && !line.startsWith("---")
                        ? "dg-diff-del"
                        : "";
                    return (
                      <span key={i} className={cls}>
                        {line}
                        {"\n"}
                      </span>
                    );
                  })}
                </pre>
              )}

              {activeCase.escalation_reason && (
                <div className="dg-red dg-mono" style={{ fontSize: "0.78rem" }}>
                  Fail-Closed: {activeCase.escalation_reason}
                </div>
              )}

              {activeCase.state === "AWAITING_APPROVAL" && (
                <div className="dg-actions">
                  <button
                    className="dg-btn dg-btn-success"
                    disabled={isBusy}
                    onClick={() => onApproveCase(activeCase.id)}
                  >
                    ✓ Approve &amp; Drain {activeCase.affected_count || "Quarantined"} Events
                  </button>
                  <button
                    className="dg-btn dg-btn-danger"
                    disabled={isBusy}
                    onClick={() => onRejectCase(activeCase.id)}
                  >
                    Reject
                  </button>
                </div>
              )}

              {(activeCase.state === "draining" || activeCase.state === "resolved") && (
                <div>
                  <div className="dg-progress-track" style={{ marginBottom: "0.35rem" }}>
                    <div
                      className="dg-progress-fill"
                      style={{
                        width: `${
                          activeCase.drain_total > 0
                            ? Math.round((activeCase.drained / activeCase.drain_total) * 100)
                            : 100
                        }%`,
                      }}
                    />
                  </div>
                  <div className="dg-mono dg-green" style={{ fontSize: "0.78rem" }}>
                    Ordered Drain: {activeCase.drained}/{activeCase.drain_total} converged
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
