import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AutonomyMode,
  ChaosScenario,
  ConsoleSnapshot,
  DryRunPreview,
  FollowUpQA,
  IncidentRecord,
  InvestigationStep,
  LogEntry,
  MetricsPayload,
  RemediationExecution,
  ServiceMetrics,
  TopologySnapshot,
  TraceDetail,
  TraceSummary,
} from '../types';

const MAX_CLIENT_LOGS = 600;

const INITIAL_SERVICES: ServiceMetrics[] = [
  { service: 'api-gateway', tier: 'edge', status: 'HEALTHY', p95_ms: 0, error_rate_pct: 0, rps: 0, mem_pct: 36, cpu_pct: 20, deploy_sha: '4e8c12a', replicas: 4, log_count_30s: 0, z_score: 0, sparkline: [] },
  { service: 'auth-svc', tier: 'core', status: 'HEALTHY', p95_ms: 0, error_rate_pct: 0, rps: 0, mem_pct: 39, cpu_pct: 21, deploy_sha: '9b2d31f', replicas: 3, log_count_30s: 0, z_score: 0, sparkline: [] },
  { service: 'checkout-svc', tier: 'core', status: 'HEALTHY', p95_ms: 0, error_rate_pct: 0, rps: 0, mem_pct: 48, cpu_pct: 26, deploy_sha: '7f3a201', replicas: 4, log_count_30s: 0, z_score: 0, sparkline: [] },
  { service: 'redis-cache', tier: 'data', status: 'HEALTHY', p95_ms: 0, error_rate_pct: 0, rps: 0, mem_pct: 38, cpu_pct: 14, deploy_sha: '3d7e504', replicas: 2, log_count_30s: 0, z_score: 0, sparkline: [] },
  { service: 'payments-svc', tier: 'core', status: 'HEALTHY', p95_ms: 0, error_rate_pct: 0, rps: 0, mem_pct: 46, cpu_pct: 25, deploy_sha: 'a41e70d', replicas: 3, log_count_30s: 0, z_score: 0, sparkline: [] },
  { service: 'inventory-svc', tier: 'core', status: 'HEALTHY', p95_ms: 0, error_rate_pct: 0, rps: 0, mem_pct: 44, cpu_pct: 22, deploy_sha: '6c19b44', replicas: 3, log_count_30s: 0, z_score: 0, sparkline: [] },
  { service: 'db-proxy', tier: 'data', status: 'HEALTHY', p95_ms: 0, error_rate_pct: 0, rps: 0, mem_pct: 42, cpu_pct: 22, deploy_sha: 'c8f1a92', replicas: 2, log_count_30s: 0, z_score: 0, sparkline: [] },
];

export function useAIOpsStream() {
  const [connected, setConnected] = useState(false);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [services, setServices] = useState<ServiceMetrics[]>(INITIAL_SERVICES);
  const [topology, setTopology] = useState<TopologySnapshot | null>(null);
  const [activeIncident, setActiveIncident] = useState<IncidentRecord | null>(null);
  const [incidents, setIncidents] = useState<IncidentRecord[]>([]);
  const [liveSteps, setLiveSteps] = useState<Record<string, InvestigationStep[]>>({});
  const [logsPerSec, setLogsPerSec] = useState(0);
  const [gateSuppressedCount, setGateSuppressedCount] = useState(0);
  const [activeScenario, setActiveScenario] = useState<string | null>(null);
  const [autonomyMode, setAutonomyModeState] = useState<AutonomyMode>('APPROVE_TO_RUN');
  const [storageMode, setStorageMode] = useState<string>('atlas');
  const [cluster, setCluster] = useState<string>('prod-ap-south-1');
  const [geminiModel, setGeminiModel] = useState<string>('gemini-helium');
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const esRef = useRef<EventSource | null>(null);

  const upsertIncidentList = useCallback((record: IncidentRecord) => {
    setIncidents((prev) => {
      const idx = prev.findIndex((item) => item.incident_id === record.incident_id);
      if (idx === -1) return [record, ...prev];
      const next = [...prev];
      next[idx] = record;
      return next;
    });
  }, []);

  useEffect(() => {
    const es = new EventSource('/api/stream');
    esRef.current = es;

    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);

    es.addEventListener('snapshot', (ev: MessageEvent) => {
      try {
        const snap = JSON.parse(ev.data) as ConsoleSnapshot;
        setConnected(true);
        setLogs(snap.logs.slice(-MAX_CLIENT_LOGS));
        setServices(snap.services);
        if (snap.topology) setTopology(snap.topology);
        setActiveIncident(snap.active_incident);
        setIncidents(snap.incidents);
        setLogsPerSec(snap.logs_per_sec);
        setGateSuppressedCount(snap.gate_suppressed_count);
        setActiveScenario(snap.active_scenario);
        if (snap.autonomy_mode) setAutonomyModeState(snap.autonomy_mode);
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
        if (m.topology) setTopology(m.topology);
        setLogsPerSec(m.logs_per_sec);
        setGateSuppressedCount(m.gate_suppressed_count);
        setActiveScenario(m.active_scenario);
        if (m.autonomy_mode) setAutonomyModeState(m.autonomy_mode);
        setStorageMode(m.storage_mode);
        setCluster(m.cluster);
        setGeminiModel(m.gemini_model);
      } catch {
        // Ignore malformed frame
      }
    });

    es.addEventListener('investigation_step', (ev: MessageEvent) => {
      try {
        const payload = JSON.parse(ev.data) as {
          incident_id: string;
          step: InvestigationStep;
        };
        setLiveSteps((prev) => {
          const existing = prev[payload.incident_id] ?? [];
          if (existing.some((s) => s.step_index === payload.step.step_index)) {
            return prev;
          }
          return {
            ...prev,
            [payload.incident_id]: [...existing, payload.step],
          };
        });
      } catch {
        // Ignore malformed frame
      }
    });

    es.addEventListener('incident', (ev: MessageEvent) => {
      try {
        const rec = JSON.parse(ev.data) as IncidentRecord;
        upsertIncidentList(rec);
        if (rec.investigation_steps && rec.investigation_steps.length > 0) {
          setLiveSteps((prev) => ({
            ...prev,
            [rec.incident_id]: rec.investigation_steps!,
          }));
        }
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

  const triggerCustomChaos = useCallback(
    async (payload: {
      target_service: string;
      fault_mode: string;
      intensity_pct: number;
      canary_pct: number;
    }) => {
      setBusyAction('custom_chaos');
      try {
        const resp = await fetch('/api/chaos/custom', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        if (resp.ok) {
          const data = (await resp.json()) as { scenario: string };
          setActiveScenario(data.scenario);
        }
      } finally {
        setBusyAction(null);
      }
    },
    [],
  );

  const recoverAll = useCallback(async () => {
    setBusyAction('recover');
    try {
      await fetch('/api/chaos/recover', { method: 'POST' });
      setActiveScenario(null);
    } finally {
      setBusyAction(null);
    }
  }, []);

  const setAutonomyMode = useCallback(async (mode: AutonomyMode) => {
    setAutonomyModeState(mode);
    await fetch('/api/settings/autonomy', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode }),
    });
  }, []);

  const ackIncident = useCallback(
    async (incidentId: string) => {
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
    },
    [upsertIncidentList],
  );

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

  const dryRunRemediation = useCallback(
    async (
      incidentId: string,
      actionType: string,
      targetService: string,
      stepTitle: string,
    ): Promise<DryRunPreview | null> => {
      const resp = await fetch(
        `/api/incidents/${encodeURIComponent(incidentId)}/remediate/dry-run`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            action_type: actionType,
            target_service: targetService,
            step_title: stepTitle,
          }),
        },
      );
      if (!resp.ok) return null;
      return (await resp.json()) as DryRunPreview;
    },
    [],
  );

  const executeRemediation = useCallback(
    async (
      incidentId: string,
      actionType: string,
      targetService: string,
      stepTitle: string,
    ): Promise<RemediationExecution | null> => {
      setBusyAction(`remediate:${actionType}`);
      try {
        const resp = await fetch(
          `/api/incidents/${encodeURIComponent(incidentId)}/remediate/execute`,
          {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              action_type: actionType,
              target_service: targetService,
              step_title: stepTitle,
            }),
          },
        );
        if (!resp.ok) return null;
        return (await resp.json()) as RemediationExecution;
      } finally {
        setBusyAction(null);
      }
    },
    [],
  );

  const askFollowUp = useCallback(
    async (incidentId: string, question: string): Promise<FollowUpQA | null> => {
      setBusyAction('ask');
      try {
        const resp = await fetch(`/api/incidents/${encodeURIComponent(incidentId)}/ask`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ question }),
        });
        if (!resp.ok) return null;
        return (await resp.json()) as FollowUpQA;
      } finally {
        setBusyAction(null);
      }
    },
    [],
  );

  const fetchIncidents = useCallback(async () => {
    const resp = await fetch('/api/incidents?limit=50');
    if (resp.ok) {
      const body = (await resp.json()) as { incidents: IncidentRecord[] };
      setIncidents(body.incidents);
    }
  }, []);

  const fetchTrace = useCallback(async (traceId: string): Promise<TraceDetail | null> => {
    const resp = await fetch(`/api/traces/${encodeURIComponent(traceId)}`);
    if (!resp.ok) return null;
    return (await resp.json()) as TraceDetail;
  }, []);

  const fetchTraces = useCallback(async (): Promise<TraceSummary[]> => {
    const resp = await fetch('/api/traces?limit=40');
    if (!resp.ok) return [];
    const data = (await resp.json()) as { traces: TraceSummary[] };
    return data.traces;
  }, []);

  const fetchServiceDiagnostics = useCallback(
    async (service: string): Promise<Record<string, unknown> | null> => {
      const resp = await fetch(`/api/services/${encodeURIComponent(service)}/diagnostics`);
      if (!resp.ok) return null;
      return (await resp.json()) as Record<string, unknown>;
    },
    [],
  );

  return {
    connected,
    logs,
    services,
    topology,
    activeIncident,
    incidents,
    liveSteps,
    logsPerSec,
    gateSuppressedCount,
    activeScenario,
    autonomyMode,
    storageMode,
    cluster,
    geminiModel,
    busyAction,
    triggerChaos,
    triggerCustomChaos,
    recoverAll,
    setAutonomyMode,
    ackIncident,
    resolveIncident,
    dryRunRemediation,
    executeRemediation,
    askFollowUp,
    fetchIncidents,
    fetchTrace,
    fetchTraces,
    fetchServiceDiagnostics,
  };
}
