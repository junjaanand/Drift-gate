import { useEffect, useState } from "react";

interface ProofResponse {
  llm_status?: {
    configured: boolean;
    provider: string;
    primary_model: string;
    fallback_model: string;
  };
  live_aggregates: {
    total_cases: number;
    heuristic_cases: number;
    llm_cases: number;
    resolved_cases: number;
    total_llm_micros: number;
  };
  eval_results: {
    generated_at: string;
    environment: { platform: string; python: string; cpu_count: number; note: string };
    scenarios: Array<{
      llm_mode: string;
      scenario: string;
      seeds: number;
      healed: number;
      llm_free_heals: number;
      escalated: number;
      false_positives: number;
      regression_escapes: number;
      avg_ms: number;
    }>;
    mutants: Array<{ id: string; description: string; caught: boolean }>;
  } | null;
}

export function ProofView() {
  const [proof, setProof] = useState<ProofResponse | null>(null);
  const [modeFilter, setModeFilter] = useState<string>("all");

  useEffect(() => {
    fetch("/api/proof")
      .then((r) => (r.ok ? r.json() : null))
      .then(setProof)
      .catch(() => setProof(null));
  }, []);

  const live = proof?.live_aggregates;
  const evalData = proof?.eval_results;
  const llm = proof?.llm_status;
  const availableModes = Array.from(new Set((evalData?.scenarios ?? []).map((s) => s.llm_mode)));
  const rows = (evalData?.scenarios ?? []).filter(
    (row) => modeFilter === "all" || row.llm_mode === modeFilter,
  );

  return (
    <div className="dg-stack">
      <div className="dg-kpi-grid">
        <div className="dg-card">
          <div className="dg-label">Recorded Heal Cases</div>
          <div className="dg-kpi">{live?.total_cases ?? 0}</div>
        </div>
        <div className="dg-card">
          <div className="dg-label">0-LLM Heuristic Heals</div>
          <div className="dg-kpi dg-green">{live?.heuristic_cases ?? 0}</div>
        </div>
        <div className="dg-card">
          <div className="dg-label">AI-Authored Heals</div>
          <div className="dg-kpi dg-blue">{live?.llm_cases ?? 0}</div>
        </div>
        <div className="dg-card">
          <div className="dg-label">Resolved Cases</div>
          <div className="dg-kpi dg-green">{live?.resolved_cases ?? 0}</div>
        </div>
        <div className="dg-card">
          <div className="dg-label">Active LLM Runtime</div>
          <div style={{ marginTop: "0.35rem", fontWeight: 600 }}>
            {llm ? (
              <span className={llm.configured ? "dg-green" : "dg-amber"}>
                {llm.provider} · {llm.primary_model}
              </span>
            ) : (
              "—"
            )}
          </div>
          <div className="dg-muted" style={{ fontSize: "0.75rem", marginTop: "0.2rem" }}>
            {llm?.configured ? "API key active" : "Heuristic-only fallback"}
          </div>
        </div>
      </div>

      {evalData ? (
        <>
          <div className="dg-card">
            <div className="dg-card-head">
              <div>
                <h3>Reproducible Evaluation Matrix (`make eval` · S1–S9)</h3>
                <p className="dg-muted" style={{ margin: "0.25rem 0 0" }}>
                  {evalData.environment.note}
                </p>
              </div>
              <div className="dg-actions">
                <button
                  className={`dg-chip ${modeFilter === "all" ? "dg-chip-active" : ""}`}
                  onClick={() => setModeFilter("all")}
                >
                  All Modes
                </button>
                {availableModes.map((m) => (
                  <button
                    key={m}
                    className={`dg-chip ${modeFilter === m ? "dg-chip-active" : ""}`}
                    onClick={() => setModeFilter(m)}
                  >
                    {m === "live"
                      ? "Live AI (Groq)"
                      : m === "off"
                        ? "Kill Switch (off)"
                        : "CI Cassette"}
                  </button>
                ))}
              </div>
            </div>

            <div className="dg-table-wrap">
              <table className="dg-table">
                <thead>
                  <tr>
                    <th>LLM Mode</th>
                    <th>Scenario</th>
                    <th>Healed</th>
                    <th>0-LLM Heals</th>
                    <th>Escalated</th>
                    <th>False Positives</th>
                    <th>Regressions</th>
                    <th>Avg Latency</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row, idx) => (
                    <tr key={idx}>
                      <td>
                        <span
                          className={`dg-badge ${
                            row.llm_mode === "live"
                              ? "dg-badge-delivered"
                              : row.llm_mode === "off"
                                ? "dg-badge-quarantined"
                                : "dg-badge-held"
                          }`}
                        >
                          {row.llm_mode}
                        </span>
                      </td>
                      <td className="dg-mono">{row.scenario}</td>
                      <td className="dg-mono">
                        {row.healed}/{row.seeds}
                      </td>
                      <td className="dg-mono">{row.llm_free_heals}</td>
                      <td className="dg-mono">{row.escalated}</td>
                      <td className="dg-mono">{row.false_positives}</td>
                      <td className={row.regression_escapes === 0 ? "dg-green dg-mono" : "dg-red dg-mono"}>
                        {row.regression_escapes}
                      </td>
                      <td className="dg-mono">{row.avg_ms} ms</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="dg-card">
            <div className="dg-card-head">
              <h3>Verifier Mutation Suite (M1–M9 Fault Injection)</h3>
              <span className="dg-badge dg-badge-delivered">
                {evalData.mutants.filter((m) => m.caught).length}/{evalData.mutants.length} Mutants Caught
              </span>
            </div>
            <div className="dg-actions">
              {evalData.mutants.map((m) => (
                <span
                  key={m.id}
                  className={`dg-badge ${m.caught ? "dg-badge-delivered" : "dg-badge-dead"}`}
                >
                  {m.id}: {m.caught ? "CAUGHT" : "ESCAPED"} — {m.description}
                </span>
              ))}
            </div>
          </div>
        </>
      ) : (
        <div className="dg-card">
          <p className="dg-muted">Run `make eval` to populate docs/eval/results.json.</p>
        </div>
      )}
    </div>
  );
}
