export type LogLevel = 'INFO' | 'WARN' | 'ERROR';

export interface LogEntry {
  timestamp: string;
  log_id: string;
  service: string;
  level: LogLevel;
  trace_id: string;
  latency_ms: number;
  http_status: number;
  deploy_sha: string;
  cpu_pct: number;
  mem_pct: number;
  message: string;
}

export interface ServiceMetrics {
  service: string;
  status: 'HEALTHY' | 'DEGRADED' | 'CRITICAL';
  p95_ms: number;
  error_rate_pct: number;
  mem_pct: number;
  cpu_pct: number;
  deploy_sha: string;
  log_count_30s: number;
  z_score: number;
  sparkline: number[];
}

export interface MitigationStep {
  step_title: string;
  command: string;
  rationale: string;
}

export interface IncidentRCA {
  severity: 'SEV-1' | 'SEV-2' | 'SEV-3';
  root_cause_service: string;
  blast_radius: string[];
  summary: string;
  evidence_log_ids: string[];
  mitigation_steps: MitigationStep[];
  confidence: number;
  postmortem_markdown: string;
}

export interface IncidentRecord {
  incident_id: string;
  status: 'OPEN' | 'ACKNOWLEDGED' | 'RESOLVED';
  rca_status: 'PENDING' | 'COMPLETE' | 'FALLBACK';
  rca_model: string;
  rca_latency_ms: number | null;
  opened_at: string;
  detected_at_epoch_ms: number;
  mttd_ms: number;
  trigger_service: string;
  trigger_reason: string;
  deploy_shas: Record<string, string>;
  rca: IncidentRCA | null;
  anomalous_logs: LogEntry[];
  correlated_traces: string[];
  acknowledged_at: string | null;
  resolved_at: string | null;
  resolution_note: string | null;
  similar_incident_ids: string[];
}

export type ChaosScenario =
  | 'db_pool_exhaustion'
  | 'oom_memory_leak'
  | 'upstream_502_cascade'
  | 'noisy_warn_decoy';

export interface MetricsPayload {
  services: ServiceMetrics[];
  logs_per_sec: number;
  gate_suppressed_count: number;
  active_scenario: ChaosScenario | null;
  storage_mode: 'atlas' | 'memory' | string;
  cluster: string;
  gemini_model: string;
}

export interface ConsoleSnapshot extends MetricsPayload {
  logs: LogEntry[];
  active_incident: IncidentRecord | null;
  incidents: IncidentRecord[];
}
