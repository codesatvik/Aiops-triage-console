import json
import logging
import time
from typing import Optional

from google import genai

from backend.config import GEMINI_API_KEY, GEMINI_FALLBACK_MODEL, GEMINI_MODEL
from backend.models import IncidentRCA, IncidentRecord, LogEntry, MitigationStep

logger = logging.getLogger("sentinel.rca")

SYSTEM_INSTRUCTION = """You are a Principal Site Reliability Engineer (SRE) performing live automated Root-Cause Analysis (RCA) for a production microservice fleet consisting of three services: auth-svc, payments-svc, and db-proxy.

Traffic topology: auth-svc -> payments-svc -> db-proxy.

Strict diagnostic rules:
1. Identify the SINGLE originating root_cause_service ("auth-svc", "payments-svc", or "db-proxy"). Distinguish the true root cause from upstream/downstream cascade symptoms using shared trace_id chains, error messages, resource exhaustion (e.g., PgBouncer pool 100/100, OOMKilled Exit 137, JWKS mutex deadlock), and deploy SHAs.
2. Order blast_radius starting with root_cause_service first, followed by impacted services in propagation order (e.g., ["db-proxy", "payments-svc", "auth-svc"]). Only include services actually impacted in the evidence.
3. In evidence_log_ids, cite ONLY exact log_id strings copied verbatim from the provided log slice (pick 3 to 6 decisive logs spanning root cause and cascade).
4. Provide 3 to 4 concrete, copy-pasteable SRE commands (kubectl, psql, docker, curl) in mitigation_steps tailored to the specific deploy SHA and failure mode.
5. If past resolved incidents from MongoDB Atlas are provided and relevant, reference their proven runbook lessons.
6. Write postmortem_markdown as a concise, blameless SRE postmortem with clear Markdown headings: ## Summary, ## Timeline, ## Root Cause, ## Blast Radius, and ## Action Items.
7. Return strictly valid JSON matching the requested schema."""


def _extract_interaction_text(interaction: object) -> str:
    text = getattr(interaction, "output_text", None)
    if isinstance(text, str) and text.strip():
        return text.strip()

    outputs = getattr(interaction, "outputs", None)
    if outputs:
        for item in reversed(outputs):
            candidate = getattr(item, "text", None)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                return item["text"].strip()

    raise ValueError("Gemini Interactions API response contained no text output")


def _build_prompt(
    *,
    incident_id: str,
    trigger_service: str,
    trigger_reason: str,
    deploy_shas: dict[str, str],
    logs: list[LogEntry],
    similar_incidents: list[IncidentRecord],
) -> str:
    compact_logs = [
        {
            "log_id": lg.log_id,
            "ts": lg.timestamp,
            "service": lg.service,
            "level": lg.level,
            "trace_id": lg.trace_id,
            "status": lg.http_status,
            "latency_ms": lg.latency_ms,
            "cpu_pct": lg.cpu_pct,
            "mem_pct": lg.mem_pct,
            "deploy_sha": lg.deploy_sha,
            "message": lg.message,
        }
        for lg in logs[-35:]
    ]

    past_memory = []
    for past in similar_incidents[:2]:
        past_memory.append(
            {
                "incident_id": past.incident_id,
                "root_cause_service": past.rca.root_cause_service if past.rca else past.trigger_service,
                "summary": past.rca.summary if past.rca else past.trigger_reason,
                "resolution_note": past.resolution_note or "No operator note recorded.",
            }
        )

    payload = {
        "incident_id": incident_id,
        "trigger_service": trigger_service,
        "trigger_reason": trigger_reason,
        "recent_deploy_shas": deploy_shas,
        "correlated_log_slice": compact_logs,
        "similar_past_resolved_incidents": past_memory,
    }
    return (
        "Analyze the following production incident telemetry and return the structured IncidentRCA JSON:\n"
        + json.dumps(payload, indent=2)
    )


def _sanitize_evidence_ids(rca: IncidentRCA, logs: list[LogEntry]) -> IncidentRCA:
    valid_ids = {lg.log_id for lg in logs}
    filtered = [lid for lid in rca.evidence_log_ids if lid in valid_ids]
    if not filtered:
        anomalous = [
            lg.log_id
            for lg in logs
            if lg.level == "ERROR" or lg.http_status >= 500 or lg.mem_pct >= 92.0
        ]
        filtered = anomalous[:5] if anomalous else [lg.log_id for lg in logs[-4:]]
    rca.evidence_log_ids = list(dict.fromkeys(filtered))[:6]
    return rca


def _build_fallback_rca(
    *,
    incident_id: str,
    trigger_service: str,
    trigger_reason: str,
    deploy_shas: dict[str, str],
    logs: list[LogEntry],
    error_reason: str,
) -> IncidentRCA:
    anomalous = [
        lg
        for lg in logs
        if lg.level == "ERROR" or lg.http_status >= 500 or lg.mem_pct >= 92.0
    ]
    joined_msgs = " ".join(lg.message.lower() for lg in anomalous)

    if "pool exhausted" in joined_msgs or "pgbouncer" in joined_msgs or "53300" in joined_msgs:
        root_svc = "db-proxy"
        blast = ["db-proxy", "payments-svc", "auth-svc"]
        sha = deploy_shas.get("db-proxy", "c8f1a92")
        summary = (
            f"db-proxy exhausted its PgBouncer connection pool (100/100 active) following deploy #{sha}, "
            "causing HTTP 503 timeouts in payments-svc and cascading tail-latency spikes in auth-svc."
        )
        steps = [
            MitigationStep(
                step_title=f"Roll back db-proxy deploy #{sha}",
                command="kubectl rollout undo deployment/db-proxy -n prod-ap-south-1",
                rationale="Eliminates the unclosed transaction leak introduced in the latest release.",
            ),
            MitigationStep(
                step_title="Inspect & terminate idle-in-transaction PgBouncer sessions",
                command="psql -h db-proxy.internal -p 6432 -U pgbouncer -c 'SHOW POOLS; RECONNECT;'",
                rationale="Immediately reclaims saturated connection slots so queued payment queries drain.",
            ),
            MitigationStep(
                step_title="Verify p95 latency and 5xx recovery across payments-svc",
                command="curl -fsS http://payments-svc:8002/health && curl -fsS http://db-proxy:8003/health",
                rationale="Confirms pool saturation cleared and downstream health checks pass.",
            ),
        ]
    elif "oomkilled" in joined_msgs or "exit 137" in joined_msgs or any(
        lg.service == "payments-svc" and lg.mem_pct >= 95.0 for lg in logs
    ):
        root_svc = "payments-svc"
        blast = ["payments-svc", "auth-svc"]
        sha = deploy_shas.get("payments-svc", "a41e70d")
        summary = (
            f"payments-svc experienced rapid RSS memory exhaustion reaching ~99% of its 2048MiB cgroup limit "
            f"under deploy #{sha}, triggering OOMKilled (Exit 137) crash-loops and upstream 502 resets in auth-svc."
        )
        steps = [
            MitigationStep(
                step_title=f"Roll back payments-svc deploy #{sha}",
                command="kubectl rollout undo deployment/payments-svc -n prod-ap-south-1",
                rationale="Reverts the leaking settlement worker build causing unbounded heap growth.",
            ),
            MitigationStep(
                step_title="Raise temporary memory limit & inspect OOM events",
                command="kubectl describe pod -l app=payments-svc -n prod-ap-south-1 | grep -E 'OOMKilled|Exit Code'",
                rationale="Confirms cgroup OOM termination count and verifies replacement pods stabilize.",
            ),
            MitigationStep(
                step_title="Verify payment worker RSS and health",
                command="kubectl top pods -l app=payments-svc -n prod-ap-south-1",
                rationale="Ensures steady-state memory remains below 60% after rollback.",
            ),
        ]
    elif "jwks" in joined_msgs or "token signing" in joined_msgs or "mutex deadlock" in joined_msgs:
        root_svc = "auth-svc"
        blast = ["auth-svc", "payments-svc"]
        sha = deploy_shas.get("auth-svc", "9b2d31f")
        summary = (
            f"auth-svc stalled on RS256 JWT token signing due to a JWKS key-rotation mutex deadlock in deploy #{sha}, "
            "causing cascading 502 Bad Gateway checkout failures in payments-svc."
        )
        steps = [
            MitigationStep(
                step_title=f"Roll back auth-svc deploy #{sha}",
                command="kubectl rollout undo deployment/auth-svc -n prod-ap-south-1",
                rationale="Clears the JWKS key-rotation mutex deadlock immediately.",
            ),
            MitigationStep(
                step_title="Restart deadlocked auth-svc workers cleanly",
                command="kubectl rollout restart deployment/auth-svc -n prod-ap-south-1",
                rationale="Releases stalled signing goroutines/threads and restores /v1/token/verify.",
            ),
            MitigationStep(
                step_title="Smoke-test token verification & payments authorization",
                command="curl -fsS http://auth-svc:8001/health && curl -fsS http://payments-svc:8002/health",
                rationale="Validates end-to-end checkout authorization returns HTTP 200.",
            ),
        ]
    else:
        root_svc = trigger_service
        affected = list(dict.fromkeys([lg.service for lg in anomalous] or [trigger_service]))
        blast = [root_svc] + [s for s in affected if s != root_svc]
        summary = (
            f"Deterministic anomaly gate detected an outage originating in {root_svc} ({trigger_reason}). "
            f"Fallback heuristic RCA generated because Gemini API was unavailable ({error_reason})."
        )
        steps = [
            MitigationStep(
                step_title=f"Inspect recent logs and health for {root_svc}",
                command=f"kubectl logs -l app={root_svc} -n prod-ap-south-1 --tail=100",
                rationale="Identifies primary error signatures and recent deploy regressions.",
            ),
            MitigationStep(
                step_title=f"Roll back latest deployment on {root_svc}",
                command=f"kubectl rollout undo deployment/{root_svc} -n prod-ap-south-1",
                rationale="Restores last known good build while deeper profiling proceeds.",
            ),
        ]

    evidence_ids = [lg.log_id for lg in anomalous[:5]] or [lg.log_id for lg in logs[-4:]]
    postmortem = (
        f"# Blameless Postmortem — {incident_id}\n\n"
        f"## Summary\n{summary}\n\n"
        f"## Timeline\n"
        f"- **Detection:** Deterministic anomaly gate triggered on `{trigger_service}` ({trigger_reason}).\n"
        f"- **Triage:** Automated fallback RCA produced while Gemini API returned `{error_reason}`.\n\n"
        f"## Root Cause\nOriginating failure isolated to `{root_svc}` (deploy `#{deploy_shas.get(root_svc, 'unknown')}`).\n\n"
        f"## Blast Radius\n`{' -> '.join(blast)}`\n\n"
        f"## Action Items\n"
        f"- Add automated canary error-budget rollback gate for `{root_svc}`.\n"
        f"- Add pre-merge load test covering `{root_svc}` saturation boundaries.\n"
    )

    return IncidentRCA(
        severity="SEV-1",
        root_cause_service=root_svc,
        blast_radius=blast,
        summary=summary,
        evidence_log_ids=evidence_ids,
        mitigation_steps=steps,
        confidence=72,
        postmortem_markdown=postmortem,
    )


def analyze_incident(
    *,
    incident_id: str,
    trigger_service: str,
    trigger_reason: str,
    deploy_shas: dict[str, str],
    logs: list[LogEntry],
    similar_incidents: Optional[list[IncidentRecord]] = None,
) -> tuple[IncidentRCA, str, str, float]:
    """
    Runs Gemini RCA using google-genai Interactions API with flat Pydantic v2 structured output.
    Returns: (rca, rca_status ["COMPLETE"|"FALLBACK"], model_used, latency_ms)
    """
    t0 = time.perf_counter()
    similar = similar_incidents or []

    if not GEMINI_API_KEY:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        rca = _build_fallback_rca(
            incident_id=incident_id,
            trigger_service=trigger_service,
            trigger_reason=trigger_reason,
            deploy_shas=deploy_shas,
            logs=logs,
            error_reason="GEMINI_API_KEY unset",
        )
        return rca, "FALLBACK", "heuristic-fallback", elapsed_ms

    prompt = _build_prompt(
        incident_id=incident_id,
        trigger_service=trigger_service,
        trigger_reason=trigger_reason,
        deploy_shas=deploy_shas,
        logs=logs,
        similar_incidents=similar,
    )

    client = genai.Client(api_key=GEMINI_API_KEY)
    models_to_try = list(dict.fromkeys([GEMINI_MODEL, GEMINI_FALLBACK_MODEL]))
    last_err = "unknown error"

    for idx, model_name in enumerate(models_to_try):
        try:
            call_t0 = time.perf_counter()
            interactions_api = client.interactions
            if hasattr(interactions_api, "with_options"):
                # Keep primary failover snappy on transient 503s; allow 1 retry on fallback model
                interactions_api = interactions_api.with_options(
                    max_retries=0 if idx == 0 and len(models_to_try) > 1 else 1
                )
            interaction = interactions_api.create(
                model=model_name,
                input=prompt,
                system_instruction=SYSTEM_INSTRUCTION,
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": IncidentRCA.model_json_schema(),
                },
                timeout=22.0 if idx == 0 else 30.0,
            )
            raw_text = _extract_interaction_text(interaction)
            parsed = IncidentRCA.model_validate_json(raw_text)
            sanitized = _sanitize_evidence_ids(parsed, logs)
            elapsed_ms = round((time.perf_counter() - call_t0) * 1000.0, 1)
            logger.info(
                "Gemini RCA complete for %s using %s in %.1fms (root=%s, confidence=%d%%)",
                incident_id,
                model_name,
                elapsed_ms,
                sanitized.root_cause_service,
                sanitized.confidence,
            )
            return sanitized, "COMPLETE", model_name, elapsed_ms
        except Exception as exc:
            last_err = f"{model_name}: {type(exc).__name__}: {exc}"
            logger.warning("Gemini Interactions API failed on %s: %s", model_name, exc)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    fallback_rca = _build_fallback_rca(
        incident_id=incident_id,
        trigger_service=trigger_service,
        trigger_reason=trigger_reason,
        deploy_shas=deploy_shas,
        logs=logs,
        error_reason=last_err,
    )
    return fallback_rca, "FALLBACK", "heuristic-fallback", elapsed_ms
