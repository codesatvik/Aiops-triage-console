import asyncio
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import logging
import time
from typing import Any, AsyncGenerator, Literal, Optional
import uuid

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import httpx

from backend.agent_tools import build_trace_detail
from backend.config import (
    CLUSTER_NAME,
    GEMINI_API_KEY,
    GEMINI_FALLBACK_MODEL,
    GEMINI_MODEL,
    GROQ_API_KEY,
    MONGODB_AI_API_KEY,
    REMEDIATION_VERIFY_SECONDS,
    RING_BUFFER_SIZE,
    SERVICE_NAMES,
    SERVICE_URLS,
)
from backend.detector import AnomalyDetector
from backend.models import (
    AutonomySettingsRequest,
    ChaosTriggerRequest,
    CustomChaosRequest,
    FollowUpQuestionRequest,
    IncidentRecord,
    InvestigationStep,
    LogEntry,
    RemediateRequest,
    RemediationExecution,
    ResolveIncidentRequest,
)
from backend.rca_agent import analyze_incident, answer_followup_question
from backend.remediator import (
    build_dry_run_preview,
    evaluate_recovery_verified,
    fetch_service_diagnostics_async,
    snapshot_metrics_for_services,
)
from backend.storage import IncidentStore
from backend.topology import SAFE_AUTONOMOUS_ACTIONS

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("sentinel.main")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


class SSEBroadcaster:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[tuple[str, dict]]] = set()

    def subscribe(self) -> asyncio.Queue[tuple[str, dict]]:
        q: asyncio.Queue[tuple[str, dict]] = asyncio.Queue(maxsize=350)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[tuple[str, dict]]) -> None:
        self._subscribers.discard(q)

    def publish(self, event_name: str, data: dict) -> None:
        stale: list[asyncio.Queue[tuple[str, dict]]] = []
        for q in self._subscribers:
            try:
                q.put_nowait((event_name, data))
            except asyncio.QueueFull:
                try:
                    q.get_nowait()
                    q.put_nowait((event_name, data))
                except Exception:
                    stale.append(q)
        for q in stale:
            self._subscribers.discard(q)


class ControlPlaneState:
    def __init__(self) -> None:
        self.log_buffer: deque[LogEntry] = deque(maxlen=RING_BUFFER_SIZE)
        self.ingest_timestamps: deque[float] = deque()
        self.detector = AnomalyDetector()
        self.store = IncidentStore()
        self.broadcaster = SSEBroadcaster()
        self.active_incident: Optional[IncidentRecord] = None
        self.active_scenario: Optional[str] = None
        self.autonomy_mode: Literal["MANUAL", "APPROVE_TO_RUN", "AUTO_SAFE"] = "APPROVE_TO_RUN"
        self.http_client: Optional[httpx.AsyncClient] = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None

    def compute_logs_per_sec(self) -> float:
        now = time.monotonic()
        cutoff = now - 10.0
        while self.ingest_timestamps and self.ingest_timestamps[0] < cutoff:
            self.ingest_timestamps.popleft()
        return round(len(self.ingest_timestamps) / 10.0, 1)

    def collect_correlated_slice(self) -> tuple[list[LogEntry], list[str]]:
        recent = list(self.log_buffer)[-180:]
        anomalous_traces = {
            lg.trace_id
            for lg in recent
            if lg.level == "ERROR"
            or lg.http_status >= 500
            or lg.latency_ms >= 180.0
            or lg.mem_pct >= 90.0
            or lg.is_canary
        }
        selected = [
            lg
            for lg in recent
            if (
                lg.trace_id in anomalous_traces
                or lg.level in ("ERROR", "WARN")
                or lg.http_status >= 500
                or lg.mem_pct >= 88.0
            )
        ]
        if not selected:
            selected = recent[-35:]
        return selected[-45:], sorted(anomalous_traces)[-15:]

    def build_metrics_payload(self) -> dict:
        topo = self.detector.get_topology_snapshot()
        return {
            "services": [m.model_dump(mode="json") for m in self.detector.get_service_metrics()],
            "topology": topo.model_dump(mode="json"),
            "logs_per_sec": self.compute_logs_per_sec(),
            "gate_suppressed_count": self.detector.gate_suppressed_count,
            "active_scenario": self.active_scenario,
            "autonomy_mode": self.autonomy_mode,
            "storage_mode": self.store.mode,
            "cluster": CLUSTER_NAME,
            "gemini_model": GEMINI_MODEL,
        }


cp = ControlPlaneState()


async def _sync_all_service_metadata() -> None:
    if cp.http_client is None:
        return
    tasks = [
        fetch_service_diagnostics_async(cp.http_client, svc) for svc in SERVICE_NAMES
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    for svc, diag in zip(SERVICE_NAMES, results):
        if isinstance(diag, dict) and "error" not in diag:
            cp.detector.sync_runtime_metadata(
                svc,
                deploy_sha=diag.get("deploy_sha"),
                canary_sha=diag.get("canary_sha"),
                canary_pct=diag.get("canary_pct"),
                replicas=diag.get("replicas"),
                circuit_breaker_open=diag.get("circuit_breaker_open"),
            )


async def _run_remediation_execution(
    incident_id: str,
    action_type: str,
    target_service: str,
    step_title: str = "",
    initiated_by: Literal["OPERATOR", "AUTO_SAFE"] = "OPERATOR",
) -> RemediationExecution:
    rec = await cp.store.get_incident(incident_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    url = SERVICE_URLS.get(target_service)
    if not url or cp.http_client is None:
        raise HTTPException(status_code=400, detail=f"Unknown target service '{target_service}'")

    watched_services = list(
        dict.fromkeys(
            ([target_service] + (rec.rca.blast_radius if rec.rca else [rec.trigger_service]))
        )
    )
    before_snaps = snapshot_metrics_for_services(
        cp.detector.get_service_metrics(), watched_services
    )

    execution = RemediationExecution(
        exec_id=f"rem-{uuid.uuid4().hex[:8]}",
        incident_id=incident_id,
        action_type=action_type,
        target_service=target_service,
        step_title=step_title or f"{action_type} on {target_service}",
        initiated_by=initiated_by,
        status="EXECUTING",
        started_at=utc_now_iso(),
        before_metrics=before_snaps,
    )

    rec.remediations.append(execution)
    await cp.store.save_incident(rec)
    if cp.active_incident and cp.active_incident.incident_id == incident_id:
        cp.active_incident = rec
    cp.broadcaster.publish("incident", rec.model_dump(mode="json"))

    # Dispatch real remediation action to microservice container
    try:
        resp = await cp.http_client.post(
            f"{url}/remediate",
            json={"action_type": action_type},
            timeout=5.0,
        )
        body = resp.json()
        ok = resp.status_code == 200 and bool(body.get("ok", True))
        execution.output_message = str(body.get("output") or body)
        execution.completed_at = utc_now_iso()
        execution.status = "VERIFYING" if ok else "ERROR"
    except Exception as exc:
        execution.output_message = f"Remediation dispatch failed: {exc}"
        execution.completed_at = utc_now_iso()
        execution.status = "ERROR"

    # Sync updated container metadata & clear stale pre-fix windows so verification measures fresh traffic
    if execution.status == "VERIFYING":
        await _sync_all_service_metadata()
        for svc_st in cp.detector.services.values():
            svc_st.window.clear()
            svc_st.first_anomalous_ts = None

    latest = await cp.store.get_incident(incident_id) or rec
    for idx, item in enumerate(latest.remediations):
        if item.exec_id == execution.exec_id:
            latest.remediations[idx] = execution
            break
    await cp.store.save_incident(latest)
    if cp.active_incident and cp.active_incident.incident_id == incident_id:
        cp.active_incident = latest
    cp.broadcaster.publish("incident", latest.model_dump(mode="json"))
    cp.broadcaster.publish("metrics", cp.build_metrics_payload())

    if execution.status == "VERIFYING":
        asyncio.create_task(
            _verify_remediation_recovery(incident_id, execution.exec_id, watched_services)
        )

    return execution


async def _verify_remediation_recovery(
    incident_id: str, exec_id: str, watched_services: list[str]
) -> None:
    await asyncio.sleep(REMEDIATION_VERIFY_SECONDS)
    await _sync_all_service_metadata()

    rec = await cp.store.get_incident(incident_id)
    if rec is None:
        return

    after_snaps = snapshot_metrics_for_services(
        cp.detector.get_service_metrics(), watched_services
    )
    verified, verify_note = evaluate_recovery_verified(after_snaps)

    now_iso = utc_now_iso()
    now_ms = int(time.time() * 1000)
    mttr_ms = max(1000, now_ms - rec.detected_at_epoch_ms)

    for idx, item in enumerate(rec.remediations):
        if item.exec_id == exec_id:
            item.after_metrics = after_snaps
            item.verified_at = now_iso
            item.status = "VERIFIED_RECOVERED" if verified else "VERIFICATION_FAILED"
            item.output_message = f"{item.output_message} | {verify_note}"
            if verified:
                item.mttr_ms = mttr_ms
            rec.remediations[idx] = item
            break

    if verified:
        rec.mttr_ms = mttr_ms
        cp.active_scenario = None

    await cp.store.save_incident(rec)
    if cp.active_incident and cp.active_incident.incident_id == incident_id:
        cp.active_incident = rec

    cp.broadcaster.publish("incident", rec.model_dump(mode="json"))
    cp.broadcaster.publish("metrics", cp.build_metrics_payload())


async def _run_rca_pipeline(incident_id: str) -> None:
    # Allow 1.8s settle window so multi-tier cross-service trace logs finish landing
    await asyncio.sleep(1.8)
    record = await cp.store.get_incident(incident_id)
    if record is None or record.status == "RESOLVED":
        return

    record.rca_status = "INVESTIGATING"
    await cp.store.save_incident(record)
    if cp.active_incident and cp.active_incident.incident_id == incident_id:
        cp.active_incident = record
    cp.broadcaster.publish("incident", record.model_dump(mode="json"))

    log_slice, trace_ids = cp.collect_correlated_slice()
    buffer_snapshot = list(cp.log_buffer)
    affected_services = list(
        dict.fromkeys([record.trigger_service] + [lg.service for lg in log_slice])
    )
    similar = await cp.store.find_similar_resolved(affected_services, limit=3)

    # Stream each tool call live over SSE from worker thread back onto event loop
    def _on_tool_step(step: InvestigationStep) -> None:
        if cp.active_incident and cp.active_incident.incident_id == incident_id:
            cp.active_incident.investigation_steps.append(step)
        if cp.loop is not None:
            cp.loop.call_soon_threadsafe(
                cp.broadcaster.publish,
                "investigation_step",
                {"incident_id": incident_id, "step": step.model_dump(mode="json")},
            )

    rca, rca_status, model_used, latency_ms, steps, deploy_diff = await asyncio.to_thread(
        analyze_incident,
        incident_id=record.incident_id,
        trigger_service=record.trigger_service,
        trigger_reason=record.trigger_reason,
        deploy_shas=record.deploy_shas,
        logs=log_slice,
        similar_incidents=similar,
        all_buffer_logs=buffer_snapshot,
        on_step=_on_tool_step,
    )

    latest = await cp.store.get_incident(incident_id) or record
    latest.rca = rca
    latest.rca_status = rca_status  # type: ignore[assignment]
    latest.rca_model = model_used
    latest.rca_latency_ms = latency_ms
    latest.investigation_steps = steps
    latest.deploy_diff = deploy_diff
    latest.anomalous_logs = log_slice
    latest.correlated_traces = trace_ids
    latest.similar_incident_ids = [s.incident_id for s in similar]

    await cp.store.save_incident(latest)
    await cp.store.save_log_snapshot(latest.incident_id, log_slice)

    if cp.active_incident and cp.active_incident.incident_id == latest.incident_id:
        cp.active_incident = latest

    cp.broadcaster.publish("incident", latest.model_dump(mode="json"))

    # Closed-loop AUTO_SAFE autonomy: execute safe remediation automatically if high confidence
    if (
        cp.autonomy_mode == "AUTO_SAFE"
        and latest.status != "RESOLVED"
        and rca.confidence >= 80
    ):
        for step in rca.mitigation_steps:
            if (
                step.action_type in SAFE_AUTONOMOUS_ACTIONS
                and step.target_service in SERVICE_URLS
            ):
                logger.info(
                    "AUTO_SAFE triggering %s on %s for %s (conf=%d%%)",
                    step.action_type,
                    step.target_service,
                    incident_id,
                    rca.confidence,
                )
                await _run_remediation_execution(
                    incident_id=incident_id,
                    action_type=step.action_type,
                    target_service=step.target_service,
                    step_title=step.step_title,
                    initiated_by="AUTO_SAFE",
                )
                break


async def _metrics_ticker() -> None:
    tick = 0
    while True:
        await asyncio.sleep(1.0)
        tick += 1
        if tick % 5 == 0:
            await _sync_all_service_metadata()
        cp.broadcaster.publish("metrics", cp.build_metrics_payload())


@asynccontextmanager
async def lifespan(_app: FastAPI):
    cp.loop = asyncio.get_running_loop()
    cp.http_client = httpx.AsyncClient()
    await cp.store.connect()
    existing = await cp.store.list_incidents(limit=10)
    for rec in existing:
        if rec.status in ("OPEN", "ACKNOWLEDGED"):
            cp.active_incident = rec
            cp.detector.active_incident_open = True
            break
    ticker = asyncio.create_task(_metrics_ticker())
    yield
    ticker.cancel()
    try:
        await ticker
    except asyncio.CancelledError:
        pass
    if cp.http_client is not None:
        await cp.http_client.aclose()
    cp.store.close()


app = FastAPI(title="Sentinel AIOps Control Plane V2", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "version": "2.0.0",
        "cluster": CLUSTER_NAME,
        "services": list(SERVICE_NAMES),
        "storage": cp.store.mode,
        "storage_error": cp.store.last_error,
        "gemini_configured": bool(GEMINI_API_KEY),
        "gemini_model": GEMINI_MODEL,
        "gemini_fallback_model": GEMINI_FALLBACK_MODEL,
        "groq_fallback_configured": bool(GROQ_API_KEY),
        "mongodb_ai_configured": bool(MONGODB_AI_API_KEY),
        "autonomy_mode": cp.autonomy_mode,
        "active_scenario": cp.active_scenario,
    }


@app.get("/api/state")
async def get_state():
    incidents = await cp.store.list_incidents(limit=30)
    return {
        "logs": [lg.model_dump(mode="json") for lg in list(cp.log_buffer)[-300:]],
        "active_incident": (
            cp.active_incident.model_dump(mode="json") if cp.active_incident else None
        ),
        "incidents": [inc.model_dump(mode="json") for inc in incidents],
        **cp.build_metrics_payload(),
    }


@app.get("/api/topology")
async def get_topology():
    return cp.detector.get_topology_snapshot().model_dump(mode="json")


@app.get("/api/services/{service}/diagnostics")
async def get_service_diagnostics(service: str):
    if service not in SERVICE_URLS or cp.http_client is None:
        raise HTTPException(status_code=404, detail=f"Unknown service '{service}'")
    return await fetch_service_diagnostics_async(cp.http_client, service)


@app.get("/api/traces")
async def list_traces(limit: int = Query(default=30, ge=1, le=100)):
    by_trace: dict[str, list[LogEntry]] = {}
    for lg in cp.log_buffer:
        by_trace.setdefault(lg.trace_id, []).append(lg)

    summaries: list[dict[str, Any]] = []
    for trace_id, entries in by_trace.items():
        if len(entries) < 2:
            continue
        has_error = any(e.level == "ERROR" or e.http_status >= 500 for e in entries)
        has_canary = any(e.is_canary for e in entries)
        max_lat = max(e.latency_ms for e in entries)
        latest_ts = max(e.timestamp for e in entries)
        services = list(dict.fromkeys(e.service for e in entries))
        summaries.append(
            {
                "trace_id": trace_id,
                "timestamp": latest_ts,
                "span_count": len(entries),
                "services": services,
                "duration_ms": round(max_lat, 1),
                "has_error": has_error,
                "has_canary": has_canary,
            }
        )
    summaries.sort(key=lambda s: s["timestamp"], reverse=True)
    return {"traces": summaries[:limit]}


@app.get("/api/traces/{trace_id}")
async def get_trace(trace_id: str):
    detail = build_trace_detail(trace_id, list(cp.log_buffer))
    if detail is None:
        # Also search active incident anomalous logs in case trace aged out of ring buffer
        if cp.active_incident and cp.active_incident.anomalous_logs:
            detail = build_trace_detail(trace_id, cp.active_incident.anomalous_logs)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Trace '{trace_id}' not found")
    return detail.model_dump(mode="json")


@app.post("/api/logs/ingest")
async def ingest_log(log: LogEntry):
    cp.log_buffer.append(log)
    cp.ingest_timestamps.append(time.monotonic())
    cp.broadcaster.publish("log", log.model_dump(mode="json"))

    trigger = cp.detector.ingest(log)
    if trigger is not None:
        incident_id = await cp.store.next_incident_id()
        now_iso = utc_now_iso()
        record = IncidentRecord(
            incident_id=incident_id,
            status="OPEN",
            rca_status="PENDING",
            rca_model=GEMINI_MODEL,
            opened_at=now_iso,
            detected_at_epoch_ms=int(time.time() * 1000),
            mttd_ms=trigger.mttd_ms,
            trigger_service=trigger.trigger_service,
            trigger_reason=trigger.trigger_reason,
            deploy_shas=cp.detector.get_deploy_shas(),
        )
        cp.active_incident = record
        await cp.store.save_incident(record)
        cp.broadcaster.publish("incident", record.model_dump(mode="json"))
        asyncio.create_task(_run_rca_pipeline(incident_id))
        logger.info(
            "Opened %s on %s (%s) MTTD=%dms",
            incident_id,
            trigger.trigger_service,
            trigger.trigger_reason,
            trigger.mttd_ms,
        )
        return {"status": "incident_opened", "incident_id": incident_id}

    return {"status": "ok"}


@app.get("/api/stream")
async def stream_events():
    queue = cp.broadcaster.subscribe()

    async def event_generator() -> AsyncGenerator[str, None]:
        try:
            snapshot = await get_state()
            yield f"event: snapshot\ndata: {json.dumps(snapshot)}\n\n"
            while True:
                try:
                    event_name, payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            cp.broadcaster.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/settings/autonomy")
async def update_autonomy(req: AutonomySettingsRequest):
    cp.autonomy_mode = req.mode
    cp.broadcaster.publish("metrics", cp.build_metrics_payload())
    return {"autonomy_mode": cp.autonomy_mode}


@app.get("/api/incidents")
async def list_incidents(
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
):
    items = await cp.store.list_incidents(status=status, limit=limit)
    return {"incidents": [inc.model_dump(mode="json") for inc in items]}


@app.get("/api/incidents/{incident_id}")
async def get_incident(incident_id: str):
    rec = await cp.store.get_incident(incident_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return rec.model_dump(mode="json")


@app.post("/api/incidents/{incident_id}/ack")
async def acknowledge_incident(incident_id: str):
    rec = await cp.store.get_incident(incident_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    if rec.status == "RESOLVED":
        return rec.model_dump(mode="json")
    rec.status = "ACKNOWLEDGED"
    rec.acknowledged_at = utc_now_iso()
    await cp.store.save_incident(rec)
    if cp.active_incident and cp.active_incident.incident_id == incident_id:
        cp.active_incident = rec
    cp.broadcaster.publish("incident", rec.model_dump(mode="json"))
    return rec.model_dump(mode="json")


@app.post("/api/incidents/{incident_id}/resolve")
async def resolve_incident(incident_id: str, body: ResolveIncidentRequest):
    rec = await cp.store.get_incident(incident_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    rec.status = "RESOLVED"
    rec.resolved_at = utc_now_iso()
    if rec.mttr_ms is None:
        rec.mttr_ms = max(1000, int(time.time() * 1000) - rec.detected_at_epoch_ms)
    rec.resolution_note = body.resolution_note.strip() or "Resolved by on-call SRE."
    await cp.store.save_incident(rec)

    if cp.active_incident and cp.active_incident.incident_id == incident_id:
        cp.active_incident = None
    cp.detector.mark_incident_closed()
    cp.broadcaster.publish("incident", rec.model_dump(mode="json"))
    cp.broadcaster.publish("metrics", cp.build_metrics_payload())
    return rec.model_dump(mode="json")


@app.post("/api/incidents/{incident_id}/remediate/dry-run")
async def dry_run_remediation(incident_id: str, req: RemediateRequest):
    rec = await cp.store.get_incident(incident_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    if req.target_service not in SERVICE_URLS or cp.http_client is None:
        raise HTTPException(status_code=400, detail=f"Unknown target service '{req.target_service}'")
    live_diag = await fetch_service_diagnostics_async(cp.http_client, req.target_service)
    return build_dry_run_preview(
        target_service=req.target_service,
        action_type=req.action_type,
        live_diag=live_diag,
    )


@app.post("/api/incidents/{incident_id}/remediate/execute")
async def execute_remediation_endpoint(incident_id: str, req: RemediateRequest):
    execution = await _run_remediation_execution(
        incident_id=incident_id,
        action_type=req.action_type,
        target_service=req.target_service,
        step_title=req.step_title,
        initiated_by="OPERATOR",
    )
    return execution.model_dump(mode="json")


@app.post("/api/incidents/{incident_id}/ask")
async def ask_incident_followup(incident_id: str, req: FollowUpQuestionRequest):
    rec = await cp.store.get_incident(incident_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Incident not found")

    similar = await cp.store.find_similar_resolved([rec.trigger_service], limit=2)
    qa = await asyncio.to_thread(
        answer_followup_question,
        incident=rec,
        question=req.question,
        all_buffer_logs=list(cp.log_buffer),
        similar_incidents=similar,
    )
    latest = await cp.store.get_incident(incident_id) or rec
    latest.followups.append(qa)
    await cp.store.save_incident(latest)
    if cp.active_incident and cp.active_incident.incident_id == incident_id:
        cp.active_incident = latest
    cp.broadcaster.publish("incident", latest.model_dump(mode="json"))
    return qa.model_dump(mode="json")


async def _dispatch_chaos(service_name: str, url: str, payload: dict) -> dict:
    if cp.http_client is None:
        return {"service": service_name, "ok": False, "error": "http_client unavailable"}
    try:
        resp = await cp.http_client.post(f"{url}/chaos", json=payload, timeout=3.0)
        return {"service": service_name, "ok": resp.status_code == 200, "body": resp.json()}
    except Exception as exc:
        return {"service": service_name, "ok": False, "error": str(exc)}


SCENARIO_TARGETS: dict[str, set[str]] = {
    "db_pool_exhaustion": {"db-proxy"},
    "cache_stampede": {"redis-cache"},
    "canary_bad_deploy": {"payments-svc"},
    "retry_storm_cascade": {"checkout-svc"},
    "oom_memory_leak": {"payments-svc"},
    "upstream_502_cascade": {"auth-svc"},
    "noisy_warn_decoy": {"api-gateway", "auth-svc"},
}


@app.post("/api/chaos/trigger")
async def trigger_chaos(req: ChaosTriggerRequest):
    cp.active_scenario = req.scenario
    if cp.active_incident is None:
        cp.detector.reset_for_recovery(clear_windows=False)

    targets = SCENARIO_TARGETS.get(req.scenario, set())
    tasks = []
    for svc_name, url in SERVICE_URLS.items():
        if svc_name in targets:
            payload = {"action": "inject", "scenario": req.scenario, "canary_pct": 35}
        else:
            payload = {"action": "recover", "scenario": None}
        tasks.append(_dispatch_chaos(svc_name, url, payload))

    results = await asyncio.gather(*tasks)
    await _sync_all_service_metadata()
    cp.broadcaster.publish("metrics", cp.build_metrics_payload())
    return {"scenario": req.scenario, "targets": results}


@app.post("/api/chaos/custom")
async def trigger_custom_chaos(req: CustomChaosRequest):
    if req.target_service not in SERVICE_URLS:
        raise HTTPException(status_code=400, detail=f"Unknown service '{req.target_service}'")
    cp.active_scenario = f"custom:{req.target_service}:{req.fault_mode}"
    if cp.active_incident is None:
        cp.detector.reset_for_recovery(clear_windows=False)

    tasks = []
    for svc_name, url in SERVICE_URLS.items():
        if svc_name == req.target_service:
            payload = {
                "action": "inject",
                "scenario": req.fault_mode,
                "intensity_pct": req.intensity_pct,
                "canary_pct": req.canary_pct,
            }
        else:
            payload = {"action": "recover", "scenario": None}
        tasks.append(_dispatch_chaos(svc_name, url, payload))

    results = await asyncio.gather(*tasks)
    await _sync_all_service_metadata()
    cp.broadcaster.publish("metrics", cp.build_metrics_payload())
    return {"scenario": cp.active_scenario, "targets": results}


@app.post("/api/chaos/recover")
async def recover_chaos():
    cp.active_scenario = None
    tasks = [
        _dispatch_chaos(svc_name, url, {"action": "recover", "scenario": None})
        for svc_name, url in SERVICE_URLS.items()
    ]
    results = await asyncio.gather(*tasks)
    cp.detector.reset_for_recovery(clear_windows=True)
    await _sync_all_service_metadata()
    cp.broadcaster.publish("metrics", cp.build_metrics_payload())
    return {"status": "recovered", "targets": results}
