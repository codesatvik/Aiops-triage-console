import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ChaosScenario,
  ConsoleSnapshot,
  IncidentRecord,
  LogEntry,
  MetricsPayload,
  ServiceMetrics,
} from '../types';

const MAX_CLIENT_LOGS = 400;

export function useAIOpsStream() {
  const [connected, setConnected] = useState(false);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [services, setServices] = useState<ServiceMetrics[]>([
    {
      service: 'auth-svc',
      status: 'HEALTHY',
      p95_ms: 0,
      error_rate_pct: 0,
      mem_pct: 40,
      cpu_pct: 20,
      deploy_sha: '9b2d31f',
      log_count_30s: 0,
      z_score: 0,
      sparkline: [],
    },
    {
      service: 'payments-svc',
      status: 'HEALTHY',
      p95_ms: 0,
      error_rate_pct: 0,
      mem_pct: 46,
      cpu_pct: 25,
      deploy_sha: 'a41e70d',
      log_count_30s: 0,
      z_score: 0,
      sparkline: [],
    },
    {
      service: 'db-proxy',
      status: 'HEALTHY',
      p95_ms: 0,
      error_rate_pct: 0,
      mem_pct: 42,
      cpu_pct: 22,
      deploy_sha: 'c8f1a92',
      log_count_30s: 0,
      z_score: 0,
      sparkline: [],
    },
  ]);
  const [activeIncident, setActiveIncident] = useState<IncidentRecord | null>(null);
  const [incidents, setIncidents] = useState<IncidentRecord[]>([]);
  const [logsPerSec, setLogsPerSec] = useState(0);
  const [gateSuppressedCount, setGateSuppressedCount] = useState(0);
  const [activeScenario, setActiveScenario] = useState<ChaosScenario | null>(null);
  const [storageMode, setStorageMode] = useState<string>('atlas');
  const [cluster, setCluster] = useState<string>('prod-ap-south-1');
  const [geminiModel, setGeminiModel] = useState<string>('gemini-helium');
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const esRef = useRef<EventSource | null>(null);

  const upsertIncidentList = useCallback((record: IncidentRecord) => {
    setIncidents((prev) => {
      const idx = prev.findIndex((item) => item.incident_id === record.incident_id);
      if (idx === -1) {
        return [record, ...prev];
      }
      const next = [...prev];
      next[idx] = record;
      return next;
    });
  }, []);

  useEffect(() => {
    const es = new EventSource('/api/stream');
    esRef.current = es;

    es.onopen = () => {
      setConnected(true);
    };

    es.onerror = () => {
      setConnected(false);
    };

    es.addEventListener('snapshot', (ev: MessageEvent) => {
      try {
        const snap = JSON.parse(ev.data) as ConsoleSnapshot;
        setConnected(true);
        setLogs(snap.logs.slice(-MAX_CLIENT_LOGS));
        setServices(snap.services);
        setActiveIncident(snap.active_incident);
        setIncidents(snap.incidents);
        setLogsPerSec(snap.logs_per_sec);
        setGateSuppressedCount(snap.gate_suppressed_count);
        setActiveScenario(snap.active_scenario);
        setStorageMode(snap.storage_mode);
        setCluster(snap.cluster);
        setGeminiModel(snap.gemini_model);
      } catch {
        // Ignore malformed frame
      }
    });

    es.addEventListener('log', (ev: MessageEvent) => {
      try {
        const entry = JSON.parse(ev.data) as LogEntry;
        setLogs((prev) => {
          const next = [...prev, entry];
          return next.length > MAX_CLIENT_LOGS ? next.slice(-MAX_CLIENT_LOGS) : next;
        });
      } catch {
        // Ignore malformed frame
      }
    });

    es.addEventListener('metrics', (ev: MessageEvent) => {
      try {
        const m = JSON.parse(ev.data) as MetricsPayload;
        setServices(m.services);
        setLogsPerSec(m.logs_per_sec);
        setGateSuppressedCount(m.gate_suppressed_count);
        setActiveScenario(m.active_scenario);
        setStorageMode(m.storage_mode);
        setCluster(m.cluster);
        setGeminiModel(m.gemini_model);
      } catch {
        // Ignore malformed frame
      }
    });

    es.addEventListener('incident', (ev: MessageEvent) => {
      try {
        const rec = JSON.parse(ev.data) as IncidentRecord;
        upsertIncidentList(rec);
        setActiveIncident((current) => {
          if (rec.status === 'RESOLVED') {
            return current && current.incident_id === rec.incident_id ? null : current;
          }
          return rec;
        });
      } catch {
        // Ignore malformed frame
      }
    });

    return () => {
      es.close();
      esRef.current = null;
    };
  }, [upsertIncidentList]);

  const triggerChaos = useCallback(async (scenario: ChaosScenario) => {
    setBusyAction(scenario);
    try {
      await fetch('/api/chaos/trigger', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scenario }),
      });
      setActiveScenario(scenario);
    } finally {
      setBusyAction(null);
    }
  }, []);

  const recoverAll = useCallback(async () => {
    setBusyAction('recover');
    try {
      await fetch('/api/chaos/recover', { method: 'POST' });
      setActiveScenario(null);
    } finally {
      setBusyAction(null);
    }
  }, []);

  const ackIncident = useCallback(async (incidentId: string) => {
    setBusyAction('ack');
    try {
      const resp = await fetch(`/api/incidents/${encodeURIComponent(incidentId)}/ack`, {
        method: 'POST',
      });
      if (resp.ok) {
        const updated = (await resp.json()) as IncidentRecord;
        setActiveIncident(updated);
        upsertIncidentList(updated);
      }
    } finally {
      setBusyAction(null);
    }
  }, [upsertIncidentList]);

  const resolveIncident = useCallback(
    async (incidentId: string, resolutionNote: string) => {
      setBusyAction('resolve');
      try {
        const resp = await fetch(`/api/incidents/${encodeURIComponent(incidentId)}/resolve`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ resolution_note: resolutionNote }),
        });
        if (resp.ok) {
          const updated = (await resp.json()) as IncidentRecord;
          setActiveIncident((curr) =>
            curr && curr.incident_id === updated.incident_id ? null : curr,
          );
          upsertIncidentList(updated);
        }
      } finally {
        setBusyAction(null);
      }
    },
    [upsertIncidentList],
  );

  const fetchIncidents = useCallback(async () => {
    const resp = await fetch('/api/incidents?limit=50');
    if (resp.ok) {
      const body = (await resp.json()) as { incidents: IncidentRecord[] };
      setIncidents(body.incidents);
    }
  }, []);

  return {
    connected,
    logs,
    services,
    activeIncident,
    incidents,
    logsPerSec,
    gateSuppressedCount,
    activeScenario,
    storageMode,
    cluster,
    geminiModel,
    busyAction,
    triggerChaos,
    recoverAll,
    ackIncident,
    resolveIncident,
    fetchIncidents,
  };
}
