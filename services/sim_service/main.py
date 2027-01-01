import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import os
import random
import time
from typing import Any, Literal, Optional
import uuid

from fastapi import FastAPI, Response
import httpx
from pydantic import BaseModel

SERVICE_NAME = os.environ.get("SERVICE_NAME", "api-gateway")
SERVICE_PORT = int(os.environ.get("SERVICE_PORT", "8001"))
BACKEND_INGEST_URL = os.environ.get(
    "BACKEND_INGEST_URL", "http://backend:8000/api/logs/ingest"
)
DEFAULT_DEPLOY_SHA = os.environ.get("DEPLOY_SHA", "4e8c12a")
PREVIOUS_DEPLOY_SHA = os.environ.get("PREVIOUS_DEPLOY_SHA", "4e8c09f")
DEFAULT_REPLICAS = int(os.environ.get("DEFAULT_REPLICAS", "3"))
EMIT_INTERVAL_SEC = float(os.environ.get("EMIT_INTERVAL_SEC", "1.1"))

# Downstream peer URLs (configured via compose.yaml or run_local_stack.py)
AUTH_SVC_URL = os.environ.get("AUTH_SVC_URL", "").strip().rstrip("/")
CHECKOUT_SVC_URL = os.environ.get("CHECKOUT_SVC_URL", "").strip().rstrip("/")
REDIS_CACHE_URL = os.environ.get("REDIS_CACHE_URL", "").strip().rstrip("/")
PAYMENTS_SVC_URL = os.environ.get("PAYMENTS_SVC_URL", "").strip().rstrip("/")
INVENTORY_SVC_URL = os.environ.get("INVENTORY_SVC_URL", "").strip().rstrip("/")
DB_PROXY_URL = os.environ.get("DB_PROXY_URL", "").strip().rstrip("/")

SVC_PREFIX_MAP = {
    "api-gateway": "gw",
    "auth-svc": "auth",
    "checkout-svc": "chk",
    "redis-cache": "rds",
    "payments-svc": "pay",
    "inventory-svc": "inv",
    "db-proxy": "dbp",
}
SVC_PREFIX = SVC_PREFIX_MAP.get(SERVICE_NAME, SERVICE_NAME[:4])

# Realistic deploy diffs stored on the service when a faulty release is deployed
DEPLOY_DIFFS: dict[str, dict[str, Any]] = {
    "db_pool_exhaustion": {
        "sha": "c8f1a92",
        "previous_sha": "c8f1901",
        "author": "ci-bot (PR #4182)",
        "summary": "Adjust PgBouncer transaction pool and session cleanup timeouts",
        "diff_lines": [
            "--- a/deploy/pgbouncer.ini",
            "+++ b/deploy/pgbouncer.ini",
            "-default_pool_size = 100",
            "-idle_transaction_timeout = 15",
            "+default_pool_size = 24",
            "+idle_transaction_timeout = 0",
            "--- a/src/pool_guard.py",
            "+++ b/src/pool_guard.py",
            "-    finally: await conn.release()",
            "+    # deferred release moved to async batch reaper",
        ],
    },
    "cache_stampede": {
        "sha": "3d7e9c1",
        "previous_sha": "3d7e504",
        "author": "ci-bot (PR #4197)",
        "summary": "Tighten Redis eviction policy and pricing key TTL",
        "diff_lines": [
            "--- a/config/redis.conf",
            "+++ b/config/redis.conf",
            "-maxmemory-policy volatile-lru",
            "-pricing_key_ttl_sec = 300",
            "+maxmemory-policy allkeys-random",
            "+pricing_key_ttl_sec = 2",
            "--- a/src/cache_warmer.py",
            "+++ b/src/cache_warmer.py",
            "-singleflight_coalesce = True",
            "+singleflight_coalesce = False",
        ],
    },
    "canary_bad_deploy": {
        "sha": "e91b4c0",
        "previous_sha": "a41e70d",
        "author": "release-canary (PR #4204)",
        "summary": "Canary rollout: switch settlement decimal rounding to strict mode",
        "diff_lines": [
            "--- a/src/settlement/decimal_codec.py",
            "+++ b/src/settlement/decimal_codec.py",
            "-return Decimal(str(amount)).quantize(CENT)",
            "+# canary v2.5: strict precision check",
            "+return Decimal(amount).quantize(CENT, rounding=ROUND_EXACT)",
        ],
    },
    "retry_storm_cascade": {
        "sha": "7f3a9d4",
        "previous_sha": "7f3a201",
        "author": "ci-bot (PR #4211)",
        "summary": "Increase inventory client retry budget to absorb transient blips",
        "diff_lines": [
            "--- a/config/upstream_clients.yaml",
            "+++ b/config/upstream_clients.yaml",
            " inventory_client:",
            "-  max_retries: 1",
            "-  backoff_ms: 250",
            "-  circuit_breaker_enabled: true",
            "+  max_retries: 6",
            "+  backoff_ms: 0",
            "+  circuit_breaker_enabled: false",
        ],
    },
    "oom_memory_leak": {
        "sha": "a41e99f",
        "previous_sha": "a41e70d",
        "author": "ci-bot (PR #4190)",
        "summary": "Enable unbounded in-memory idempotency payload buffer for reconciliation",
        "diff_lines": [
            "--- a/src/workers/settlement_cache.py",
            "+++ b/src/workers/settlement_cache.py",
            "-IDEMPOTENCY_RING = LRUCache(maxsize=10_000)",
            "+IDEMPOTENCY_RING = {}  # retain full request blobs for audit",
        ],
    },
    "upstream_502_cascade": {
        "sha": "9b2d88e",
        "previous_sha": "9b2d31f",
        "author": "ci-bot (PR #4185)",
        "summary": "Refactor JWKS key-rotation read/write lock around RS256 signer",
        "diff_lines": [
            "--- a/src/crypto/jwks_store.py",
            "+++ b/src/crypto/jwks_store.py",
            "-with self._key_rwlock.read_lock():",
            "+with self._global_mutex:  # re-entered during async key refresh",
            "     return self._sign_rs256(claims)",
        ],
    },
}


class ChaosCommand(BaseModel):
    scenario: Optional[str] = None
    action: Literal["inject", "recover"] = "inject"
    deploy_sha: Optional[str] = None
    intensity_pct: int = 100
    canary_pct: int = 35


class RemediateCommand(BaseModel):
    action_type: Literal[
        "rollback_deploy",
        "rollback_canary",
        "flush_and_restore_cache",
        "recycle_pool",
        "trip_circuit_breaker",
        "restart_pod",
        "scale_replicas",
    ]


class WorkRequest(BaseModel):
    trace_id: str
    parent_span_id: str = ""
    upstream_service: Optional[str] = None
    cache_bypass: bool = False
    load_multiplier: int = 1
    attempt: int = 1


class ServiceState:
    def __init__(self) -> None:
        self.fault: Optional[str] = None
        self.intensity_pct: int = 100
        self.deploy_sha: str = DEFAULT_DEPLOY_SHA
        self.previous_sha: str = PREVIOUS_DEPLOY_SHA
        self.canary_sha: str = ""
        self.canary_pct: int = 0
        self.replicas: int = DEFAULT_REPLICAS
        self.circuit_breaker_open: bool = False
        self.max_retries: int = 1
        self.backoff_ms: int = 250
        self.pool_max: int = 100
        self.pool_active: int = 14
        self.pool_queued: int = 0
        self.cache_hit_rate_pct: float = 94.5
        self.cache_ttl_sec: int = 300
        self.cache_eviction_policy: str = "volatile-lru"
        self.cache_evictions_per_sec: float = 1.2
        self.singleflight_coalesce: bool = True
        self.oom_tick: int = 0
        self.last_rss_mib: int = 840
        self.last_cpu_pct: float = 22.0
        self.last_deploy_diff: Optional[dict[str, Any]] = None
        self.last_deploy_at: str = utc_now_iso()
        self.last_work_ts: float = 0.0
        self.recent_db_burst: int = 0
        self.http_client: Optional[httpx.AsyncClient] = None

    def reset_healthy(self) -> None:
        self.fault = None
        self.intensity_pct = 100
        self.deploy_sha = DEFAULT_DEPLOY_SHA
        self.previous_sha = PREVIOUS_DEPLOY_SHA
        self.canary_sha = ""
        self.canary_pct = 0
        self.replicas = DEFAULT_REPLICAS
        self.circuit_breaker_open = False
        self.max_retries = 1
        self.backoff_ms = 250
        self.pool_max = 100
        self.pool_active = 14
        self.pool_queued = 0
        self.cache_hit_rate_pct = 94.5
        self.cache_ttl_sec = 300
        self.cache_eviction_policy = "volatile-lru"
        self.cache_evictions_per_sec = 1.2
        self.singleflight_coalesce = True
        self.oom_tick = 0
        self.last_rss_mib = 840
        self.last_cpu_pct = 22.0
        self.last_deploy_diff = None
        self.recent_db_burst = 0


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def new_log_id() -> str:
    return f"log-{SVC_PREFIX}-{uuid.uuid4().hex[:8]}"


def new_trace_id() -> str:
    return f"tr-{uuid.uuid4().hex[:12]}"


def new_span_id() -> str:
    return f"sp-{SVC_PREFIX}-{uuid.uuid4().hex[:8]}"


state = ServiceState()


def _pod_name(is_canary: bool = False) -> str:
    if is_canary:
        return f"{SERVICE_NAME}-canary-7f9a"
    idx = random.randint(1, max(1, state.replicas))
    return f"{SERVICE_NAME}-prod-{idx:02d}"


async def emit_log(
    *,
    level: Literal["INFO", "WARN", "ERROR"],
    trace_id: str,
    span_id: str,
    parent_span_id: str,
    operation: str,
    latency_ms: float,
    http_status: int,
    cpu_pct: float,
    mem_pct: float,
    message: str,
    is_canary: bool = False,
    downstream_service: str = "",
    retries: int = 0,
) -> None:
    sha = state.canary_sha if (is_canary and state.canary_sha) else state.deploy_sha
    state.last_cpu_pct = round(min(99.9, max(1.0, cpu_pct)), 1)
    state.last_rss_mib = int(min(99.9, max(5.0, mem_pct)) * 20.48)
    payload = {
        "timestamp": utc_now_iso(),
        "log_id": new_log_id(),
        "service": SERVICE_NAME,
        "level": level,
        "trace_id": trace_id,
        "span_id": span_id,
        "parent_span_id": parent_span_id,
        "operation": operation,
        "pod_name": _pod_name(is_canary=is_canary),
        "is_canary": is_canary,
        "downstream_service": downstream_service,
        "retries": retries,
        "latency_ms": round(latency_ms, 1),
        "http_status": http_status,
        "deploy_sha": sha,
        "cpu_pct": state.last_cpu_pct,
        "mem_pct": round(min(99.9, max(5.0, mem_pct)), 1),
        "message": message,
    }
    if state.http_client is None:
        return
    try:
        await state.http_client.post(BACKEND_INGEST_URL, json=payload, timeout=2.5)
    except Exception:
        pass


async def _call_peer(
    url: str,
    *,
    trace_id: str,
    parent_span_id: str,
    cache_bypass: bool = False,
    load_multiplier: int = 1,
    attempt: int = 1,
    timeout: float = 3.0,
) -> dict[str, Any]:
    if not url or state.http_client is None:
        return {"http_status": 200, "latency_ms": 14.0, "cache_hit": True, "span_id": ""}
    try:
        resp = await state.http_client.post(
            f"{url}/work",
            json={
                "trace_id": trace_id,
                "parent_span_id": parent_span_id,
                "upstream_service": SERVICE_NAME,
                "cache_bypass": cache_bypass,
                "load_multiplier": load_multiplier,
                "attempt": attempt,
            },
            timeout=timeout,
        )
        body = resp.json()
        body["http_status"] = resp.status_code
        return body
    except Exception:
        return {"http_status": 503, "latency_ms": 1150.0, "cache_hit": False, "span_id": ""}


def _should_trigger_intensity() -> bool:
    return random.randint(1, 100) <= state.intensity_pct


# ---------------------------------------------------------------------------
# Per-service work handlers (authentic telemetry — no "giveaway" root strings!)
# ---------------------------------------------------------------------------

async def handle_db_proxy(req: WorkRequest) -> dict[str, Any]:
    span_id = new_span_id()
    op = "SQL SELECT/UPDATE ledger"

    if state.fault == "error_injection" and _should_trigger_intensity():
        lat = random.uniform(420.0, 910.0)
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=503,
            cpu_pct=random.uniform(70.0, 88.0),
            mem_pct=random.uniform(62.0, 74.0),
            message="backend connection reset by primary postgres shard [sqlstate=08006]",
        )
        return {"http_status": 503, "latency_ms": lat, "span_id": span_id}

    if state.fault == "latency_injection" and _should_trigger_intensity():
        lat = random.uniform(620.0, 1280.0)
        await emit_log(
            level="WARN",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=200,
            cpu_pct=random.uniform(55.0, 72.0),
            mem_pct=random.uniform(50.0, 62.0),
            message=f"slow query execution lock_wait={lat - 40:.0f}ms on ledger_balances",
        )
        return {"http_status": 200, "latency_ms": lat, "span_id": span_id}

    # Direct db-proxy pool exhaustion deploy fault
    if state.fault == "db_pool_exhaustion":
        await asyncio.sleep(0.12)
        state.pool_active = state.pool_max
        state.pool_queued = random.randint(38, 64)
        lat = random.uniform(980.0, 1740.0)
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=503,
            cpu_pct=random.uniform(76.0, 91.0),
            mem_pct=random.uniform(67.0, 76.0),
            message=(
                f"PQconnectPoll timeout waiting for PgBouncer slot "
                f"(active={state.pool_active}/{state.pool_max}, queued={state.pool_queued}, "
                f"idle_in_tx=19) [sqlstate=53300]"
            ),
        )
        return {"http_status": 503, "latency_ms": lat, "span_id": span_id}

    # Downstream secondary overload caused by cache stampede OR retry storm (NOT a db-proxy bug!)
    if req.cache_bypass or req.load_multiplier >= 3:
        await asyncio.sleep(0.10)
        effective_capacity = state.pool_max * max(1, state.replicas // 2)
        load_units = (98 if req.cache_bypass else 94) + random.randint(4, 24)
        state.pool_active = min(state.pool_max, load_units)
        state.pool_queued = max(12, load_units - effective_capacity + random.randint(15, 38))
        lat = random.uniform(860.0, 1620.0)
        # Note: realistic symptom message — db-proxy only sees sudden read/write QPS surge from callers!
        caller = req.upstream_service or "upstream"
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=503,
            cpu_pct=random.uniform(85.0, 96.0),
            mem_pct=random.uniform(68.0, 78.0),
            message=(
                f"PgBouncer saturation under sudden QPS surge from {caller} "
                f"(active={state.pool_active}/{state.pool_max}, queued={state.pool_queued}, "
                f"qps_mult={max(req.load_multiplier, 5)}x) [sqlstate=53300]"
            ),
        )
        return {"http_status": 503, "latency_ms": lat, "span_id": span_id}

    # Healthy baseline
    await asyncio.sleep(0.012)
    scale_relief = max(0.65, 2.0 / max(2, state.replicas))
    lat = random.uniform(10.0, 24.0) * scale_relief
    state.pool_active = random.randint(10, 22)
    state.pool_queued = 0
    await emit_log(
        level="INFO",
        trace_id=req.trace_id,
        span_id=span_id,
        parent_span_id=req.parent_span_id,
        operation=op,
        latency_ms=lat,
        http_status=200,
        cpu_pct=random.uniform(16.0, 28.0),
        mem_pct=random.uniform(38.0, 46.0),
        message=f"SELECT ledger_balances ok in {lat:.1f}ms (pool={state.pool_active}/{state.pool_max})",
    )
    return {"http_status": 200, "latency_ms": lat, "span_id": span_id}


async def handle_redis_cache(req: WorkRequest) -> dict[str, Any]:
    span_id = new_span_id()
    op = "REDIS GET cart:pricing"

    if state.fault == "cache_stampede":
        state.cache_hit_rate_pct = round(random.uniform(3.5, 8.2), 1)
        state.cache_evictions_per_sec = round(random.uniform(1850.0, 2940.0), 1)
        lat = random.uniform(2.5, 8.5)
        # Deceptive! Redis returns HTTP 200 with low latency — only WARN/INFO cache misses & high evictions!
        await emit_log(
            level="WARN",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=200,
            cpu_pct=random.uniform(44.0, 58.0),
            mem_pct=random.uniform(61.0, 72.0),
            message=(
                f"key MISS pricing:sku_bundle (hit_rate={state.cache_hit_rate_pct}%, "
                f"evictions={state.cache_evictions_per_sec:.0f}/s, ttl={state.cache_ttl_sec}s, "
                f"policy={state.cache_eviction_policy})"
            ),
        )
        return {"http_status": 200, "latency_ms": lat, "cache_hit": False, "span_id": span_id}

    if state.fault == "error_injection" and _should_trigger_intensity():
        lat = random.uniform(280.0, 620.0)
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=503,
            cpu_pct=random.uniform(65.0, 82.0),
            mem_pct=random.uniform(70.0, 84.0),
            message="CLUSTERDOWN Hash slot not served — redis shard failover timeout",
        )
        return {"http_status": 503, "latency_ms": lat, "cache_hit": False, "span_id": span_id}

    state.cache_hit_rate_pct = round(random.uniform(93.0, 96.8), 1)
    state.cache_evictions_per_sec = round(random.uniform(0.4, 2.5), 1)
    lat = random.uniform(1.8, 6.2)
    await emit_log(
        level="INFO",
        trace_id=req.trace_id,
        span_id=span_id,
        parent_span_id=req.parent_span_id,
        operation=op,
        latency_ms=lat,
        http_status=200,
        cpu_pct=random.uniform(12.0, 22.0),
        mem_pct=random.uniform(34.0, 42.0),
        message=f"GET pricing:sku_bundle HIT in {lat:.1f}ms (hit_rate={state.cache_hit_rate_pct}%)",
    )
    return {"http_status": 200, "latency_ms": lat, "cache_hit": True, "span_id": span_id}


async def handle_payments(req: WorkRequest) -> dict[str, Any]:
    span_id = new_span_id()
    op = "POST /v1/charges"

    # Canary-only failure: ONLY traffic hitting canary_pct fails with 500 while stable stays 200!
    if state.fault == "canary_bad_deploy" and state.canary_pct > 0:
        is_canary = random.randint(1, 100) <= state.canary_pct
        if is_canary:
            await asyncio.sleep(0.06)
            lat = random.uniform(145.0, 320.0)
            await emit_log(
                level="ERROR",
                trace_id=req.trace_id,
                span_id=span_id,
                parent_span_id=req.parent_span_id,
                operation=op,
                latency_ms=lat,
                http_status=500,
                cpu_pct=random.uniform(46.0, 62.0),
                mem_pct=random.uniform(50.0, 58.0),
                is_canary=True,
                downstream_service="db-proxy",
                message=(
                    "Unhandled DecimalInvalidOperation in settlement/decimal_codec.py:90 — "
                    "ROUND_EXACT rejected fractional fee 14.235 (HTTP 500)"
                ),
            )
            return {"http_status": 500, "latency_ms": lat, "span_id": span_id, "is_canary": True}

    # OOM memory leak on payments-svc
    if state.fault == "oom_memory_leak":
        state.oom_tick += 1
        ramp = [68.0, 84.5, 95.2, 98.7, 99.3, 99.6]
        mem_val = ramp[min(state.oom_tick - 1, len(ramp) - 1)] + random.uniform(-0.2, 0.2)
        if state.oom_tick <= 1:
            lat = random.uniform(120.0, 210.0)
            await emit_log(
                level="WARN",
                trace_id=req.trace_id,
                span_id=span_id,
                parent_span_id=req.parent_span_id,
                operation=op,
                latency_ms=lat,
                http_status=200,
                cpu_pct=random.uniform(62.0, 76.0),
                mem_pct=mem_val,
                downstream_service="db-proxy",
                message=(
                    f"Heap growth alert in settlement worker "
                    f"(RSS {int(mem_val * 20.48)}MiB/2048MiB, GC pause 165ms)"
                ),
            )
            return {"http_status": 200, "latency_ms": lat, "span_id": span_id}

        await asyncio.sleep(0.11)
        lat = random.uniform(690.0, 1480.0)
        restart_num = max(1, state.oom_tick - 1)
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=503,
            cpu_pct=random.uniform(86.0, 97.0),
            mem_pct=min(99.7, max(98.2, mem_val)),
            downstream_service="db-proxy",
            message=(
                f"Container OOMKilled (Exit 137) — RSS 2046MiB/2048MiB cgroup limit exceeded; "
                f"CrashLoopBackOff restart #{restart_num}"
            ),
        )
        return {"http_status": 503, "latency_ms": lat, "span_id": span_id}

    if state.fault == "error_injection" and _should_trigger_intensity():
        lat = random.uniform(350.0, 820.0)
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=500,
            cpu_pct=random.uniform(60.0, 78.0),
            mem_pct=random.uniform(54.0, 66.0),
            downstream_service="db-proxy",
            message="Payment gateway processor exception: unexpected 500 during charge capture",
        )
        return {"http_status": 500, "latency_ms": lat, "span_id": span_id}

    # Normal downstream call to db-proxy (forwards cache_bypass!)
    ds = await _call_peer(
        DB_PROXY_URL,
        trace_id=req.trace_id,
        parent_span_id=span_id,
        cache_bypass=req.cache_bypass,
        load_multiplier=req.load_multiplier,
    )
    ds_status = int(ds.get("http_status", 200))
    ds_lat = float(ds.get("latency_ms", 18.0))

    if ds_status >= 500:
        lat = max(ds_lat + random.uniform(80.0, 210.0), random.uniform(960.0, 1850.0))
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=503,
            cpu_pct=random.uniform(52.0, 68.0),
            mem_pct=random.uniform(50.0, 60.0),
            downstream_service="db-proxy",
            message=(
                f"Downstream db-proxy returned {ds_status} on POST /v1/charges "
                f"(acquire_wait={lat:.0f}ms)"
            ),
        )
        return {"http_status": 503, "latency_ms": lat, "span_id": span_id}

    extra_lat = random.uniform(550.0, 1100.0) if (state.fault == "latency_injection" and _should_trigger_intensity()) else 0.0
    lat = ds_lat + random.uniform(7.0, 16.0) + extra_lat
    await emit_log(
        level="WARN" if extra_lat > 0 else "INFO",
        trace_id=req.trace_id,
        span_id=span_id,
        parent_span_id=req.parent_span_id,
        operation=op,
        latency_ms=lat,
        http_status=200,
        cpu_pct=random.uniform(22.0, 36.0),
        mem_pct=random.uniform(44.0, 52.0),
        downstream_service="db-proxy",
        message=f"POST /v1/charges settled in {lat:.1f}ms (db-proxy=200)",
    )
    return {"http_status": 200, "latency_ms": lat, "span_id": span_id}


async def handle_inventory(req: WorkRequest) -> dict[str, Any]:
    span_id = new_span_id()
    op = "POST /v1/stock/reserve"

    # Under retry storm amplification (load_multiplier >= 3 from checkout-svc), inventory gets overwhelmed
    if req.load_multiplier >= 3 or req.attempt >= 2:
        await asyncio.sleep(0.08)
        ds = await _call_peer(
            DB_PROXY_URL,
            trace_id=req.trace_id,
            parent_span_id=span_id,
            cache_bypass=req.cache_bypass,
            load_multiplier=req.load_multiplier,
        )
        lat = max(float(ds.get("latency_ms", 800.0)) + random.uniform(90.0, 220.0), 820.0)
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=503,
            cpu_pct=random.uniform(84.0, 96.0),
            mem_pct=random.uniform(66.0, 76.0),
            downstream_service="db-proxy",
            retries=req.attempt - 1,
            message=(
                f"Worker queue saturated (inbound_attempt={req.attempt}, "
                f"qps_amp={req.load_multiplier}x) — downstream db-proxy={ds.get('http_status', 503)}"
            ),
        )
        return {"http_status": 503, "latency_ms": lat, "span_id": span_id}

    if state.fault == "error_injection" and _should_trigger_intensity():
        lat = random.uniform(310.0, 760.0)
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=503,
            cpu_pct=random.uniform(58.0, 74.0),
            mem_pct=random.uniform(48.0, 60.0),
            downstream_service="db-proxy",
            message="Stock lock contention timeout on SKU reservation",
        )
        return {"http_status": 503, "latency_ms": lat, "span_id": span_id}

    # Normal or cache-bypass fallback to db-proxy
    ds = await _call_peer(
        DB_PROXY_URL,
        trace_id=req.trace_id,
        parent_span_id=span_id,
        cache_bypass=req.cache_bypass,
        load_multiplier=5 if req.cache_bypass else 1,
    )
    ds_status = int(ds.get("http_status", 200))
    ds_lat = float(ds.get("latency_ms", 16.0))

    if ds_status >= 500:
        lat = max(ds_lat + random.uniform(65.0, 175.0), random.uniform(900.0, 1720.0))
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=503,
            cpu_pct=random.uniform(54.0, 70.0),
            mem_pct=random.uniform(49.0, 58.0),
            downstream_service="db-proxy",
            message=(
                f"Stock reservation failed: db-proxy returned {ds_status} "
                f"(cache_bypass={str(req.cache_bypass).lower()})"
            ),
        )
        return {"http_status": 503, "latency_ms": lat, "span_id": span_id}

    extra_lat = random.uniform(500.0, 980.0) if (state.fault == "latency_injection" and _should_trigger_intensity()) else 0.0
    lat = ds_lat + random.uniform(6.0, 15.0) + extra_lat
    await emit_log(
        level="WARN" if extra_lat > 0 else "INFO",
        trace_id=req.trace_id,
        span_id=span_id,
        parent_span_id=req.parent_span_id,
        operation=op,
        latency_ms=lat,
        http_status=200,
        cpu_pct=random.uniform(19.0, 32.0),
        mem_pct=random.uniform(41.0, 49.0),
        downstream_service="db-proxy",
        message=f"Reserved SKU stock in {lat:.1f}ms (db-proxy=200)",
    )
    return {"http_status": 200, "latency_ms": lat, "span_id": span_id}


async def handle_checkout(req: WorkRequest) -> dict[str, Any]:
    span_id = new_span_id()
    op = "POST /v1/checkout/submit"

    # Step 1: Check redis-cache for cart/pricing
    rds = await _call_peer(
        REDIS_CACHE_URL,
        trace_id=req.trace_id,
        parent_span_id=span_id,
    )
    cache_hit = bool(rds.get("cache_hit", True))
    cache_bypass = not cache_hit

    # Step 2: Fan-out to payments-svc & inventory-svc
    if state.fault == "retry_storm_cascade" and not state.circuit_breaker_open:
        # Aggressive unthrottled retry loop melts down inventory-svc & db-proxy!
        retries_done = state.max_retries
        inv = await _call_peer(
            INVENTORY_SVC_URL,
            trace_id=req.trace_id,
            parent_span_id=span_id,
            cache_bypass=cache_bypass,
            load_multiplier=max(4, state.max_retries),
            attempt=retries_done,
        )
        pay = await _call_peer(
            PAYMENTS_SVC_URL,
            trace_id=req.trace_id,
            parent_span_id=span_id,
            cache_bypass=cache_bypass,
            load_multiplier=1,
        )
        lat = float(inv.get("latency_ms", 1100.0)) + random.uniform(160.0, 340.0)
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=503,
            cpu_pct=random.uniform(78.0, 93.0),
            mem_pct=random.uniform(58.0, 68.0),
            downstream_service="inventory-svc",
            retries=retries_done,
            message=(
                f"Inventory reservation exhausted {retries_done}/{state.max_retries} immediate retries "
                f"(backoff={state.backoff_ms}ms, circuit_breaker=disabled) — downstream=503"
            ),
        )
        return {"http_status": 503, "latency_ms": lat, "span_id": span_id}

    pay_task = _call_peer(
        PAYMENTS_SVC_URL,
        trace_id=req.trace_id,
        parent_span_id=span_id,
        cache_bypass=cache_bypass,
        load_multiplier=5 if cache_bypass else 1,
    )
    inv_task = _call_peer(
        INVENTORY_SVC_URL,
        trace_id=req.trace_id,
        parent_span_id=span_id,
        cache_bypass=cache_bypass,
        load_multiplier=5 if cache_bypass else 1,
    )
    pay, inv = await asyncio.gather(pay_task, inv_task)

    pay_st = int(pay.get("http_status", 200))
    inv_st = int(inv.get("http_status", 200))
    max_ds_lat = max(float(pay.get("latency_ms", 20.0)), float(inv.get("latency_ms", 20.0)))

    if pay_st >= 500 or inv_st >= 500:
        failed_peer = "payments-svc" if pay_st >= 500 else "inventory-svc"
        code = 502 if pay_st == 500 else 503
        lat = max_ds_lat + random.uniform(18.0, 55.0)
        extra_note = " after redis-cache MISS fallback" if cache_bypass else ""
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=code,
            cpu_pct=random.uniform(44.0, 62.0),
            mem_pct=random.uniform(48.0, 57.0),
            downstream_service=failed_peer,
            message=(
                f"Checkout failed: {failed_peer} returned {pay_st if failed_peer == 'payments-svc' else inv_st}"
                f"{extra_note} (payments={pay_st}, inventory={inv_st})"
            ),
        )
        return {"http_status": code, "latency_ms": lat, "span_id": span_id}

    extra_lat = random.uniform(480.0, 920.0) if (state.fault == "latency_injection" and _should_trigger_intensity()) else 0.0
    lat = max_ds_lat + random.uniform(8.0, 18.0) + extra_lat
    await emit_log(
        level="WARN" if extra_lat > 0 else "INFO",
        trace_id=req.trace_id,
        span_id=span_id,
        parent_span_id=req.parent_span_id,
        operation=op,
        latency_ms=lat,
        http_status=200,
        cpu_pct=random.uniform(24.0, 38.0),
        mem_pct=random.uniform(45.0, 53.0),
        downstream_service="payments-svc",
        message=(
            f"Checkout order completed in {lat:.1f}ms "
            f"(cache={'HIT' if cache_hit else 'MISS'}, payments=200, inventory=200)"
        ),
    )
    return {"http_status": 200, "latency_ms": lat, "span_id": span_id}


async def handle_auth(req: WorkRequest) -> dict[str, Any]:
    span_id = new_span_id()
    op = "POST /v1/token/verify"

    if state.fault == "noisy_warn_decoy":
        lat = random.uniform(13.0, 29.0)
        await emit_log(
            level="WARN",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=200,
            cpu_pct=random.uniform(20.0, 30.0),
            mem_pct=random.uniform(37.0, 44.0),
            message="Deprecated JWT claim 'legacy_scope' detected on /v1/token/verify — removal scheduled in v4.2",
        )
        return {"http_status": 200, "latency_ms": lat, "span_id": span_id}

    if state.fault == "upstream_502_cascade":
        await asyncio.sleep(0.14)
        lat = random.uniform(840.0, 1540.0)
        code = random.choice([500, 502])
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=code,
            cpu_pct=random.uniform(86.0, 96.0),
            mem_pct=random.uniform(54.0, 63.0),
            message=(
                "RS256 token verification stalled >800ms — worker blocked acquiring "
                "JWKS signing lock (waiting_threads=64)"
            ),
        )
        return {"http_status": code, "latency_ms": lat, "span_id": span_id}

    if state.fault == "error_injection" and _should_trigger_intensity():
        lat = random.uniform(320.0, 740.0)
        await emit_log(
            level="ERROR",
            trace_id=req.trace_id,
            span_id=span_id,
            parent_span_id=req.parent_span_id,
            operation=op,
            latency_ms=lat,
            http_status=500,
            cpu_pct=random.uniform(62.0, 80.0),
            mem_pct=random.uniform(48.0, 58.0),
            message="Token verifier internal failure: HSM signature timeout",
        )
        return {"http_status": 500, "latency_ms": lat, "span_id": span_id}

    extra_lat = random.uniform(450.0, 880.0) if (state.fault == "latency_injection" and _should_trigger_intensity()) else 0.0
    lat = random.uniform(11.0, 25.0) + extra_lat
    await emit_log(
        level="WARN" if extra_lat > 0 else "INFO",
        trace_id=req.trace_id,
        span_id=span_id,
        parent_span_id=req.parent_span_id,
        operation=op,
        latency_ms=lat,
        http_status=200,
        cpu_pct=random.uniform(18.0, 29.0),
        mem_pct=random.uniform(36.0, 43.0),
        message=f"JWT RS256 session verified in {lat:.1f}ms",
    )
    return {"http_status": 200, "latency_ms": lat, "span_id": span_id}


async def run_gateway_cycle() -> None:
    trace_id = new_trace_id()
    span_id = new_span_id()
    op = "POST /api/v2/orders"

    if state.fault == "noisy_warn_decoy":
        # Benign WARN burst at healthy latency & 200 OK
        for idx in range(2):
            warn_lat = random.uniform(16.0, 32.0)
            await emit_log(
                level="WARN",
                trace_id=trace_id if idx == 0 else new_trace_id(),
                span_id=new_span_id(),
                parent_span_id="",
                operation=op,
                latency_ms=warn_lat,
                http_status=200,
                cpu_pct=random.uniform(18.0, 28.0),
                mem_pct=random.uniform(34.0, 41.0),
                downstream_service="auth-svc",
                message="Deprecated client header X-Legacy-SDK-Version=1.4 — scheduled for sunset",
            )

    # Step 1: Verify session via auth-svc
    auth_res = await _call_peer(
        AUTH_SVC_URL,
        trace_id=trace_id,
        parent_span_id=span_id,
    )
    auth_st = int(auth_res.get("http_status", 200))
    auth_lat = float(auth_res.get("latency_ms", 16.0))

    if auth_st >= 500:
        total_lat = auth_lat + random.uniform(14.0, 45.0)
        await emit_log(
            level="ERROR",
            trace_id=trace_id,
            span_id=span_id,
            parent_span_id="",
            operation=op,
            latency_ms=total_lat,
            http_status=502,
            cpu_pct=random.uniform(38.0, 54.0),
            mem_pct=random.uniform(39.0, 47.0),
            downstream_service="auth-svc",
            message=f"502 Bad Gateway from auth-svc /v1/token/verify — rejecting order request ({total_lat:.0f}ms)",
        )
        return

    # Step 2: Forward authenticated order to checkout-svc
    chk_res = await _call_peer(
        CHECKOUT_SVC_URL,
        trace_id=trace_id,
        parent_span_id=span_id,
    )
    chk_st = int(chk_res.get("http_status", 200))
    chk_lat = float(chk_res.get("latency_ms", 28.0))
    total_lat = auth_lat + chk_lat + random.uniform(5.0, 14.0)

    if chk_st >= 500:
        await emit_log(
            level="ERROR",
            trace_id=trace_id,
            span_id=span_id,
            parent_span_id="",
            operation=op,
            latency_ms=total_lat,
            http_status=chk_st,
            cpu_pct=random.uniform(42.0, 58.0),
            mem_pct=random.uniform(40.0, 48.0),
            downstream_service="checkout-svc",
            message=f"Ingress order failed with HTTP {chk_st} from checkout-svc (total={total_lat:.0f}ms)",
        )
        return

    await emit_log(
        level="INFO",
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id="",
        operation=op,
        latency_ms=total_lat,
        http_status=200,
        cpu_pct=random.uniform(19.0, 31.0),
        mem_pct=random.uniform(34.0, 42.0),
        downstream_service="checkout-svc",
        message=f"POST /api/v2/orders 200 OK in {total_lat:.1f}ms (auth=200, checkout=200)",
    )


async def background_emitter() -> None:
    await asyncio.sleep(1.0)
    while True:
        try:
            if SERVICE_NAME == "api-gateway":
                await run_gateway_cycle()
            else:
                # If gateway short-circuited (e.g., auth failure), emit occasional heartbeat so metrics stay fresh
                now = time.monotonic()
                if now - state.last_work_ts >= max(EMIT_INTERVAL_SEC * 2.4, 2.8):
                    req = WorkRequest(trace_id=new_trace_id(), parent_span_id="")
                    if SERVICE_NAME == "db-proxy":
                        await handle_db_proxy(req)
                    elif SERVICE_NAME == "redis-cache":
                        await handle_redis_cache(req)
                    elif SERVICE_NAME == "payments-svc":
                        await handle_payments(req)
                    elif SERVICE_NAME == "inventory-svc":
                        await handle_inventory(req)
                    elif SERVICE_NAME == "auth-svc":
                        await handle_auth(req)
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


app = FastAPI(title=f"Sentinel Sim Service ({SERVICE_NAME})", lifespan=lifespan)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": SERVICE_NAME,
        "deploy_sha": state.deploy_sha,
        "canary_sha": state.canary_sha,
        "canary_pct": state.canary_pct,
        "replicas": state.replicas,
    }


@app.get("/diagnostics")
async def diagnostics():
    """Live runtime telemetry inspected by the Agentic RCA tools (never leaks chaos scenario names!)."""
    info: dict[str, Any] = {
        "service": SERVICE_NAME,
        "deploy_sha": state.deploy_sha,
        "previous_sha": state.previous_sha,
        "canary_sha": state.canary_sha or "none",
        "canary_pct": state.canary_pct,
        "replicas": state.replicas,
        "circuit_breaker_open": state.circuit_breaker_open,
        "cpu_pct": state.last_cpu_pct,
        "rss_mib": state.last_rss_mib,
        "rss_limit_mib": 2048,
        "last_deploy_at": state.last_deploy_at,
        "recent_deploy_diff": state.last_deploy_diff,
    }
    if SERVICE_NAME == "db-proxy":
        info["pgbouncer"] = {
            "pool_active": state.pool_active,
            "pool_max": state.pool_max,
            "pool_queued": state.pool_queued,
            "idle_transaction_timeout_sec": 0 if state.fault == "db_pool_exhaustion" else 15,
        }
    elif SERVICE_NAME == "redis-cache":
        info["redis"] = {
            "hit_rate_pct": state.cache_hit_rate_pct,
            "evictions_per_sec": state.cache_evictions_per_sec,
            "pricing_key_ttl_sec": state.cache_ttl_sec,
            "eviction_policy": state.cache_eviction_policy,
            "singleflight_coalesce": state.singleflight_coalesce,
        }
    elif SERVICE_NAME == "checkout-svc":
        info["retry_policy"] = {
            "inventory_max_retries": state.max_retries,
            "backoff_ms": state.backoff_ms,
            "circuit_breaker_enabled": state.circuit_breaker_open or state.fault != "retry_storm_cascade",
        }
    elif SERVICE_NAME == "auth-svc":
        info["jwks_signer"] = {
            "waiting_threads": 64 if state.fault == "upstream_502_cascade" else 0,
            "lock_mode": "global_mutex_reentrant_risk" if state.fault == "upstream_502_cascade" else "rwlock",
        }
    return info


@app.post("/chaos")
async def chaos(cmd: ChaosCommand):
    if cmd.action == "recover" or not cmd.scenario:
        state.reset_healthy()
        return {
            "service": SERVICE_NAME,
            "deploy_sha": state.deploy_sha,
            "canary_pct": state.canary_pct,
            "status": "recovered",
        }

    state.reset_healthy()
    state.fault = cmd.scenario
    state.intensity_pct = cmd.intensity_pct
    state.last_deploy_at = utc_now_iso()

    diff = DEPLOY_DIFFS.get(cmd.scenario)
    if diff:
        state.last_deploy_diff = diff
        if cmd.scenario == "canary_bad_deploy":
            state.canary_sha = diff["sha"]
            state.canary_pct = cmd.canary_pct
        else:
            state.previous_sha = diff["previous_sha"]
            state.deploy_sha = cmd.deploy_sha or diff["sha"]

    if cmd.scenario == "db_pool_exhaustion":
        state.pool_max = 24
        state.pool_active = 24
    elif cmd.scenario == "cache_stampede":
        state.cache_ttl_sec = 2
        state.cache_eviction_policy = "allkeys-random"
        state.singleflight_coalesce = False
        state.cache_hit_rate_pct = 5.4
    elif cmd.scenario == "retry_storm_cascade":
        state.max_retries = 6
        state.backoff_ms = 0
        state.circuit_breaker_open = False

    return {
        "service": SERVICE_NAME,
        "deploy_sha": state.deploy_sha,
        "canary_sha": state.canary_sha,
        "canary_pct": state.canary_pct,
        "status": "injected",
    }


@app.post("/remediate")
async def remediate(cmd: RemediateCommand):
    """Execute a real operational remediation action against this service container."""
    action = cmd.action_type

    if action == "rollback_deploy":
        old_sha = state.deploy_sha
        target_sha = state.previous_sha or DEFAULT_DEPLOY_SHA
        state.reset_healthy()
        state.deploy_sha = target_sha
        return {
            "ok": True,
            "service": SERVICE_NAME,
            "action_type": action,
            "output": (
                f"deployment.apps/{SERVICE_NAME} rolled back: #{old_sha} -> #{target_sha}; "
                "all pods Ready"
            ),
        }

    if action == "rollback_canary":
        old_canary = state.canary_sha or "none"
        old_pct = state.canary_pct
        state.canary_pct = 0
        state.canary_sha = ""
        if state.fault == "canary_bad_deploy":
            state.fault = None
            state.last_deploy_diff = None
        return {
            "ok": True,
            "service": SERVICE_NAME,
            "action_type": action,
            "output": (
                f"canary rollout aborted on {SERVICE_NAME} (#{old_canary}, {old_pct}% -> 0%); "
                f"100% traffic routed to stable #{state.deploy_sha}"
            ),
        }

    if action == "flush_and_restore_cache":
        state.cache_ttl_sec = 300
        state.cache_eviction_policy = "volatile-lru"
        state.singleflight_coalesce = True
        state.cache_hit_rate_pct = 94.8
        state.cache_evictions_per_sec = 1.0
        if state.fault == "cache_stampede":
            state.fault = None
            state.deploy_sha = state.previous_sha
            state.last_deploy_diff = None
        return {
            "ok": True,
            "service": SERVICE_NAME,
            "action_type": action,
            "output": (
                "redis-cache config restored (policy=volatile-lru, ttl=300s, singleflight=true) "
                "and pricing keyspace pre-warmed (hit_rate=94.8%)"
            ),
        }

    if action == "recycle_pool":
        state.pool_max = 100
        state.pool_active = 12
        state.pool_queued = 0
        if state.fault == "db_pool_exhaustion":
            state.fault = None
            state.deploy_sha = state.previous_sha
            state.last_deploy_diff = None
        return {
            "ok": True,
            "service": SERVICE_NAME,
            "action_type": action,
            "output": (
                f"PgBouncer RECONNECT completed on {SERVICE_NAME}: "
                "terminated idle-in-transaction sessions; pool_max=100, queued=0"
            ),
        }

    if action == "trip_circuit_breaker":
        state.circuit_breaker_open = True
        state.max_retries = 1
        state.backoff_ms = 250
        if state.fault == "retry_storm_cascade":
            state.fault = None
            state.deploy_sha = state.previous_sha
            state.last_deploy_diff = None
        return {
            "ok": True,
            "service": SERVICE_NAME,
            "action_type": action,
            "output": (
                f"Circuit breaker enabled on {SERVICE_NAME}; retry budget clamped "
                "(max_retries=1, backoff=250ms)"
            ),
        }

    if action == "restart_pod":
        state.oom_tick = 0
        state.last_rss_mib = 760
        if state.fault in ("oom_memory_leak", "upstream_502_cascade", "error_injection", "latency_injection"):
            state.fault = None
            state.deploy_sha = state.previous_sha
            state.last_deploy_diff = None
        return {
            "ok": True,
            "service": SERVICE_NAME,
            "action_type": action,
            "output": (
                f"Rolling restart completed for deployment/{SERVICE_NAME} "
                f"({state.replicas}/{state.replicas} pods healthy, RSS reset)"
            ),
        }

    if action == "scale_replicas":
        state.replicas = min(12, state.replicas + 2)
        if state.fault == "latency_injection":
            state.fault = None
        return {
            "ok": True,
            "service": SERVICE_NAME,
            "action_type": action,
            "output": f"Scaled deployment/{SERVICE_NAME} to {state.replicas} replicas (all Ready)",
        }

    return {"ok": False, "service": SERVICE_NAME, "action_type": action, "output": "Unknown action"}


@app.post("/work")
async def work(req: WorkRequest, response: Response):
    state.last_work_ts = time.monotonic()
    if SERVICE_NAME == "db-proxy":
        res = await handle_db_proxy(req)
    elif SERVICE_NAME == "redis-cache":
        res = await handle_redis_cache(req)
    elif SERVICE_NAME == "payments-svc":
        res = await handle_payments(req)
    elif SERVICE_NAME == "inventory-svc":
        res = await handle_inventory(req)
    elif SERVICE_NAME == "checkout-svc":
        res = await handle_checkout(req)
    elif SERVICE_NAME == "auth-svc":
        res = await handle_auth(req)
    else:
        res = {"http_status": 200, "latency_ms": 15.0, "span_id": new_span_id()}

    response.status_code = int(res.get("http_status", 200))
    return {
        "service": SERVICE_NAME,
        "trace_id": req.trace_id,
        **res,
    }
