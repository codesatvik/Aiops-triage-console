from typing import Literal, Optional
from pydantic import BaseModel, Field


class LogEntry(BaseModel):
    timestamp: str
    log_id: str
    service: str
    level: Literal["INFO", "WARN", "ERROR"]
    trace_id: str
    span_id: str = ""
    parent_span_id: str = ""
    operation: str = ""
    pod_name: str = ""
    is_canary: bool = False
    downstream_service: str = ""
    retries: int = 0
    latency_ms: float
    http_status: int
    deploy_sha: str
    cpu_pct: float
    mem_pct: float
    message: str


class ServiceMetrics(BaseModel):
    service: str
    tier: str = "core"
    status: Literal["HEALTHY", "DEGRADED", "CRITICAL"]
    p95_ms: float
    error_rate_pct: float
    rps: float = 0.0
    mem_pct: float
    cpu_pct: float
    deploy_sha: str
    canary_sha: str = ""
    canary_pct: int = 0
    replicas: int = 2
    circuit_breaker_open: bool = False
    log_count_30s: int
    z_score: float
    sparkline: list[float]


class TopologyNodeMetric(BaseModel):
    service: str
    tier: str
    x: int
    y: int
    status: Literal["HEALTHY", "DEGRADED", "CRITICAL"]
    p95_ms: float
    error_rate_pct: float
    rps: float
    mem_pct: float
    cpu_pct: float
    deploy_sha: str
    canary_sha: str = ""
    canary_pct: int = 0
    replicas: int = 2
    circuit_breaker_open: bool = False


class TopologyEdgeMetric(BaseModel):
    source: str
    target: str
    rps: float
    avg_latency_ms: float
    error_rate_pct: float
    status: Literal["HEALTHY", "DEGRADED", "CRITICAL"]


class TopologySnapshot(BaseModel):
    nodes: list[TopologyNodeMetric]
    edges: list[TopologyEdgeMetric]


class TraceSpan(BaseModel):
    span_id: str
    parent_span_id: str
    service: str
    operation: str
    pod_name: str
    deploy_sha: str
    is_canary: bool
    start_offset_ms: float
    duration_ms: float
    http_status: int
    level: Literal["INFO", "WARN", "ERROR"]
    retries: int = 0
    log_id: str
    message: str


class TraceDetail(BaseModel):
    trace_id: str
    root_service: str
    started_at: str
    total_duration_ms: float
    has_error: bool
    spans: list[TraceSpan]
    logs: list[LogEntry]


class InvestigationStep(BaseModel):
    step_index: int
    timestamp: str
    tool_name: str
    arguments_summary: str
    finding_summary: str
    duration_ms: float
    status: Literal["OK", "ERROR"] = "OK"


class HypothesisItem(BaseModel):
    service: str = Field(description="Service name evaluated as a candidate cause")
    hypothesis: str = Field(description="Concise technical hypothesis tested")
    verdict: Literal["CONFIRMED", "RULED_OUT"] = Field(
        description="Whether evidence confirmed or disproved this hypothesis"
    )
    evidence_summary: str = Field(
        description="Specific telemetry, trace, or deploy diff evidence proving or ruling out this hypothesis"
    )


class MitigationStep(BaseModel):
    step_title: str = Field(description="Short action-oriented SRE mitigation step title")
    command: str = Field(description="Exact executable CLI, kubectl, SQL, or curl command")
    rationale: str = Field(
        description="Concise technical reason this command mitigates or verifies the fault"
    )
    action_type: Literal[
        "rollback_deploy",
        "rollback_canary",
        "flush_and_restore_cache",
        "recycle_pool",
        "trip_circuit_breaker",
        "restart_pod",
        "scale_replicas",
        "manual_only",
    ] = Field(
        default="manual_only",
        description="Structured Sentinel remediation action type if executable directly on the fleet, else manual_only",
    )
    target_service: str = Field(
        default="",
        description="Target microservice name for executable remediation action",
    )
    risk_level: Literal["LOW", "MEDIUM", "HIGH"] = Field(
        default="MEDIUM",
        description="Operational risk tier of executing this action",
    )


class IncidentRCA(BaseModel):
    severity: Literal["SEV-1", "SEV-2", "SEV-3"] = Field(
        description="Operational incident severity tier"
    )
    root_cause_service: str = Field(
        description=(
            "Single originating root-cause microservice name: api-gateway, auth-svc, "
            "checkout-svc, redis-cache, payments-svc, inventory-svc, or db-proxy"
        )
    )
    triggering_deploy_sha: str = Field(
        default="none",
        description="Deploy or canary SHA that introduced the regression, or 'none' if unrelated to a deploy",
    )
    is_canary_fault: bool = Field(
        default=False,
        description="True only if failures are isolated to canary pods/SHA rather than stable baseline pods",
    )
    blast_radius: list[str] = Field(
        description="Ordered list from originating root-cause service outward to impacted services"
    )
    summary: str = Field(
        description="Concise 2-sentence SRE root-cause executive brief citing mechanism, deploy diff, and telemetry proof"
    )
    hypotheses: list[HypothesisItem] = Field(
        default_factory=list,
        description="2 to 4 evaluated hypotheses showing the confirmed root cause and ruled-out suspects/victims",
    )
    evidence_log_ids: list[str] = Field(
        description="3 to 6 exact log_id strings verbatim from tool/log evidence proving root cause and cascade"
    )
    key_trace_ids: list[str] = Field(
        default_factory=list,
        description="1 to 3 exact trace_id strings verbatim demonstrating the cross-service failure chain",
    )
    mitigation_steps: list[MitigationStep] = Field(
        description="3 to 4 ordered executable mitigation and verification steps"
    )
    confidence: int = Field(
        ge=0, le=100, description="Diagnostic confidence percentage from 0 to 100"
    )
    postmortem_markdown: str = Field(
        description=(
            "Blameless SRE postmortem in clean Markdown with ## Summary, ## Timeline, "
            "## Root Cause, ## Blast Radius, and ## Action Items sections"
        )
    )


class DeployDiffPayload(BaseModel):
    service: str
    sha: str
    previous_sha: str
    author: str = ""
    summary: str = ""
    diff_lines: list[str] = Field(default_factory=list)


class RemediationMetricsSnapshot(BaseModel):
    service: str
    p95_ms: float
    error_rate_pct: float
    mem_pct: float
    status: str


class RemediationExecution(BaseModel):
    exec_id: str
    incident_id: str
    action_type: str
    target_service: str
    step_title: str = ""
    initiated_by: Literal["OPERATOR", "AUTO_SAFE"] = "OPERATOR"
    status: Literal["EXECUTING", "VERIFYING", "VERIFIED_RECOVERED", "VERIFICATION_FAILED", "ERROR"] = "EXECUTING"
    started_at: str
    completed_at: Optional[str] = None
    verified_at: Optional[str] = None
    mttr_ms: Optional[int] = None
    output_message: str = ""
    before_metrics: list[RemediationMetricsSnapshot] = Field(default_factory=list)
    after_metrics: list[RemediationMetricsSnapshot] = Field(default_factory=list)


class FollowUpQA(BaseModel):
    qa_id: str
    timestamp: str
    question: str
    answer: str
    cited_log_ids: list[str] = Field(default_factory=list)
    cited_trace_ids: list[str] = Field(default_factory=list)
    tools_used: list[str] = Field(default_factory=list)
    model_used: str = ""
    latency_ms: float = 0.0


class IncidentRecord(BaseModel):
    incident_id: str
    status: Literal["OPEN", "ACKNOWLEDGED", "RESOLVED"] = "OPEN"
    rca_status: Literal["PENDING", "INVESTIGATING", "COMPLETE", "FALLBACK"] = "PENDING"
    rca_model: str = ""
    rca_latency_ms: Optional[float] = None
    opened_at: str
    detected_at_epoch_ms: int
    mttd_ms: int
    mttr_ms: Optional[int] = None
    trigger_service: str
    trigger_reason: str
    deploy_shas: dict[str, str] = Field(default_factory=dict)
    deploy_diff: Optional[DeployDiffPayload] = None
    investigation_steps: list[InvestigationStep] = Field(default_factory=list)
    rca: Optional[IncidentRCA] = None
    remediations: list[RemediationExecution] = Field(default_factory=list)
    followups: list[FollowUpQA] = Field(default_factory=list)
    anomalous_logs: list[LogEntry] = Field(default_factory=list)
    correlated_traces: list[str] = Field(default_factory=list)
    acknowledged_at: Optional[str] = None
    resolved_at: Optional[str] = None
    resolution_note: Optional[str] = None
    similar_incident_ids: list[str] = Field(default_factory=list)


ChaosScenarioLiteral = Literal[
    "db_pool_exhaustion",
    "cache_stampede",
    "canary_bad_deploy",
    "retry_storm_cascade",
    "oom_memory_leak",
    "upstream_502_cascade",
    "noisy_warn_decoy",
]


class ChaosTriggerRequest(BaseModel):
    scenario: ChaosScenarioLiteral


class CustomChaosRequest(BaseModel):
    target_service: str
    fault_mode: Literal[
        "db_pool_exhaustion",
        "cache_stampede",
        "canary_bad_deploy",
        "retry_storm_cascade",
        "oom_memory_leak",
        "upstream_502_cascade",
        "latency_injection",
        "error_injection",
    ]
    intensity_pct: int = Field(default=100, ge=10, le=100)
    canary_pct: int = Field(default=35, ge=5, le=100)


class RemediateRequest(BaseModel):
    action_type: Literal[
        "rollback_deploy",
        "rollback_canary",
        "flush_and_restore_cache",
        "recycle_pool",
        "trip_circuit_breaker",
        "restart_pod",
        "scale_replicas",
    ]
    target_service: str
    step_title: str = ""


class AutonomySettingsRequest(BaseModel):
    mode: Literal["MANUAL", "APPROVE_TO_RUN", "AUTO_SAFE"]


class FollowUpQuestionRequest(BaseModel):
    question: str = Field(min_length=3, max_length=600)


class ResolveIncidentRequest(BaseModel):
    resolution_note: str = Field(default="", max_length=1000)
