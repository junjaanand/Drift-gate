import { useEffect, useState } from "react";
import type { EventDetail, EventItem } from "../types";

interface Props {
  workspaceId: string;
  events: EventItem[];
  statusFilter: string;
  onFilterChange: (status: string) => void;
  onRefresh: () => void;
}

const STATUSES = ["", "delivered", "quarantined", "held", "received", "dead"];

export function EventsView({ workspaceId, events, statusFilter, onFilterChange, onRefresh }: Props) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<EventDetail | null>(null);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    fetch(`/api/events/${selectedId}?workspace_id=${encodeURIComponent(workspaceId)}`)
      .then((r) => r.json())
      .then(setDetail)
      .catch(() => setDetail(null));
  }, [selectedId, workspaceId]);

  async function replayEvent(id: string) {
    await fetch(`/api/events/${id}/replay?workspace_id=${encodeURIComponent(workspaceId)}`, {
      method: "POST",
    });
    onRefresh();
    setSelectedId(id);
  }

  return (
    <div className="dg-stack">
      <div className="dg-card">
        <div className="dg-card-head">
          <h2>Events ({events.length})</h2>
          <div className="dg-actions">
            {STATUSES.map((st) => (
              <button
                key={st || "all"}
                className={`dg-chip ${statusFilter === st ? "dg-chip-active" : ""}`}
                onClick={() => onFilterChange(st)}
              >
                {st || "all"}
              </button>
            ))}
          </div>
        </div>

        <div className="dg-table-wrap">
          <table className="dg-table">
            <thead>
              <tr>
                <th>Event ID</th>
                <th>Type</th>
                <th>Status</th>
                <th>Ordering Key</th>
                <th>Attempts</th>
                <th>Error / Kind</th>
              </tr>
            </thead>
            <tbody>
              {events.length === 0 ? (
                <tr>
                  <td colSpan={6} className="dg-muted">
                    No events yet. Use Live Flow to emit PayFlow traffic.
                  </td>
                </tr>
              ) : (
                events.map((ev) => (
                  <tr
                    key={ev.id}
                    className={selectedId === ev.id ? "dg-row-active" : ""}
                    onClick={() => setSelectedId(ev.id)}
                  >
                    <td className="dg-mono">{ev.external_id || ev.id.slice(0, 12)}</td>
                    <td>{ev.event_type || "unknown"}</td>
                    <td>
                      <span className={`dg-badge dg-badge-${ev.status}`}>{ev.status}</span>
                    </td>
                    <td className="dg-mono">{ev.ordering_key || "—"}</td>
                    <td>{ev.attempts}</td>
                    <td className="dg-mono">
                      {ev.error ? `${ev.error.kind ?? ""}: ${ev.error.message ?? ""}` : "—"}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {detail && (
        <div className="dg-card">
          <div className="dg-card-head">
            <h3>Event Inspector: {detail.external_id || detail.id}</h3>
            <div className="dg-actions">
              <button className="dg-btn dg-btn-primary" onClick={() => replayEvent(detail.id)}>
                Replay This Event
              </button>
              <button className="dg-btn" onClick={() => setSelectedId(null)}>
                Close
              </button>
            </div>
          </div>

          <div className="dg-split">
            <div>
              <h4>Raw Payload</h4>
              <pre className="dg-pre">{detail.raw_body}</pre>
            </div>
            <div>
              <h4>Canonical Output</h4>
              <pre className="dg-pre">
                {detail.canonical ? JSON.stringify(detail.canonical, null, 2) : "Not mapped"}
              </pre>
            </div>
          </div>

          {detail.error && (
            <div>
              <h4>Gate Error</h4>
              <pre className="dg-pre">{JSON.stringify(detail.error, null, 2)}</pre>
            </div>
          )}

          <div>
            <h4>Timeline</h4>
            <ul className="dg-timeline">
              {detail.timeline.map((t, idx) => (
                <li key={idx}>
                  <span className="dg-mono">{t.at}</span> — <strong>{t.kind}</strong>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}
