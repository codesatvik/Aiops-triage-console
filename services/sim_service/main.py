import asyncio
import os
import random
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Literal, Optional

import httpx
from fastapi import FastAPI, Response
from pydantic import BaseModel

SERVICE_NAME = os.environ.get("SERVICE_NAME", "auth-svc")
SERVICE_PORT = int(os.environ.get("SERVICE_PORT", "8001"))
BACKEND_INGEST_URL = os.environ.get(
    "BACKEND_INGEST_URL", "http://backend:8000/api/logs/ingest"
)
DOWNSTREAM_URL = os.environ.get("DOWNSTREAM_URL", "").strip()
DEFAULT_DEPLOY_SHA = os.environ.get("DEPLOY_SHA", "c8f1a92")
EMIT_INTERVAL_SEC = float(os.environ.get("EMIT_INTERVAL_SEC", "1.2"))

SVC_PREFIX_MAP = {
    "auth-svc": "auth",
    "payments-svc": "pay",
    "db-proxy": "dbp",
}
SVC_PREFIX = SVC_PREFIX_MAP.get(SERVICE_NAME, SERVICE_NAME[:4])


class ChaosCommand(BaseModel):
    scenario: Optional[str] = None
    action: Literal["inject", "recover"] = "inject"
    deploy_sha: Optional[str] = None


class WorkRequest(BaseModel):
    trace_id: str
    upstream_service: Optional[str] = None
    upstream_error: Optional[str] = None


class ServiceState:
    def __init__(self) -> None:
        self.fault: Optional[str] = None
        self.deploy_sha: str = DEFAULT_DEPLOY_SHA
        self.oom_tick: int = 0
        self.last_work_ts: float = 0.0
        self.http_client: Optional[httpx.AsyncClient] = None


state = ServiceState()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def new_log_id() -> str:
    return f"log-{SVC_PREFIX}-{uuid.uuid4().hex[:8]}"


def new_trace_id() -> str:
    return f"tr-{uuid.uuid4().hex[:12]}"


async def emit_log(
    *,
    level: Literal["INFO", "WARN", "ERROR"],
    trace_id: str,
    latency_ms: float,
    http_status: int,
    cpu_pct: float,
    mem_pct: float,
    message: str,
) -> None:
    payload = {
        "timestamp": utc_now_iso(),
        "log_id": new_log_id(),
        "service": SERVICE_NAME,
        "level": level,
        "trace_id": trace_id,
        "latency_ms": round(latency_ms, 1),
        "http_status": http_status,
        "deploy_sha": state.deploy_sha,
        "cpu_pct": round(min(99.9, max(1.0, cpu_pct)), 1),
        "mem_pct": round(min(99.9, max(5.0, mem_pct)), 1),
        "message": message,
    }
    if state.http_client is None:
        return
    try:
        await state.http_client.post(BACKEND_INGEST_URL, json=payload, timeout=2.5)
    except Exception:
        # Never crash emitter if backend is restarting
        pass


async def handle_db_proxy_work(trace_id: str) -> tuple[int, float]:
    if state.fault == "db_pool_exhaustion":
        await asyncio.sleep(0.18)
        latency = random.uniform(920.0, 1740.0)
        queued = random.randint(36, 58)
        await emit_log(
            level="ERROR",
            trace_id=trace_id,
            latency_ms=latency,
            http_status=503,
            cpu_pct=random.uniform(76.0, 92.0),
            mem_pct=random.uniform(68.0, 76.0),
            message=(
                f"PgBouncer connection pool exhausted (100/100 active, {queued} queued) "
                f"— unclosed transaction leak introduced in deploy #{state.deploy_sha} [sqlstate=53300]"
            ),
        )
        return 503, latency

    await asyncio.sleep(0.015)
    latency = random.uniform(11.0, 27.0)
    pool_used = random.randint(10, 22)
    await emit_log(
        level="INFO",
        trace_id=trace_id,
        latency_ms=latency,
        http_status=200,
        cpu_pct=random.uniform(16.0, 29.0),
        mem_pct=random.uniform(39.0, 46.0),
        message=f"SELECT ledger_balances executed in {latency:.1f}ms (pool={pool_used}/100)",
    )
    return 200, latency


async def handle_payments_work(
    trace_id: str, upstream_error: Optional[str] = None
) -> tuple[int, float]:
    # Upstream 502 cascade propagated from auth-svc
    if state.fault == "upstream_502_cascade" or upstream_error == "auth_502_stall":
        await asyncio.sleep(0.14)
        latency = random.uniform(810.0, 1620.0)
        await emit_log(
            level="ERROR",
            trace_id=trace_id,
            latency_ms=latency,
            http_status=502,
            cpu_pct=random.uniform(44.0, 62.0),
            mem_pct=random.uniform(48.0, 56.0),
            message=(
                "502 Bad Gateway from auth-svc /v1/token/verify — "
                "cascading checkout authorization failure"
            ),
        )
        return 502, latency

    # OOM memory leak on payments-svc
    if state.fault == "oom_memory_leak":
        state.oom_tick += 1
        ramp = [66.0, 82.0, 93.5, 98.4, 99.1, 99.4]
        mem_val = ramp[min(state.oom_tick - 1, len(ramp) - 1)] + random.uniform(-0.3, 0.3)
        if state.oom_tick <= 1:
            latency = random.uniform(110.0, 210.0)
            await emit_log(
                level="WARN",
                trace_id=trace_id,
                latency_ms=latency,
                http_status=200,
                cpu_pct=random.uniform(62.0, 78.0),
                mem_pct=mem_val,
                message=(
                    f"Heap allocation spike detected in settlement worker "
                    f"(RSS {int(mem_val * 20.48)}MiB/2048MiB, GC pause 140ms)"
                ),
            )
            return 200, latency

        await asyncio.sleep(0.15)
        latency = random.uniform(680.0, 1450.0)
        restart_num = max(1, state.oom_tick - 1)
        await emit_log(
            level="ERROR",
            trace_id=trace_id,
            latency_ms=latency,
            http_status=503,
            cpu_pct=random.uniform(84.0, 97.0),
            mem_pct=min(99.7, max(98.1, mem_val)),
            message=(
                f"Container OOMKilled (Exit 137) — worker RSS 2046MiB/2048MiB cgroup limit exceeded; "
                f"CrashLoopBackOff restart #{restart_num} (deploy #{state.deploy_sha})"
            ),
        )
        return 503, latency

    # Normal or db_pool_exhaustion downstream call to db-proxy
    ds_status = 200
    ds_latency = 18.0
    if DOWNSTREAM_URL and state.http_client is not None:
        try:
            resp = await state.http_client.post(
                f"{DOWNSTREAM_URL}/work",
                json={"trace_id": trace_id, "upstream_service": SERVICE_NAME},
                timeout=3.0,
            )
            ds_status = resp.status_code
            body = resp.json()
            ds_latency = float(body.get("latency_ms", 20.0))
        except Exception:
            ds_status = 503
            ds_latency = 1200.0

    if ds_status >= 500 or state.fault == "db_pool_exhaustion":
        latency = max(ds_latency + random.uniform(110.0, 260.0), random.uniform(1050.0, 1950.0))
        await emit_log(
            level="ERROR",
            trace_id=trace_id,
            latency_ms=latency,
            http_status=503,
            cpu_pct=random.uniform(52.0, 68.0),
            mem_pct=random.uniform(52.0, 60.0),
            message=(
                "Upstream db-proxy 503 timeout on POST /v1/charges — "
                "pool acquisition exceeded 1000ms"
            ),
        )
        return 503, latency

    latency = ds_latency + random.uniform(6.0, 16.0)
    await emit_log(
        level="INFO",
        trace_id=trace_id,
        latency_ms=latency,
        http_status=200,
        cpu_pct=random.uniform(22.0, 36.0),
        mem_pct=random.uniform(44.0, 52.0),
        message=f"POST /v1/charges settled in {latency:.1f}ms (downstream=200)",
    )
    return 200, latency


async def run_auth_cycle() -> None:
    trace_id = new_trace_id()

    if state.fault == "noisy_warn_decoy":
        # Emit burst of benign deprecation WARNs with healthy latency & 200 OK
        for idx in range(2):
            warn_lat = random.uniform(14.0, 31.0)
            await emit_log(
                level="WARN",
                trace_id=trace_id if idx == 0 else new_trace_id(),
                latency_ms=warn_lat,
                http_status=200,
                cpu_pct=random.uniform(20.0, 31.0),
                mem_pct=random.uniform(37.0, 44.0),
                message=(
                    "Deprecated header X-Legacy-Client-Version on /v1/session — "
                    "removal scheduled in v4.2"
                ),
            )
        # Continue normal downstream chain so fleet remains healthy
        if DOWNSTREAM_URL and state.http_client is not None:
            try:
                await state.http_client.post(
                    f"{DOWNSTREAM_URL}/work",
                    json={"trace_id": trace_id, "upstream_service": SERVICE_NAME},
                    timeout=3.0,
                )
            except Exception:
                pass
        return

    if state.fault == "upstream_502_cascade":
        latency = random.uniform(760.0, 1500.0)
        status_code = random.choice([500, 502])
        await emit_log(
            level="ERROR",
            trace_id=trace_id,
            latency_ms=latency,
            http_status=status_code,
            cpu_pct=random.uniform(86.0, 96.0),
            mem_pct=random.uniform(54.0, 63.0),
            message=(
                f"RS256 token signing stalled — JWKS key-rotation mutex deadlock "
                f"on /v1/token/verify (deploy #{state.deploy_sha})"
            ),
        )
        # Propagate trace to payments-svc so cross-service 502 cascade shares trace_id
        if DOWNSTREAM_URL and state.http_client is not None:
            try:
                await state.http_client.post(
                    f"{DOWNSTREAM_URL}/work",
                    json={
                        "trace_id": trace_id,
                        "upstream_service": SERVICE_NAME,
                        "upstream_error": "auth_502_stall",
                    },
                    timeout=3.0,
                )
            except Exception:
                pass
        return

    # Standard path (covers healthy, db_pool_exhaustion cascade, and oom_memory_leak cascade)
    ds_status = 200
    ds_latency = 24.0
    if DOWNSTREAM_URL and state.http_client is not None:
        try:
            resp = await state.http_client.post(
                f"{DOWNSTREAM_URL}/work",
                json={"trace_id": trace_id, "upstream_service": SERVICE_NAME},
                timeout=3.5,
            )
            ds_status = resp.status_code
            body = resp.json()
            ds_latency = float(body.get("latency_ms", 25.0))
        except Exception:
            ds_status = 503
            ds_latency = 950.0

    if state.fault == "db_pool_exhaustion" or (
        ds_status >= 500 and state.fault != "oom_memory_leak"
    ):
        tail_latency = random.uniform(520.0, 1050.0)
        is_504 = random.random() < 0.35
        await emit_log(
            level="ERROR" if is_504 else "WARN",
            trace_id=trace_id,
            latency_ms=tail_latency,
            http_status=504 if is_504 else 200,
            cpu_pct=random.uniform(42.0, 58.0),
            mem_pct=random.uniform(42.0, 49.0),
            message=(
                "Session audit write degraded — downstream payments-svc tail latency spike "
                "(p99 > 900ms)"
            ),
        )
        return

    if state.fault == "oom_memory_leak" and ds_status >= 500:
        latency = random.uniform(410.0, 880.0)
        await emit_log(
            level="ERROR",
            trace_id=trace_id,
            latency_ms=latency,
            http_status=502,
            cpu_pct=random.uniform(34.0, 48.0),
            mem_pct=random.uniform(40.0, 47.0),
            message=(
                "Downstream payments-svc connection reset during session checkout — "
                "upstream peer closed socket (502)"
            ),
        )
        return

    latency = random.uniform(14.0, 32.0)
    await emit_log(
        level="INFO",
        trace_id=trace_id,
        latency_ms=latency,
        http_status=200,
        cpu_pct=random.uniform(18.0, 30.0),
        mem_pct=random.uniform(36.0, 43.0),
        message=f"JWT session verified for /v1/session in {latency:.1f}ms (downstream={ds_status})",
    )


async def background_emitter() -> None:
    await asyncio.sleep(1.0)
    while True:
        try:
            if SERVICE_NAME == "auth-svc":
                await run_auth_cycle()
            else:
                # If no /work trace arrived recently (e.g., upstream short-circuited), emit autonomous log
                now = time.monotonic()
                if now - state.last_work_ts >= max(EMIT_INTERVAL_SEC * 1.25, 1.4):
                    trace_id = new_trace_id()
                    if SERVICE_NAME == "db-proxy":
                        await handle_db_proxy_work(trace_id)
                    elif SERVICE_NAME == "payments-svc":
                        await handle_payments_work(trace_id)
        except Exception:
            pass
        await asyncio.sleep(EMIT_INTERVAL_SEC)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    state.http_client = httpx.AsyncClient()
    task = asyncio.create_task(background_emitter())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    if state.http_client is not None:
        await state.http_client.aclose()


app = FastAPI(title=f"Sim Service ({SERVICE_NAME})", lifespan=lifespan)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": SERVICE_NAME,
        "deploy_sha": state.deploy_sha,
        "active_fault": state.fault,
    }


@app.post("/chaos")
async def chaos(cmd: ChaosCommand):
    if cmd.action == "recover" or not cmd.scenario:
        state.fault = None
        state.oom_tick = 0
        state.deploy_sha = DEFAULT_DEPLOY_SHA
    else:
        state.fault = cmd.scenario
        state.oom_tick = 0
        if cmd.deploy_sha:
            state.deploy_sha = cmd.deploy_sha
    return {
        "service": SERVICE_NAME,
        "active_fault": state.fault,
        "deploy_sha": state.deploy_sha,
    }


@app.post("/work")
async def work(req: WorkRequest, response: Response):
    state.last_work_ts = time.monotonic()
    if SERVICE_NAME == "db-proxy":
        status_code, latency = await handle_db_proxy_work(req.trace_id)
    elif SERVICE_NAME == "payments-svc":
        status_code, latency = await handle_payments_work(
            req.trace_id, upstream_error=req.upstream_error
        )
    else:
        status_code, latency = 200, random.uniform(15.0, 28.0)

    response.status_code = status_code
    return {
        "service": SERVICE_NAME,
        "trace_id": req.trace_id,
        "http_status": status_code,
        "latency_ms": round(latency, 1),
    }
