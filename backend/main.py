import asyncio
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import logging
import time
from typing import AsyncGenerator, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import httpx

from backend.config import (
    CLUSTER_NAME,
    GEMINI_API_KEY,
    GEMINI_FALLBACK_MODEL,
    GEMINI_MODEL,
    RING_BUFFER_SIZE,
    SERVICE_URLS,
)
from backend.detector import AnomalyDetector
from backend.models import (
    ChaosTriggerRequest,
    IncidentRecord,
    LogEntry,
    ResolveIncidentRequest,
)
from backend.rca_agent import analyze_incident
from backend.storage import IncidentStore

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
        q: asyncio.Queue[tuple[str, dict]] = asyncio.Queue(maxsize=250)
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
        self.http_client: Optional[httpx.AsyncClient] = None

    def compute_logs_per_sec(self) -> float:
        now = time.monotonic()
        cutoff = now - 10.0
        while self.ingest_timestamps and self.ingest_timestamps[0] < cutoff:
            self.ingest_timestamps.popleft()
        return round(len(self.ingest_timestamps) / 10.0, 1)

    def collect_correlated_slice(self) -> tuple[list[LogEntry], list[str]]:
        recent = list(self.log_buffer)[-90:]
        anomalous_traces = {
            lg.trace_id
            for lg in recent
            if lg.level == "ERROR" or lg.http_status >= 500 or lg.latency_ms >= 150.0 or lg.mem_pct >= 90.0
        }
        selected = [
            lg
            for lg in recent
            if (
                lg.trace_id in anomalous_traces
                or lg.level == "ERROR"
                or lg.http_status >= 500
                or lg.mem_pct >= 88.0
            )
        ]
        if not selected:
            selected = recent[-25:]
        return selected[-35:], sorted(anomalous_traces)[-15:]

    def build_metrics_payload(self) -> dict:
        return {
            "services": [m.model_dump(mode="json") for m in self.detector.get_service_metrics()],
            "logs_per_sec": self.compute_logs_per_sec(),
            "gate_suppressed_count": self.detector.gate_suppressed_count,
            "active_scenario": self.active_scenario,
            "storage_mode": self.store.mode,
            "cluster": CLUSTER_NAME,
            "gemini_model": GEMINI_MODEL,
        }


cp = ControlPlaneState()


async def _run_rca_pipeline(incident_id: str) -> None:
    # Allow 1.5s settle window so cross-service correlated trace logs finish landing from all 3 containers
    await asyncio.sleep(1.5)
    record = await cp.store.get_incident(incident_id)
    if record is None or record.status == "RESOLVED":
        return

    log_slice, trace_ids = cp.collect_correlated_slice()
    affected_services = list(dict.fromkeys([record.trigger_service] + [lg.service for lg in log_slice]))
    similar = await cp.store.find_similar_resolved(affected_services, limit=2)

    rca, rca_status, model_used, latency_ms = await asyncio.to_thread(
        analyze_incident,
        incident_id=record.incident_id,
        trigger_service=record.trigger_service,
        trigger_reason=record.trigger_reason,
        deploy_shas=record.deploy_shas,
        logs=log_slice,
        similar_incidents=similar,
    )

    # Re-fetch in case operator acknowledged/resolved while Gemini was running
    latest = await cp.store.get_incident(incident_id) or record
    latest.rca = rca
    latest.rca_status = rca_status  # type: ignore[assignment]
    latest.rca_model = model_used
    latest.rca_latency_ms = latency_ms
    latest.anomalous_logs = log_slice
    latest.correlated_traces = trace_ids
    latest.similar_incident_ids = [s.incident_id for s in similar]

    await cp.store.save_incident(latest)
    await cp.store.save_log_snapshot(latest.incident_id, log_slice)

    if cp.active_incident and cp.active_incident.incident_id == latest.incident_id:
        cp.active_incident = latest

    cp.broadcaster.publish("incident", latest.model_dump(mode="json"))


async def _metrics_ticker() -> None:
    while True:
        await asyncio.sleep(1.0)
        cp.broadcaster.publish("metrics", cp.build_metrics_payload())


@asynccontextmanager
async def lifespan(_app: FastAPI):
    cp.http_client = httpx.AsyncClient()
    await cp.store.connect()
    # Hydrate any existing OPEN/ACKNOWLEDGED incident from MongoDB Atlas on restart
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


app = FastAPI(title="Sentinel AIOps Control Plane", lifespan=lifespan)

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
        "cluster": CLUSTER_NAME,
        "storage": cp.store.mode,
        "storage_error": cp.store.last_error,
        "gemini_configured": bool(GEMINI_API_KEY),
        "gemini_model": GEMINI_MODEL,
        "gemini_fallback_model": GEMINI_FALLBACK_MODEL,
        "active_scenario": cp.active_scenario,
    }


@app.get("/api/state")
async def get_state():
    incidents = await cp.store.list_incidents(limit=30)
    return {
        "logs": [lg.model_dump(mode="json") for lg in list(cp.log_buffer)[-200:]],
        "active_incident": (
            cp.active_incident.model_dump(mode="json") if cp.active_incident else None
        ),
        "incidents": [inc.model_dump(mode="json") for inc in incidents],
        **cp.build_metrics_payload(),
    }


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
            # Immediately push initial snapshot on connect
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
    rec.resolution_note = body.resolution_note.strip() or "Resolved by on-call SRE."
    await cp.store.save_incident(rec)

    if cp.active_incident and cp.active_incident.incident_id == incident_id:
        cp.active_incident = None
    cp.detector.mark_incident_closed()
    cp.broadcaster.publish("incident", rec.model_dump(mode="json"))
    cp.broadcaster.publish("metrics", cp.build_metrics_payload())
    return rec.model_dump(mode="json")


async def _dispatch_chaos(service_name: str, url: str, payload: dict) -> dict:
    if cp.http_client is None:
        return {"service": service_name, "ok": False, "error": "http_client unavailable"}
    try:
        resp = await cp.http_client.post(f"{url}/chaos", json=payload, timeout=3.0)
        return {"service": service_name, "ok": resp.status_code == 200, "body": resp.json()}
    except Exception as exc:
        return {"service": service_name, "ok": False, "error": str(exc)}


@app.post("/api/chaos/trigger")
async def trigger_chaos(req: ChaosTriggerRequest):
    cp.active_scenario = req.scenario
    # Allow clean incident triggering for new real fault scenarios if no incident is open
    if cp.active_incident is None:
        cp.detector.reset_for_recovery(clear_windows=False)

    tasks = []
    for svc_name, url in SERVICE_URLS.items():
        if req.scenario == "db_pool_exhaustion":
            payload = {"action": "inject", "scenario": "db_pool_exhaustion"}
        elif req.scenario == "oom_memory_leak":
            if svc_name in ("payments-svc", "auth-svc"):
                payload = {"action": "inject", "scenario": "oom_memory_leak"}
            else:
                payload = {"action": "recover", "scenario": None}
        elif req.scenario == "upstream_502_cascade":
            if svc_name in ("auth-svc", "payments-svc"):
                payload = {"action": "inject", "scenario": "upstream_502_cascade"}
            else:
                payload = {"action": "recover", "scenario": None}
        elif req.scenario == "noisy_warn_decoy":
            if svc_name == "auth-svc":
                payload = {"action": "inject", "scenario": "noisy_warn_decoy"}
            else:
                payload = {"action": "recover", "scenario": None}
        else:
            payload = {"action": "recover", "scenario": None}

        tasks.append(_dispatch_chaos(svc_name, url, payload))

    results = await asyncio.gather(*tasks)
    cp.broadcaster.publish("metrics", cp.build_metrics_payload())
    return {"scenario": req.scenario, "targets": results}


@app.post("/api/chaos/recover")
async def recover_chaos():
    cp.active_scenario = None
    tasks = [
        _dispatch_chaos(svc_name, url, {"action": "recover", "scenario": None})
        for svc_name, url in SERVICE_URLS.items()
    ]
    results = await asyncio.gather(*tasks)
    cp.detector.reset_for_recovery(clear_windows=True)
    cp.broadcaster.publish("metrics", cp.build_metrics_payload())
    return {"status": "recovered", "targets": results}
