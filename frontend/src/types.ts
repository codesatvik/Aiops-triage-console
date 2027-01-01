export type LogLevel = 'INFO' | 'WARN' | 'ERROR';

export interface LogEntry {
  timestamp: string;
  log_id: string;
  service: string;
  level: LogLevel;
  trace_id: string;
  span_id?: string;
  parent_span_id?: string;
  operation?: string;
  pod_name?: string;
  is_canary?: boolean;
  downstream_service?: string;
  retries?: number;
  latency_ms: number;
  http_status: number;
  deploy_sha: string;
  cpu_pct: number;
  mem_pct: number;
  message: string;
}

export interface ServiceMetrics {
  service: string;
  tier?: string;
  status: 'HEALTHY' | 'DEGRADED' | 'CRITICAL';
  p95_ms: number;
  error_rate_pct: number;
  rps?: number;
  mem_pct: number;
  cpu_pct: number;
  deploy_sha: string;
  canary_sha?: string;
  canary_pct?: number;
  replicas?: number;
  circuit_breaker_open?: boolean;
  log_count_30s: number;
  z_score: number;
  sparkline: number[];
}

export interface TopologyNodeMetric {
  service: string;
  tier: string;
  x: number;
  y: number;
  status: 'HEALTHY' | 'DEGRADED' | 'CRITICAL';
  p95_ms: number;
  error_rate_pct: number;
  rps: number;
  mem_pct: number;
  cpu_pct: number;
  deploy_sha: string;
  canary_sha: string;
  canary_pct: number;
  replicas: number;
  circuit_breaker_open: boolean;
}

export interface TopologyEdgeMetric {
  source: string;
  target: string;
  rps: number;
  avg_latency_ms: number;
  error_rate_pct: number;
  status: 'HEALTHY' | 'DEGRADED' | 'CRITICAL';
}

export interface TopologySnapshot {
  nodes: TopologyNodeMetric[];
  edges: TopologyEdgeMetric[];
}

export interface TraceSpan {
  span_id: string;
  parent_span_id: string;
  service: string;
  operation: string;
  pod_name: string;
  deploy_sha: string;
  is_canary: boolean;
  start_offset_ms: number;
  duration_ms: number;
  http_status: number;
  level: LogLevel;
  retries: number;
  log_id: string;
  message: string;
}

export interface TraceDetail {
  trace_id: string;
  root_service: string;
  started_at: string;
  total_duration_ms: number;
  has_error: boolean;
  spans: TraceSpan[];
  logs: LogEntry[];
}

export interface TraceSummary {
  trace_id: string;
  timestamp: string;
  span_count: number;
  services: string[];
  duration_ms: number;
  has_error: boolean;
  has_canary: boolean;
}

export interface InvestigationStep {
  step_index: number;
  timestamp: string;
  tool_name: string;
  arguments_summary: string;
  finding_summary: string;
  duration_ms: number;
  status: 'OK' | 'ERROR';
}

export interface HypothesisItem {
  service: string;
  hypothesis: string;
  verdict: 'CONFIRMED' | 'RULED_OUT';
  evidence_summary: string;
}

export type RemediationActionType =
  | 'rollback_deploy'
  | 'rollback_canary'
  | 'flush_and_restore_cache'
  | 'recycle_pool'
  | 'trip_circuit_breaker'
  | 'restart_pod'
  | 'scale_replicas'
  | 'manual_only';

export interface MitigationStep {
  step_title: string;
  command: string;
  rationale: string;
  action_type?: RemediationActionType;
  target_service?: string;
  risk_level?: 'LOW' | 'MEDIUM' | 'HIGH';
}

export interface IncidentRCA {
  severity: 'SEV-1' | 'SEV-2' | 'SEV-3';
  root_cause_service: string;
  triggering_deploy_sha?: string;
  is_canary_fault?: boolean;
  blast_radius: string[];
  summary: string;
  hypotheses?: HypothesisItem[];
  evidence_log_ids: string[];
  key_trace_ids?: string[];
  mitigation_steps: MitigationStep[];
  confidence: number;
  postmortem_markdown: string;
}

export interface DeployDiffPayload {
  service: string;
  sha: string;
  previous_sha: string;
  author: string;
  summary: string;
  diff_lines: string[];
}

export interface RemediationMetricsSnapshot {
  service: string;
  p95_ms: number;
  error_rate_pct: number;
  mem_pct: number;
  status: string;
}

export interface RemediationExecution {
  exec_id: string;
  incident_id: string;
  action_type: string;
  target_service: string;
  step_title: string;
  initiated_by: 'OPERATOR' | 'AUTO_SAFE';
  status:
    | 'EXECUTING'
    | 'VERIFYING'
    | 'VERIFIED_RECOVERED'
    | 'VERIFICATION_FAILED'
    | 'ERROR';
  started_at: string;
  completed_at: string | null;
  verified_at: string | null;
  mttr_ms: number | null;
  output_message: string;
  before_metrics: RemediationMetricsSnapshot[];
  after_metrics: RemediationMetricsSnapshot[];
}

export interface DryRunPreview {
  target_service: string;
  action_type: string;
  label: string;
  risk_level: string;
  description: string;
  changes: { field: string; before: string; after: string }[];
  guardrails: string[];
}

export interface FollowUpQA {
  qa_id: string;
  timestamp: string;
  question: string;
  answer: string;
  cited_log_ids: string[];
  cited_trace_ids: string[];
  tools_used: string[];
  model_used: string;
  latency_ms: number;
}

export interface IncidentRecord {
  incident_id: string;
  status: 'OPEN' | 'ACKNOWLEDGED' | 'RESOLVED';
  rca_status: 'PENDING' | 'INVESTIGATING' | 'COMPLETE' | 'FALLBACK';
  rca_model: string;
  rca_latency_ms: number | null;
  opened_at: string;
  detected_at_epoch_ms: number;
  mttd_ms: number;
  mttr_ms?: number | null;
  trigger_service: string;
  trigger_reason: string;
  deploy_shas: Record<string, string>;
  deploy_diff?: DeployDiffPayload | null;
  investigation_steps?: InvestigationStep[];
  rca: IncidentRCA | null;
  remediations?: RemediationExecution[];
  followups?: FollowUpQA[];
  anomalous_logs: LogEntry[];
  correlated_traces: string[];
  acknowledged_at: string | null;
  resolved_at: string | null;
  resolution_note: string | null;
  similar_incident_ids: string[];
}

export type ChaosScenario =
  | 'db_pool_exhaustion'
  | 'cache_stampede'
  | 'canary_bad_deploy'
  | 'retry_storm_cascade'
  | 'oom_memory_leak'
  | 'upstream_502_cascade'
  | 'noisy_warn_decoy';

export type AutonomyMode = 'MANUAL' | 'APPROVE_TO_RUN' | 'AUTO_SAFE';

export interface MetricsPayload {
  services: ServiceMetrics[];
  topology?: TopologySnapshot;
  logs_per_sec: number;
  gate_suppressed_count: number;
  active_scenario: string | null;
  autonomy_mode: AutonomyMode;
  storage_mode: 'atlas' | 'memory' | string;
  cluster: string;
  gemini_model: string;
}

export interface ConsoleSnapshot extends MetricsPayload {
  logs: LogEntry[];
  active_incident: IncidentRecord | null;
  incidents: IncidentRecord[];
}
