export function JudgeGuideView({
  onNavigate,
}: {
  onNavigate: (tab: "flow" | "heal" | "sources" | "chaos" | "proof") => void;
}) {
  return (
    <div className="dg-stack">
      <div className="dg-card">
        <h2>Evaluate DriftGate in 3 Minutes</h2>
        <p className="dg-muted">
          Your browser automatically booted an isolated ephemeral workspace. Everything below hits the real FastAPI ingress, PostgreSQL queue/state machine, isolated subprocess verifier, Groq AI Author, and downstream ledger.
        </p>
        <ol style={{ lineHeight: 1.7 }}>
          <li>
            <strong>1-Click Guided Autopilot (20s):</strong> On <strong>Mission Control</strong>,
            click <code>▶ Run Autopilot Demo (Groq AI)</code> (or <code>▶ Run 0-LLM Heuristic Demo</code>).
            Watch baseline <code>v1</code> events seed golden history before breaking drift hits,
            quarantining with 0 loss.
          </li>
          <li>
            <strong>Inspect PII Shield, Diff &amp; V1–V11 Proof (30s):</strong> Right inside{" "}
            <strong>Mission Control</strong> (or <strong>Heal Cases</strong>), verify redacted
            payloads sent to Groq, Doc Analyst changelog confirmation, mapped diff lines, and
            subprocess verification checks.
          </li>
          <li>
            <strong>Approve &amp; Converge (20s):</strong> Click <code>Approve &amp; Drain</code>.
            Watch quarantined events replay in entity order until conservation equals{" "}
            <code>100%</code>.
          </li>
          <li>
            <strong>Connect a Real Webhook Stream (45s):</strong> Open{" "}
            <strong>+ Connect Source</strong>, choose Stripe / GitHub / Shopify (or custom JSON
            Schema), and fire healthy + drifted signed payloads through the real pipeline and
            inspect signed canonical sink deliveries.
          </li>
          <li>
            <strong>Explore Kill Switch &amp; Benchmark Proof (45s):</strong> In{" "}
            <strong>Chaos Lab</strong>, toggle <code>LLM: OFF</code> or run{" "}
            <code>S3</code>/<code>S8</code>. Check <strong>Proof &amp; Eval</strong> for live Groq
            + offline <code>M1–M9</code> fault-injection results.
          </li>
        </ol>
        <div className="dg-actions">
          <button className="dg-btn dg-btn-primary" onClick={() => onNavigate("flow")}>
            Go to Mission Control
          </button>
          <button className="dg-btn" onClick={() => onNavigate("sources")}>
            + Connect Source
          </button>
          <button className="dg-btn" onClick={() => onNavigate("heal")}>
            Open Heal Cases
          </button>
          <button className="dg-btn" onClick={() => onNavigate("chaos")}>
            Open Chaos Lab
          </button>
          <button className="dg-btn" onClick={() => onNavigate("proof")}>
            View Proof &amp; Eval
          </button>
        </div>
      </div>

      <div className="dg-card">
        <h3>What Is Real vs. Simulated</h3>
        <div className="dg-split">
          <div>
            <h4 className="dg-green">Real Production Engine</h4>
            <ul>
              <li>Exact-byte HMAC-SHA256 ingress &amp; replay dedup</li>
              <li>PostgreSQL 16 FOR UPDATE SKIP LOCKED leases &amp; LISTEN/NOTIFY SSE</li>
              <li>Pure declarative DSL (driftgate.map/1) + Cartographer Hungarian matcher</li>
              <li>Subprocess verification sandbox (V1–V11), Risk Tiers (R0–R4), GitHub PR outbox</li>
            </ul>
          </div>
          <div>
            <h4 className="dg-amber">Simulated (Clearly Labeled)</h4>
            <ul>
              <li>PayFlow upstream vendor &amp; switchable drift scenarios (S1–S11)</li>
              <li>Consumer Demo Ledger &amp; fault storm toggles (429/503/422)</li>
            </ul>
          </div>
        </div>
      </div>
    </div>
  );
}
