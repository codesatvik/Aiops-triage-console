from typing import Literal, Optional
from pydantic import BaseModel, Field


class LogEntry(BaseModel):
    timestamp: str
    log_id: str
    service: str
    level: Literal["INFO", "WARN", "ERROR"]
    trace_id: str
    latency_ms: float
    http_status: int
    deploy_sha: str
    cpu_pct: float
    mem_pct: float
    message: str


class ServiceMetrics(BaseModel):
    service: str
    status: Literal["HEALTHY", "DEGRADED", "CRITICAL"]
    p95_ms: float
    error_rate_pct: float
    mem_pct: float
    cpu_pct: float
    deploy_sha: str
    log_count_30s: int
    z_score: float
    sparkline: list[float]


class MitigationStep(BaseModel):
    step_title: str = Field(description="Short action-oriented SRE mitigation step title")
    command: str = Field(description="Exact executable CLI, kubectl, SQL, or curl command")
    rationale: str = Field(description="Concise technical reason this command mitigates or verifies the fault")


class IncidentRCA(BaseModel):
    severity: Literal["SEV-1", "SEV-2", "SEV-3"] = Field(
        description="Operational incident severity tier"
    )
    root_cause_service: str = Field(
        description="Originating root-cause microservice name: auth-svc, payments-svc, or db-proxy"
    )
    blast_radius: list[str] = Field(
        description="Ordered list from originating root-cause service outward to impacted services"
    )
    summary: str = Field(
        description="Concise 2-sentence SRE root-cause executive brief citing mechanism and deploy/telemetry signal"
    )
    evidence_log_ids: list[str] = Field(
        description="3 to 6 exact log_id strings verbatim from the provided log slice proving root cause and cascade"
    )
    mitigation_steps: list[MitigationStep] = Field(
        description="3 to 4 ordered executable mitigation and verification steps"
    )
    confidence: int = Field(
        ge=0, le=100, description="Diagnostic confidence percentage from 0 to 100"
    )
    postmortem_markdown: str = Field(
        description="Blameless SRE postmortem in clean Markdown with Summary, Timeline, Root Cause, Blast Radius, and Action Items sections"
    )


class IncidentRecord(BaseModel):
    incident_id: str
    status: Literal["OPEN", "ACKNOWLEDGED", "RESOLVED"] = "OPEN"
    rca_status: Literal["PENDING", "COMPLETE", "FALLBACK"] = "PENDING"
    rca_model: str = ""
    rca_latency_ms: Optional[float] = None
    opened_at: str
    detected_at_epoch_ms: int
    mttd_ms: int
    trigger_service: str
    trigger_reason: str
    deploy_shas: dict[str, str] = Field(default_factory=dict)
    rca: Optional[IncidentRCA] = None
    anomalous_logs: list[LogEntry] = Field(default_factory=list)
    correlated_traces: list[str] = Field(default_factory=list)
    acknowledged_at: Optional[str] = None
    resolved_at: Optional[str] = None
    resolution_note: Optional[str] = None
    similar_incident_ids: list[str] = Field(default_factory=list)


class ChaosTriggerRequest(BaseModel):
    scenario: Literal[
        "db_pool_exhaustion",
        "oom_memory_leak",
        "upstream_502_cascade",
        "noisy_warn_decoy",
    ]


class ResolveIncidentRequest(BaseModel):
    resolution_note: str = Field(default="", max_length=1000)
