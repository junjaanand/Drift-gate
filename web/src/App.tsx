import { useCallback, useEffect, useState } from "react";
import { AdaptersView } from "./components/AdaptersView";
import { ChaosConsole } from "./components/ChaosConsole";
import { EventsView } from "./components/EventsView";
import { HealCasesView } from "./components/HealCasesView";
import { JudgeGuideView } from "./components/JudgeGuideView";
import { LiveFlow } from "./components/LiveFlow";
import { ProofView } from "./components/ProofView";
import { SourcesView } from "./components/SourcesView";
import type { EventItem, HealCaseDetail, HealCaseSummary, OverviewResponse } from "./types";
import { useStream } from "./useStream";

const STORAGE_KEY = "driftgate_workspace_id";
type TabKey = "flow" | "heal" | "events" | "adapters" | "sources" | "chaos" | "proof" | "guide";

export default function App() {
  const [workspaceId, setWorkspaceId] = useState<string | null>(() =>
    sessionStorage.getItem(STORAGE_KEY),
  );
  const [tab, setTab] = useState<TabKey>("flow");
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [healCases, setHealCases] = useState<HealCaseSummary[]>([]);
  const [activeCaseDetail, setActiveCaseDetail] = useState<HealCaseDetail | null>(null);
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [streamTick, setStreamTick] = useState<number>(0);

  const bootstrap = useCallback(async () => {
    const res = await fetch("/api/demo/session", { method: "POST" });
    if (!res.ok) throw new Error("Failed to bootstrap demo workspace");
    const data = await res.json();
    sessionStorage.setItem(STORAGE_KEY, data.workspace_id);
    setWorkspaceId(data.workspace_id);
    return data.workspace_id as string;
  }, []);

  const refreshData = useCallback(async () => {
    if (!workspaceId) return;
    try {
      const ovRes = await fetch(`/api/overview?workspace_id=${encodeURIComponent(workspaceId)}`);
      if (!ovRes.ok) {
        if (ovRes.status === 404) {
          await bootstrap();
          return;
        }
        throw new Error(`Overview failed (HTTP ${ovRes.status})`);
      }
      setOverview(await ovRes.json());

      const qs = new URLSearchParams({ workspace_id: workspaceId });
      if (statusFilter) qs.set("status", statusFilter);
      const evRes = await fetch(`/api/events?${qs.toString()}`);
      if (evRes.ok) {
        const data = await evRes.json();
        setEvents(data.items ?? []);
      }

      const hcRes = await fetch(`/api/heal-cases?workspace_id=${encodeURIComponent(workspaceId)}`);
      if (hcRes.ok) {
        const data = await hcRes.json();
        const list: HealCaseSummary[] = data.items ?? [];
        setHealCases(list);
        if (list.length > 0) {
          const detRes = await fetch(`/api/heal-cases/${list[0].id}`);
          if (detRes.ok) setActiveCaseDetail(await detRes.json());
        } else {
          setActiveCaseDetail(null);
        }
      }
      setStreamTick((t) => t + 1);
    } catch (err) {
      setError(String(err));
    }
  }, [workspaceId, statusFilter, bootstrap]);

  useEffect(() => {
    if (!workspaceId) {
      bootstrap().catch((e) => setError(String(e)));
    } else {
      refreshData();
    }
  }, [workspaceId, bootstrap, refreshData]);

  useStream(workspaceId, refreshData);

  async function handleEmit(scenario: string, count: number): Promise<boolean> {
    if (!workspaceId) return false;
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/vendor/traffic", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ workspace_id: workspaceId, scenario, count }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Emit failed (HTTP ${res.status})`);
      }
      await refreshData();
      return true;
    } catch (err) {
      setError(String(err));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function handleReset() {
    if (!workspaceId) return;
    setBusy(true);
    setError(null);
    try {
      const res = await fetch(
        `/api/demo/reset?workspace_id=${encodeURIComponent(workspaceId)}`,
        { method: "POST" },
      );
      if (!res.ok) throw new Error(`Reset failed (HTTP ${res.status})`);
      const data = await res.json();
      sessionStorage.setItem(STORAGE_KEY, data.workspace_id);
      setWorkspaceId(data.workspace_id);
      setSelectedCaseId(null);
      setActiveCaseDetail(null);
      setNotice("Clean isolated workspace ready.");
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleQuickCaseAction(caseId: string, action: "approve" | "reject") {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch(`/api/heal-cases/${caseId}/${action}`, { method: "POST" });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Case ${action} failed (HTTP ${res.status})`);
      }
      setNotice(
        action === "approve"
          ? "Activated verified adapter & triggered ordered backlog drain!"
          : "Heal case rejected.",
      );
      await refreshData();
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="dg-shell">
      <div className="dg-banner">
        <span>
          <span className="dg-dot-live" style={{ marginRight: "0.45rem" }} />
          Real PostgreSQL SKIP LOCKED Queue · Isolated `V1–V11` Subprocess Verifier · Groq AI + 0-LLM Heuristics
        </span>
        <span className="dg-mono">
          Autonomy {overview?.settings?.autonomy_level ?? "L1"} · LLM{" "}
          {overview?.settings?.llm_enabled === false ? "OFF" : "ON"}
        </span>
      </div>

      <header className="dg-header">
        <div className="dg-brand">
          <div className="dg-logo-mark">DG</div>
          <div>
            <h1>DriftGate</h1>
            <span className="dg-muted">
              Self-Healing API &amp; Webhook Plane · Workspace {workspaceId?.slice(0, 8) ?? "booting…"}
            </span>
          </div>
        </div>
        <nav className="dg-nav">
          <button className={`dg-tab ${tab === "flow" ? "dg-tab-active" : ""}`} onClick={() => setTab("flow")}>
            Mission Control
          </button>
          <button className={`dg-tab ${tab === "heal" ? "dg-tab-active" : ""}`} onClick={() => setTab("heal")}>
            Heal Cases ({healCases.length})
          </button>
          <button className={`dg-tab ${tab === "events" ? "dg-tab-active" : ""}`} onClick={() => setTab("events")}>
            Events ({events.length})
          </button>
          <button className={`dg-tab ${tab === "adapters" ? "dg-tab-active" : ""}`} onClick={() => setTab("adapters")}>
            Adapters
          </button>
          <button className={`dg-tab ${tab === "sources" ? "dg-tab-active" : ""}`} onClick={() => setTab("sources")}>
            + Connect Source
          </button>
          <button className={`dg-tab ${tab === "chaos" ? "dg-tab-active" : ""}`} onClick={() => setTab("chaos")}>
            Chaos Lab
          </button>
          <button className={`dg-tab ${tab === "proof" ? "dg-tab-active" : ""}`} onClick={() => setTab("proof")}>
            Proof &amp; Eval
          </button>
          <button className={`dg-tab ${tab === "guide" ? "dg-tab-active" : ""}`} onClick={() => setTab("guide")}>
            Judge Guide
          </button>
        </nav>
      </header>

      {error && (
        <div className="dg-error">
          <span>{error}</span>
          <button className="dg-btn" onClick={() => setError(null)}>
            Dismiss
          </button>
        </div>
      )}

      {notice && (
        <div className="dg-toast-ok">
          <span>{notice}</span>
          <button className="dg-btn" onClick={() => setNotice(null)}>
            Dismiss
          </button>
        </div>
      )}

      <main className="dg-main">
        {tab === "flow" && (
          <LiveFlow
            overview={overview}
            events={events}
            healCases={healCases}
            activeCaseDetail={activeCaseDetail}
            busy={busy}
            onEmit={handleEmit}
            onReset={handleReset}
            onApproveCase={(cid) => handleQuickCaseAction(cid, "approve")}
            onRejectCase={(cid) => handleQuickCaseAction(cid, "reject")}
            onOpenCase={(cid) => {
              setSelectedCaseId(cid);
              setTab("heal");
            }}
            onNavigate={(t) => setTab(t)}
          />
        )}
        {tab === "events" && workspaceId && (
          <EventsView
            workspaceId={workspaceId}
            events={events}
            statusFilter={statusFilter}
            onFilterChange={setStatusFilter}
            onRefresh={refreshData}
          />
        )}
        {tab === "heal" && (
          <HealCasesView
            cases={healCases}
            selectedId={selectedCaseId}
            streamTick={streamTick}
            onSelect={setSelectedCaseId}
            onRefresh={refreshData}
            onError={(m) => setError(m)}
            onNotify={(m) => setNotice(m)}
          />
        )}
        {tab === "adapters" && workspaceId && (
          <AdaptersView
            workspaceId={workspaceId}
            streamTick={streamTick}
            onError={(m) => setError(m)}
            onNotify={(m) => setNotice(m)}
          />
        )}
        {tab === "sources" && workspaceId && (
          <SourcesView
            workspaceId={workspaceId}
            streamTick={streamTick}
            onRefresh={refreshData}
            onError={(m) => setError(m)}
            onNotify={(m) => setNotice(m)}
          />
        )}
        {tab === "chaos" && workspaceId && (
          <ChaosConsole
            workspaceId={workspaceId}
            settings={overview?.settings}
            busy={busy}
            onEmit={handleEmit}
            onReset={handleReset}
            onRefresh={refreshData}
            onError={(m) => setError(m)}
            onNotify={(m) => setNotice(m)}
          />
        )}
        {tab === "proof" && <ProofView />}
        {tab === "guide" && <JudgeGuideView onNavigate={(t) => setTab(t)} />}
      </main>
    </div>
  );
}
