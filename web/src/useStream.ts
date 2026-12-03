import { useEffect, useRef } from "react";

export function useStream(workspaceId: string | null, onUpdate: () => void) {
  const callbackRef = useRef(onUpdate);
  callbackRef.current = onUpdate;

  useEffect(() => {
    if (!workspaceId) return;

    let timer: number | null = null;
    const scheduleRefresh = () => {
      if (timer !== null) return;
      timer = window.setTimeout(() => {
        timer = null;
        callbackRef.current();
      }, 250);
    };

    const es = new EventSource(`/api/stream?workspace_id=${encodeURIComponent(workspaceId)}`);
    es.addEventListener("update", scheduleRefresh);
    es.addEventListener("connected", scheduleRefresh);
    es.onerror = () => {
      // Fallback refresh if SSE reconnects
      scheduleRefresh();
    };

    const poll = window.setInterval(() => callbackRef.current(), 4000);

    return () => {
      es.close();
      window.clearInterval(poll);
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [workspaceId]);
}
