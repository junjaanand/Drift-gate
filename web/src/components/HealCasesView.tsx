import { useCallback, useEffect, useState } from "react";
import type { HealCaseDetail, HealCaseSummary } from "../types";

interface Props {
  cases: HealCaseSummary[];
  selectedId: string | null;
  streamTick: number;
  onSelect: (id: string | null) => void;
  onRefresh: () => void;
  onError: (msg: string) => void;
  onNotify: (msg: string) => void;
}

const RETRY_HINTS = [
  "Keep v1 integer minor-unit compatibility with int_passthrough: true",
  "Preserve identity enum_map values so golden v1 payloads pass V4",
  "Support both epoch_ms and iso8601 in parse_datetime formats",
];

function DiffViewer({ diff }: { diff: string }) {
  if (!diff.trim()) {
    return <pre className="dg-pre dg-muted">No mapping diff generated yet.</pre>;
  }
  return (
    <pre className="dg-pre">
      {diff.split("\n").map((line, idx) => {
        const cls = line.startsWith("+") && !line.startsWith("+++")
          ? "dg-diff-add"
          : line.startsWith("-") && !line.startsWith("---")
            ? "dg-diff-del"
            : "";
        return (
          <span key={idx} className={cls}>
            {line}
            {"\n"}
          </span>
        );
      })}
    </pre>
  );
}

export function HealCasesView({
  cases,
  selectedId,
  streamTick,
  onSelect,
  onRefresh,
  onError,
  onNotify,
}: Props) {
  const [detail, setDetail] = useState<HealCaseDetail | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const [retryOpen, setRetryOpen] = useState(false);
  const [retryNote, setRetryNote] = useState("");
  const [artifactTab, setArtifactTab] = useState<"diff" | "codegen" | "pr">("diff");

  const loadDetail = useCallback(async (cid: string | null) => {
    if (!cid) {
      setDetail(null);
      return;
    }
    try {
      const r = await fetch(`/api/heal-cases/${cid}`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      setDetail(await r.json());
    } catch {
      setDetail(null);
    }
  }, []);

  useEffect(() => {
    if (!selectedId && cases.length > 0) {
      onSelect(cases[0].id);
      return;
    }
    loadDetail(selectedId);
  }, [selectedId, cases, onSelect, loadDetail, streamTick]);

  async function runAction(action: "approve" | "reject" | "rollback" | "retry", note?: string) {
    if (!detail) return;
    setActionBusy(true);
    try {
      const body = action === "retry" ? JSON.stringify({ note: note?.trim() || null }) : undefined;
      const res = await fetch(`/api/heal-cases/${detail.id}/${action}`, {
        method: "POST",
        headers: body ? { "Content-Type": "application/json" } : undefined,
        body,
      });
      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}));
        throw new Error(errBody.detail || `Action '${action}' failed (HTTP ${res.status})`);
      }
      setRetryOpen(false);
      setRetryNote("");
      onNotify(`Heal case ${detail.id.slice(0, 8)}: ${action} succeeded.`);
      onRefresh();
      await loadDetail(detail.id);
    } catch (err) {
      onError(String(err));
    } finally {
      setActionBusy(false);
    }
  }

  return (
    <div className="dg-stack">
      <div className="dg-card">
        <div className="dg-card-head">
          <h2>Heal Cases ({cases.length})</h2>
          <span className="dg-muted">Single-flight drift remediation &amp; verification state machines</span>
        </div>
        {cases.length === 0 ? (
          <p className="dg-muted" style={{ margin: 0 }}>
            No heal cases yet. Trigger the <strong>Autopilot Demo</strong> on Mission Control or any
            drift scenario in <strong>Chaos Lab</strong>.
          </p>
        ) : (
          <div className="dg-actions">
            {cases.map((c) => (
              <button
                key={c.id}
                className={`dg-chip ${selectedId === c.id ? "dg-chip-active" : ""}`}
                onClick={() => onSelect(c.id)}
              >
                {c.event_type} · {c.state} · {c.risk_tier ?? "—"}
              </button>
            ))}
          </div>
        )}
      </div>

      {detail && (
        <>
          <div className="dg-card">
            <div className="dg-card-head">
              <div>
                <h2>
                  Case {detail.id.slice(0, 8)} · {detail.event_type}
                </h2>
                <span className="dg-muted">
                  State: <strong>{detail.state}</strong> · Risk:{" "}
                  <strong>{detail.risk_tier ?? "—"}</strong> · Path:{" "}
                  <strong>{detail.resolver_path ?? "analyzing"}</strong> · Iteration{" "}
                  {detail.iteration}/3
                </span>
              </div>
              <div className="dg-actions">
                {detail.state === "AWAITING_APPROVAL" && (
                  <>
                    <button
                      className="dg-btn dg-btn-success"
                      disabled={actionBusy}
                      onClick={() => runAction("approve")}
                    >
                      Approve &amp; Activate
                    </button>
                    <button
                      className="dg-btn"
                      disabled={actionBusy}
                      onClick={() => setRetryOpen((v) => !v)}
                    >
                      Ask Author to Retry
                    </button>
                    <button
                      className="dg-btn dg-btn-danger"
                      disabled={actionBusy}
                      onClick={() => runAction("reject")}
                    >
                      Reject
                    </button>
                  </>
                )}
                {detail.state === "ESCALATED" && (
                  <button
                    className="dg-btn dg-btn-primary"
                    disabled={actionBusy}
                    onClick={() => setRetryOpen((v) => !v)}
                  >
                    Retry with Guidance Note
                  </button>
                )}
                {(detail.state === "draining" || detail.state === "resolved") && (
                  <button
                    className="dg-btn dg-btn-warn"
                    disabled={actionBusy}
                    onClick={() => runAction("rollback")}
                  >
                    Roll Back
                  </button>
                )}
                {detail.candidate && (
                  <a
                    className="dg-btn"
                    href={`/api/heal-cases/${detail.id}/patch.diff`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Download .diff
                  </a>
                )}
              </div>
            </div>

            {retryOpen && (
              <div className="dg-retry-box">
                <div className="dg-label" style={{ marginBottom: "0.45rem" }}>
                  Operator Guidance for Next LLM Author Iteration
                </div>
                <div className="dg-actions" style={{ marginBottom: "0.5rem" }}>
                  {RETRY_HINTS.map((h) => (
                    <button
                      key={h}
                      type="button"
                      className="dg-chip"
                      onClick={() => setRetryNote(h)}
                    >
                      {h}
                    </button>
                  ))}
                </div>
                <div className="dg-actions">
                  <input
                    className="dg-input"
                    style={{ flex: 1, minWidth: 240 }}
                    placeholder="Optional hint or constraint for Author..."
                    value={retryNote}
                    onChange={(e) => setRetryNote(e.target.value)}
                  />
                  <button
                    className="dg-btn dg-btn-primary"
                    disabled={actionBusy}
                    onClick={() => runAction("retry", retryNote)}
                  >
                    Send Retry
                  </button>
                  <button
                    className="dg-btn"
                    type="button"
                    onClick={() => setRetryOpen(false)}
                  >
                    Cancel
                  </button>
                </div>
              </div>
            )}

            {detail.escalation_reason && (
              <div className="dg-error" style={{ margin: "0 0 0.75rem" }}>
                <span>{detail.escalation_reason}</span>
              </div>
            )}

            <div className="dg-stepper">
              {detail.steps.map((s) => (
                <div key={s.seq} className={`dg-step dg-step-${s.status}`}>
                  <div className="dg-node-title">
                    #{s.seq} {s.node} ({s.status})
                  </div>
                  <div className="dg-node-sub">{s.summary}</div>
                  {s.error && (
                    <div className="dg-red" style={{ fontSize: "0.75rem", marginTop: "0.35rem" }}>
                      {s.error}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>

          {(detail.redaction || detail.doc_analysis?.checked_url) && (
            <div className="dg-split">
              {detail.redaction && (
                <div className="dg-card">
                  <div className="dg-card-head">
                    <h3>PII Shield Audit (Pre-LLM Scrubbing)</h3>
                    <span className="dg-badge dg-badge-delivered">
                      {detail.redaction.changes.length} fields scrubbed
                    </span>
                  </div>
                  {detail.redaction.changes.length > 0 ? (
                    <div className="dg-table-wrap">
                      <table className="dg-table">
                        <thead>
                          <tr>
                            <th>Path</th>
                            <th>Raw Input</th>
                            <th>Sent to Groq</th>
                          </tr>
                        </thead>
                        <tbody>
                          {detail.redaction.changes.map((c, idx) => (
                            <tr key={idx}>
                              <td className="dg-mono">{c.path}</td>
                              <td className="dg-mono dg-amber">{c.before}</td>
                              <td className="dg-mono dg-green">{c.after}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <p className="dg-muted" style={{ margin: 0 }}>
                      Numeric/structural values preserved; identifiers tokenized safely before prompt.
                    </p>
                  )}
                </div>
              )}

              {detail.doc_analysis?.checked_url && (
                <div className="dg-card">
                  <div className="dg-card-head">
                    <h3>BM25 Doc Analyst</h3>
                    <span
                      className={`dg-badge ${
                        detail.doc_analysis.agrees
                          ? "dg-badge-delivered"
                          : detail.doc_analysis.docs_mismatch
                            ? "dg-badge-quarantined"
                            : "dg-badge-held"
                      }`}
                    >
                      {detail.doc_analysis.agrees
                        ? "Confirmed by Docs"
                        : detail.doc_analysis.docs_mismatch
                          ? "Undocumented Drift (+Risk)"
                          : "Checked"}
                    </span>
                  </div>
                  <div className="dg-muted dg-mono" style={{ fontSize: "0.76rem", marginBottom: "0.45rem" }}>
                    {detail.doc_analysis.checked_url}
                  </div>
                  {detail.doc_analysis.error ? (
                    <p className="dg-red">{detail.doc_analysis.error}</p>
                  ) : detail.doc_analysis.top_chunks.length > 0 ? (
                    <ul className="dg-timeline">
                      {detail.doc_analysis.top_chunks.map((ch, idx) => (
                        <li key={idx} className="dg-mono">
                          • {ch}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="dg-muted" style={{ margin: 0 }}>
                      No matching changelog snippets found.
                    </p>
                  )}
                </div>
              )}
            </div>
          )}

          {detail.drift_report && (
            <div className="dg-card">
              <h3>
                Drift Report ({detail.affected_count} affected · fp{" "}
                <span className="dg-mono">{detail.drift_report.fingerprint.slice(0, 12)}</span>)
              </h3>
              <div className="dg-split">
                <div>
                  <h4 className="dg-red">Missing / Type-Drifted Fields</h4>
                  <pre className="dg-pre">
                    {JSON.stringify(
                      {
                        missing_fields: detail.drift_report.missing_fields,
                        type_changed: detail.drift_report.type_changed ?? [],
                      },
                      null,
                      2,
                    )}
                  </pre>
                </div>
                <div>
                  <h4 className="dg-green">Observed New Paths</h4>
                  <pre className="dg-pre">
                    {JSON.stringify(detail.drift_report.added_paths, null, 2)}
                  </pre>
                </div>
              </div>
            </div>
          )}

          {detail.candidate && (
            <div className="dg-card">
              <div className="dg-card-head">
                <h3>
                  Verified Patch &amp; Artifacts (v{detail.candidate.version_no} ·{" "}
                  {detail.candidate.origin})
                </h3>
                <div className="dg-actions">
                  <button
                    className={`dg-chip ${artifactTab === "diff" ? "dg-chip-active" : ""}`}
                    onClick={() => setArtifactTab("diff")}
                  >
                    Mapping Diff &amp; Evidence
                  </button>
                  <button
                    className={`dg-chip ${artifactTab === "codegen" ? "dg-chip-active" : ""}`}
                    onClick={() => setArtifactTab("codegen")}
                  >
                    Python Adapter + Pytest (V11)
                  </button>
                  <button
                    className={`dg-chip ${artifactTab === "pr" ? "dg-chip-active" : ""}`}
                    onClick={() => setArtifactTab("pr")}
                  >
                    PR Bundle &amp; Replay Report
                  </button>
                </div>
              </div>

              {artifactTab === "diff" && (
                <div className="dg-stack">
                  <DiffViewer diff={detail.candidate.patch_diff ?? ""} />
                  <div className="dg-table-wrap">
                    <table className="dg-table">
                      <thead>
                        <tr>
                          <th>Canonical Field</th>
                          <th>Candidate Paths (Additive)</th>
                          <th>Transforms</th>
                          <th>Evidence</th>
                        </tr>
                      </thead>
                      <tbody>
                        {Object.entries(detail.candidate.mapping.fields).map(([fname, spec]) => {
                          const ev = detail.evidence?.[fname];
                          return (
                            <tr key={fname}>
                              <td className="dg-mono">{fname}</td>
                              <td className="dg-mono">{spec.from.join(" → ")}</td>
                              <td className="dg-mono">
                                {spec.transforms ? JSON.stringify(spec.transforms) : "identity"}
                              </td>
                              <td>
                                {ev ? (
                                  <span className="dg-badge dg-badge-delivered">
                                    {ev.origin} · {ev.score}
                                  </span>
                                ) : (
                                  <span className="dg-muted">unchanged</span>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {artifactTab === "codegen" && (
                <div className="dg-split">
                  <div>
                    <h4>Rendered Python Adapter (V11 Byte-Equivalent)</h4>
                    <pre className="dg-pre">{detail.candidate.rendered_code || "—"}</pre>
                  </div>
                  <div>
                    <h4>Generated Pytest Suite</h4>
                    <pre className="dg-pre">{detail.candidate.rendered_tests || "—"}</pre>
                  </div>
                </div>
              )}

              {artifactTab === "pr" && detail.pr_bundle && (
                <div className="dg-stack">
                  <div className="dg-actions">
                    <span className="dg-badge dg-badge-held">
                      Branch: {detail.pr_bundle.branch}
                    </span>
                    <span className="dg-badge dg-badge-delivered">
                      Outbox: {detail.pr_bundle.outbox_status}
                    </span>
                    {detail.candidate.pr_url && (
                      <a
                        className="dg-btn dg-btn-primary"
                        href={detail.candidate.pr_url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Open Live GitHub PR
                      </a>
                    )}
                  </div>
                  <div className="dg-muted dg-mono" style={{ fontSize: "0.76rem" }}>
                    Files: {detail.pr_bundle.mapping_path} · {detail.pr_bundle.adapter_path} ·{" "}
                    {detail.pr_bundle.tests_path} · REPLAY_REPORT.md
                  </div>
                  <pre className="dg-pre">{detail.pr_bundle.replay_report_md}</pre>
                </div>
              )}
            </div>
          )}

          {detail.candidate?.verification && (
            <div className="dg-card">
              <div className="dg-card-head">
                <h3>
                  Subprocess Verification ({detail.candidate.verification.coverage.mapped_ok}/
                  {detail.candidate.verification.coverage.payloads} payloads ·{" "}
                  {detail.candidate.verification.sandbox.wall_ms}ms sandbox)
                </h3>
                <span className="dg-badge dg-badge-held">
                  Risk {detail.candidate.verification.risk_tier}:{" "}
                  {detail.candidate.verification.risk_reasons.join(", ")}
                </span>
              </div>

              <div className="dg-actions" style={{ marginBottom: "0.75rem" }}>
                {detail.candidate.verification.checks.map((ck) => (
                  <span
                    key={ck.id}
                    className={`dg-badge ${
                      ck.result === "pass"
                        ? "dg-badge-delivered"
                        : ck.result === "warn"
                          ? "dg-badge-quarantined"
                          : "dg-badge-dead"
                    }`}
                    title={ck.detail || ""}
                  >
                    {ck.id}: {ck.result}
                    {ck.golden ? ` (${ck.golden.identical}/${ck.golden.samples})` : ""}
                    {ck.coverage !== undefined ? ` (${Math.round(ck.coverage * 100)}%)` : ""}
                  </span>
                ))}
              </div>

              {detail.candidate.verification.sample_pairs.length > 0 && (
                <div className="dg-split">
                  <div>
                    <h4>Before (Raw Drifted Sample #1)</h4>
                    <pre className="dg-pre">
                      {JSON.stringify(detail.candidate.verification.sample_pairs[0].raw, null, 2)}
                    </pre>
                  </div>
                  <div>
                    <h4>After (Verified Canonical Output)</h4>
                    <pre className="dg-pre">
                      {JSON.stringify(
                        detail.candidate.verification.sample_pairs[0].canonical,
                        null,
                        2,
                      )}
                    </pre>
                  </div>
                </div>
              )}
            </div>
          )}

          {(detail.state === "draining" || detail.state === "resolved") && (
            <div className="dg-card">
              <h3>Ordered Drain Progress</h3>
              <div className="dg-progress-track" style={{ marginBottom: "0.45rem" }}>
                <div
                  className="dg-progress-fill"
                  style={{
                    width: `${
                      detail.drain_total > 0
                        ? Math.round((detail.drained / detail.drain_total) * 100)
                        : 100
                    }%`,
                  }}
                />
              </div>
              <p className="dg-mono" style={{ margin: 0 }}>
                Drained {detail.drained} / {detail.drain_total} quarantined events through the
                production pipeline.
              </p>
            </div>
          )}

          {detail.llm_calls && detail.llm_calls.length > 0 && (
            <div className="dg-card">
              <h3>LLM Audit Trace ({detail.llm_calls.length} calls)</h3>
              <div className="dg-table-wrap">
                <table className="dg-table">
                  <thead>
                    <tr>
                      <th>Status</th>
                      <th>Model</th>
                      <th>Tokens (In/Out)</th>
                      <th>Latency</th>
                      <th>Cache</th>
                      <th>Error / Summary</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.llm_calls.map((lc) => (
                      <tr key={lc.id}>
                        <td>
                          <span
                            className={`dg-badge ${
                              lc.ok === false ? "dg-badge-dead" : "dg-badge-delivered"
                            }`}
                          >
                            {lc.ok === false ? "FAILED" : "OK"}
                          </span>
                        </td>
                        <td className="dg-mono">{lc.model}</td>
                        <td className="dg-mono">
                          {lc.tokens_in} / {lc.tokens_out}
                        </td>
                        <td className="dg-mono">{lc.latency_ms} ms</td>
                        <td>{lc.cache_hit ? "HIT" : "MISS"}</td>
                        <td className={lc.error ? "dg-red dg-mono" : "dg-muted"}>
                          {lc.error || "Structured patch validated"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
