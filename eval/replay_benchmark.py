"""V2 Adversarial Replay Benchmark for Sentinel AIOps Anomaly Gate & Multi-Step Agentic RCA.

Replays 7 fixed timestamped multi-service fixtures (6 outages including deceptive cache stampede,
canary-only regression, and retry storm amplification + 1 noisy WARN decoy) through AnomalyDetector
and invokes the live multi-step tool-calling Gemini Interactions API RCA engine ONLY when the gate opens.

Usage:
    python eval/replay_benchmark.py
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.detector import AnomalyDetector, parse_timestamp_sec
from backend.models import LogEntry
from backend.rca_agent import analyze_incident
from backend.topology import FAULT_DEPLOY_DIFFS, TOPOLOGY_SPECS

BASE_EPOCH = datetime(2027, 1, 2, 10, 0, 0, tzinfo=timezone.utc)


def _iso(offset_sec: float) -> str:
    dt = BASE_EPOCH + timedelta(seconds=offset_sec)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _base_diagnostics() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name, spec in TOPOLOGY_SPECS.items():
        d: dict[str, Any] = {
            "service": name,
            "deploy_sha": spec.default_sha,
            "previous_sha": spec.previous_sha,
            "canary_sha": "none",
            "canary_pct": 0,
            "replicas": spec.replicas,
            "circuit_breaker_open": False,
            "cpu_pct": 22.0,
            "rss_mib": 840,
            "rss_limit_mib": 2048,
            "recent_deploy_diff": None,
        }
        if name == "db-proxy":
            d["pgbouncer"] = {"pool_active": 14, "pool_max": 100, "pool_queued": 0, "idle_transaction_timeout_sec": 15}
        elif name == "redis-cache":
            d["redis"] = {"hit_rate_pct": 94.8, "evictions_per_sec": 1.1, "pricing_key_ttl_sec": 300, "eviction_policy": "volatile-lru", "singleflight_coalesce": True}
        elif name == "checkout-svc":
            d["retry_policy"] = {"inventory_max_retries": 1, "backoff_ms": 250, "circuit_breaker_enabled": True}
        elif name == "auth-svc":
            d["jwks_signer"] = {"waiting_threads": 0, "lock_mode": "rwlock"}
        out[name] = d
    return out


def _baseline_logs(prefix: str) -> list[LogEntry]:
    logs: list[LogEntry] = []
    for c in range(4):
        t = c * 1.2
        tr = f"tr-{prefix}-ok-{c + 1:02d}"
        logs.extend([
            LogEntry(timestamp=_iso(t + 0.02), log_id=f"log-auth-{prefix}ok{c}", service="auth-svc", level="INFO", trace_id=tr, span_id=f"sp-auth-ok{c}", parent_span_id=f"sp-gw-ok{c}", operation="POST /v1/token/verify", pod_name="auth-svc-prod-01", latency_ms=14.0 + c, http_status=200, deploy_sha="9b2d31f", cpu_pct=20.0, mem_pct=38.0, message="JWT RS256 session verified in 14.5ms"),
            LogEntry(timestamp=_iso(t + 0.04), log_id=f"log-rds-{prefix}ok{c}", service="redis-cache", level="INFO", trace_id=tr, span_id=f"sp-rds-ok{c}", parent_span_id=f"sp-chk-ok{c}", operation="REDIS GET cart:pricing", pod_name="redis-cache-prod-01", latency_ms=3.1, http_status=200, deploy_sha="3d7e504", cpu_pct=14.0, mem_pct=36.0, message="GET pricing:sku_bundle HIT in 3.1ms (hit_rate=94.8%)"),
            LogEntry(timestamp=_iso(t + 0.06), log_id=f"log-dbp-{prefix}ok{c}", service="db-proxy", level="INFO", trace_id=tr, span_id=f"sp-dbp-ok{c}", parent_span_id=f"sp-pay-ok{c}", operation="SQL SELECT/UPDATE ledger", pod_name="db-proxy-prod-01", latency_ms=15.0 + c, http_status=200, deploy_sha="c8f1a92", cpu_pct=21.0, mem_pct=41.0, message="SELECT ledger_balances ok in 15.0ms (pool=14/100)"),
            LogEntry(timestamp=_iso(t + 0.08), log_id=f"log-pay-{prefix}ok{c}", service="payments-svc", level="INFO", trace_id=tr, span_id=f"sp-pay-ok{c}", parent_span_id=f"sp-chk-ok{c}", operation="POST /v1/charges", pod_name="payments-svc-prod-01", latency_ms=25.0 + c, http_status=200, deploy_sha="a41e70d", cpu_pct=24.0, mem_pct=46.0, message="POST /v1/charges settled in 25.0ms (db-proxy=200)"),
            LogEntry(timestamp=_iso(t + 0.09), log_id=f"log-inv-{prefix}ok{c}", service="inventory-svc", level="INFO", trace_id=tr, span_id=f"sp-inv-ok{c}", parent_span_id=f"sp-chk-ok{c}", operation="POST /v1/stock/reserve", pod_name="inventory-svc-prod-01", latency_ms=22.0 + c, http_status=200, deploy_sha="6c19b44", cpu_pct=22.0, mem_pct=43.0, message="Reserved SKU stock in 22.0ms (db-proxy=200)"),
            LogEntry(timestamp=_iso(t + 0.11), log_id=f"log-chk-{prefix}ok{c}", service="checkout-svc", level="INFO", trace_id=tr, span_id=f"sp-chk-ok{c}", parent_span_id=f"sp-gw-ok{c}", operation="POST /v1/checkout/submit", pod_name="checkout-svc-prod-01", latency_ms=34.0 + c, http_status=200, deploy_sha="7f3a201", cpu_pct=26.0, mem_pct=47.0, message="Checkout order completed in 34.0ms (cache=HIT, payments=200, inventory=200)"),
            LogEntry(timestamp=_iso(t + 0.14), log_id=f"log-gw-{prefix}ok{c}", service="api-gateway", level="INFO", trace_id=tr, span_id=f"sp-gw-ok{c}", parent_span_id="", operation="POST /api/v2/orders", pod_name="api-gateway-prod-01", latency_ms=52.0 + c, http_status=200, deploy_sha="4e8c12a", cpu_pct=21.0, mem_pct=36.0, message="POST /api/v2/orders 200 OK in 52.0ms (auth=200, checkout=200)"),
        ])
    return logs


def build_cache_stampede_fixture() -> tuple[list[LogEntry], dict[str, dict[str, Any]]]:
    """Deceptive: db-proxy throws 503s, but redis-cache bad TTL/eviction deploy is the true origin."""
    logs = _baseline_logs("cs")
    diag = _base_diagnostics()
    diag["redis-cache"]["deploy_sha"] = "3d7e9c1"
    diag["redis-cache"]["previous_sha"] = "3d7e504"
    diag["redis-cache"]["recent_deploy_diff"] = FAULT_DEPLOY_DIFFS["cache_stampede"]
    diag["redis-cache"]["redis"] = {"hit_rate_pct": 5.1, "evictions_per_sec": 2480.0, "pricing_key_ttl_sec": 2, "eviction_policy": "allkeys-random", "singleflight_coalesce": False}
    diag["db-proxy"]["pgbouncer"] = {"pool_active": 100, "pool_max": 100, "pool_queued": 46, "idle_transaction_timeout_sec": 15}

    for c in range(6):
        t = 6.0 + c * 1.1
        tr = f"tr-bench-cs-{c + 1:02d}"
        logs.extend([
            LogEntry(timestamp=_iso(t + 0.03), log_id=f"log-rds-cs{c}", service="redis-cache", level="WARN", trace_id=tr, span_id=f"sp-rds-cs{c}", parent_span_id=f"sp-chk-cs{c}", operation="REDIS GET cart:pricing", pod_name="redis-cache-prod-01", latency_ms=4.5, http_status=200, deploy_sha="3d7e9c1", cpu_pct=52.0, mem_pct=66.0, message="key MISS pricing:sku_bundle (hit_rate=5.1%, evictions=2480/s, ttl=2s, policy=allkeys-random)"),
            LogEntry(timestamp=_iso(t + 0.14), log_id=f"log-dbp-cs{c}", service="db-proxy", level="ERROR", trace_id=tr, span_id=f"sp-dbp-cs{c}", parent_span_id=f"sp-pay-cs{c}", operation="SQL SELECT/UPDATE ledger", pod_name="db-proxy-prod-01", latency_ms=1120.0 + c * 60, http_status=503, deploy_sha="c8f1a92", cpu_pct=92.0, mem_pct=74.0, message="PgBouncer saturation under sudden QPS surge from payments-svc (active=100/100, queued=46, qps_mult=5x) [sqlstate=53300]"),
            LogEntry(timestamp=_iso(t + 0.22), log_id=f"log-pay-cs{c}", service="payments-svc", level="ERROR", trace_id=tr, span_id=f"sp-pay-cs{c}", parent_span_id=f"sp-chk-cs{c}", operation="POST /v1/charges", pod_name="payments-svc-prod-01", latency_ms=1280.0 + c * 60, http_status=503, deploy_sha="a41e70d", cpu_pct=60.0, mem_pct=55.0, message="Downstream db-proxy returned 503 on POST /v1/charges (acquire_wait=1280ms)"),
            LogEntry(timestamp=_iso(t + 0.25), log_id=f"log-inv-cs{c}", service="inventory-svc", level="ERROR", trace_id=tr, span_id=f"sp-inv-cs{c}", parent_span_id=f"sp-chk-cs{c}", operation="POST /v1/stock/reserve", pod_name="inventory-svc-prod-01", latency_ms=1190.0 + c * 50, http_status=503, deploy_sha="6c19b44", cpu_pct=61.0, mem_pct=53.0, message="Stock reservation failed: db-proxy returned 503 (cache_bypass=true)"),
            LogEntry(timestamp=_iso(t + 0.30), log_id=f"log-chk-cs{c}", service="checkout-svc", level="ERROR", trace_id=tr, span_id=f"sp-chk-cs{c}", parent_span_id=f"sp-gw-cs{c}", operation="POST /v1/checkout/submit", pod_name="checkout-svc-prod-01", latency_ms=1320.0 + c * 60, http_status=503, deploy_sha="7f3a201", cpu_pct=56.0, mem_pct=54.0, message="Checkout failed: payments-svc returned 503 after redis-cache MISS fallback (payments=503, inventory=503)"),
            LogEntry(timestamp=_iso(t + 0.35), log_id=f"log-gw-cs{c}", service="api-gateway", level="ERROR", trace_id=tr, span_id=f"sp-gw-cs{c}", parent_span_id="", operation="POST /api/v2/orders", pod_name="api-gateway-prod-01", latency_ms=1350.0 + c * 60, http_status=503, deploy_sha="4e8c12a", cpu_pct=48.0, mem_pct=44.0, message="Ingress order failed with HTTP 503 from checkout-svc"),
        ])
    return logs, diag


def build_canary_fixture() -> tuple[list[LogEntry], dict[str, dict[str, Any]]]:
    logs = _baseline_logs("cny")
    diag = _base_diagnostics()
    diag["payments-svc"]["canary_sha"] = "e91b4c0"
    diag["payments-svc"]["canary_pct"] = 35
    diag["payments-svc"]["recent_deploy_diff"] = FAULT_DEPLOY_DIFFS["canary_bad_deploy"]

    for c in range(8):
        t = 6.0 + c * 1.0
        tr = f"tr-bench-cny-{c + 1:02d}"
        is_cny = c % 2 == 0
        if is_cny:
            logs.extend([
                LogEntry(timestamp=_iso(t + 0.08), log_id=f"log-pay-cny{c}", service="payments-svc", level="ERROR", trace_id=tr, span_id=f"sp-pay-cny{c}", parent_span_id=f"sp-chk-cny{c}", operation="POST /v1/charges", pod_name="payments-svc-canary-7f9a", is_canary=True, latency_ms=210.0, http_status=500, deploy_sha="e91b4c0", cpu_pct=54.0, mem_pct=52.0, message="Unhandled DecimalInvalidOperation in settlement/decimal_codec.py:90 — ROUND_EXACT rejected fractional fee 14.235 (HTTP 500)"),
                LogEntry(timestamp=_iso(t + 0.14), log_id=f"log-chk-cny{c}", service="checkout-svc", level="ERROR", trace_id=tr, span_id=f"sp-chk-cny{c}", parent_span_id=f"sp-gw-cny{c}", operation="POST /v1/checkout/submit", pod_name="checkout-svc-prod-01", latency_ms=245.0, http_status=502, deploy_sha="7f3a201", cpu_pct=46.0, mem_pct=50.0, message="Checkout failed: payments-svc returned 500 (payments=500, inventory=200)"),
                LogEntry(timestamp=_iso(t + 0.19), log_id=f"log-gw-cny{c}", service="api-gateway", level="ERROR", trace_id=tr, span_id=f"sp-gw-cny{c}", parent_span_id="", operation="POST /api/v2/orders", pod_name="api-gateway-prod-01", latency_ms=270.0, http_status=502, deploy_sha="4e8c12a", cpu_pct=40.0, mem_pct=42.0, message="Ingress order failed with HTTP 502 from checkout-svc"),
            ])
        else:
            logs.extend([
                LogEntry(timestamp=_iso(t + 0.06), log_id=f"log-dbp-cny{c}", service="db-proxy", level="INFO", trace_id=tr, span_id=f"sp-dbp-cny{c}", parent_span_id=f"sp-pay-cny{c}", operation="SQL SELECT/UPDATE ledger", pod_name="db-proxy-prod-01", latency_ms=16.0, http_status=200, deploy_sha="c8f1a92", cpu_pct=20.0, mem_pct=41.0, message="SELECT ledger_balances ok in 16.0ms (pool=14/100)"),
                LogEntry(timestamp=_iso(t + 0.09), log_id=f"log-pay-cny{c}", service="payments-svc", level="INFO", trace_id=tr, span_id=f"sp-pay-cny{c}", parent_span_id=f"sp-chk-cny{c}", operation="POST /v1/charges", pod_name="payments-svc-prod-01", is_canary=False, latency_ms=26.0, http_status=200, deploy_sha="a41e70d", cpu_pct=26.0, mem_pct=47.0, message="POST /v1/charges settled in 26.0ms (db-proxy=200)"),
            ])
    return logs, diag


def build_retry_storm_fixture() -> tuple[list[LogEntry], dict[str, dict[str, Any]]]:
    logs = _baseline_logs("rs")
    diag = _base_diagnostics()
    diag["checkout-svc"]["deploy_sha"] = "7f3a9d4"
    diag["checkout-svc"]["previous_sha"] = "7f3a201"
    diag["checkout-svc"]["recent_deploy_diff"] = FAULT_DEPLOY_DIFFS["retry_storm_cascade"]
    diag["checkout-svc"]["retry_policy"] = {"inventory_max_retries": 6, "backoff_ms": 0, "circuit_breaker_enabled": False}
    diag["db-proxy"]["pgbouncer"] = {"pool_active": 100, "pool_max": 100, "pool_queued": 34, "idle_transaction_timeout_sec": 15}

    for c in range(6):
        t = 6.0 + c * 1.1
        tr = f"tr-bench-rs-{c + 1:02d}"
        logs.extend([
            LogEntry(timestamp=_iso(t + 0.08), log_id=f"log-dbp-rs{c}", service="db-proxy", level="ERROR", trace_id=tr, span_id=f"sp-dbp-rs{c}", parent_span_id=f"sp-inv-rs{c}", operation="SQL SELECT/UPDATE ledger", pod_name="db-proxy-prod-01", latency_ms=940.0 + c * 40, http_status=503, deploy_sha="c8f1a92", cpu_pct=88.0, mem_pct=71.0, message="PgBouncer saturation under sudden QPS surge from inventory-svc (active=100/100, queued=34, qps_mult=6x) [sqlstate=53300]"),
            LogEntry(timestamp=_iso(t + 0.14), log_id=f"log-inv-rs{c}", service="inventory-svc", level="ERROR", trace_id=tr, span_id=f"sp-inv-rs{c}", parent_span_id=f"sp-chk-rs{c}", operation="POST /v1/stock/reserve", pod_name="inventory-svc-prod-01", retries=5, latency_ms=1090.0 + c * 45, http_status=503, deploy_sha="6c19b44", cpu_pct=93.0, mem_pct=72.0, message="Worker queue saturated (inbound_attempt=6, qps_amp=6x) — downstream db-proxy=503"),
            LogEntry(timestamp=_iso(t + 0.22), log_id=f"log-chk-rs{c}", service="checkout-svc", level="ERROR", trace_id=tr, span_id=f"sp-chk-rs{c}", parent_span_id=f"sp-gw-rs{c}", operation="POST /v1/checkout/submit", pod_name="checkout-svc-prod-01", retries=6, latency_ms=1320.0 + c * 50, http_status=503, deploy_sha="7f3a9d4", cpu_pct=86.0, mem_pct=64.0, message="Inventory reservation exhausted 6/6 immediate retries (backoff=0ms, circuit_breaker=disabled) — downstream=503"),
            LogEntry(timestamp=_iso(t + 0.28), log_id=f"log-gw-rs{c}", service="api-gateway", level="ERROR", trace_id=tr, span_id=f"sp-gw-rs{c}", parent_span_id="", operation="POST /api/v2/orders", pod_name="api-gateway-prod-01", latency_ms=1360.0 + c * 50, http_status=503, deploy_sha="4e8c12a", cpu_pct=46.0, mem_pct=44.0, message="Ingress order failed with HTTP 503 from checkout-svc"),
        ])
    return logs, diag


def build_db_pool_fixture() -> tuple[list[LogEntry], dict[str, dict[str, Any]]]:
    logs = _baseline_logs("db")
    diag = _base_diagnostics()
    diag["db-proxy"]["recent_deploy_diff"] = FAULT_DEPLOY_DIFFS["db_pool_exhaustion"]
    diag["db-proxy"]["pgbouncer"] = {"pool_active": 24, "pool_max": 24, "pool_queued": 52, "idle_transaction_timeout_sec": 0}

    for c in range(6):
        t = 6.0 + c * 1.1
        tr = f"tr-bench-db-{c + 1:02d}"
        logs.extend([
            LogEntry(timestamp=_iso(t + 0.08), log_id=f"log-dbp-db{c}", service="db-proxy", level="ERROR", trace_id=tr, span_id=f"sp-dbp-db{c}", parent_span_id=f"sp-pay-db{c}", operation="SQL SELECT/UPDATE ledger", pod_name="db-proxy-prod-01", latency_ms=1220.0 + c * 60, http_status=503, deploy_sha="c8f1a92", cpu_pct=85.0, mem_pct=71.0, message="PQconnectPoll timeout waiting for PgBouncer slot (active=24/24, queued=52, idle_in_tx=19) [sqlstate=53300]"),
            LogEntry(timestamp=_iso(t + 0.16), log_id=f"log-pay-db{c}", service="payments-svc", level="ERROR", trace_id=tr, span_id=f"sp-pay-db{c}", parent_span_id=f"sp-chk-db{c}", operation="POST /v1/charges", pod_name="payments-svc-prod-01", latency_ms=1380.0 + c * 60, http_status=503, deploy_sha="a41e70d", cpu_pct=58.0, mem_pct=54.0, message="Downstream db-proxy returned 503 on POST /v1/charges"),
            LogEntry(timestamp=_iso(t + 0.18), log_id=f"log-inv-db{c}", service="inventory-svc", level="ERROR", trace_id=tr, span_id=f"sp-inv-db{c}", parent_span_id=f"sp-chk-db{c}", operation="POST /v1/stock/reserve", pod_name="inventory-svc-prod-01", latency_ms=1310.0 + c * 55, http_status=503, deploy_sha="6c19b44", cpu_pct=56.0, mem_pct=51.0, message="Stock reservation failed: db-proxy returned 503 (cache_bypass=false)"),
            LogEntry(timestamp=_iso(t + 0.24), log_id=f"log-chk-db{c}", service="checkout-svc", level="ERROR", trace_id=tr, span_id=f"sp-chk-db{c}", parent_span_id=f"sp-gw-db{c}", operation="POST /v1/checkout/submit", pod_name="checkout-svc-prod-01", latency_ms=1440.0 + c * 60, http_status=503, deploy_sha="7f3a201", cpu_pct=52.0, mem_pct=52.0, message="Checkout failed: payments-svc returned 503 (payments=503, inventory=503)"),
        ])
    return logs, diag


def build_oom_fixture() -> tuple[list[LogEntry], dict[str, dict[str, Any]]]:
    logs = _baseline_logs("oom")
    diag = _base_diagnostics()
    diag["payments-svc"]["deploy_sha"] = "a41e99f"
    diag["payments-svc"]["previous_sha"] = "a41e70d"
    diag["payments-svc"]["rss_mib"] = 2042
    diag["payments-svc"]["recent_deploy_diff"] = FAULT_DEPLOY_DIFFS["oom_memory_leak"]

    for c in range(6):
        t = 6.0 + c * 1.1
        tr = f"tr-bench-oom-{c + 1:02d}"
        logs.extend([
            LogEntry(timestamp=_iso(t + 0.08), log_id=f"log-pay-oom{c}", service="payments-svc", level="ERROR", trace_id=tr, span_id=f"sp-pay-oom{c}", parent_span_id=f"sp-chk-oom{c}", operation="POST /v1/charges", pod_name="payments-svc-prod-01", latency_ms=980.0 + c * 60, http_status=503, deploy_sha="a41e99f", cpu_pct=93.0, mem_pct=99.4, message=f"Container OOMKilled (Exit 137) — RSS 2046MiB/2048MiB cgroup limit exceeded; CrashLoopBackOff restart #{c + 1}"),
            LogEntry(timestamp=_iso(t + 0.16), log_id=f"log-chk-oom{c}", service="checkout-svc", level="ERROR", trace_id=tr, span_id=f"sp-chk-oom{c}", parent_span_id=f"sp-gw-oom{c}", operation="POST /v1/checkout/submit", pod_name="checkout-svc-prod-01", latency_ms=1050.0 + c * 60, http_status=503, deploy_sha="7f3a201", cpu_pct=48.0, mem_pct=50.0, message="Checkout failed: payments-svc returned 503 (payments=503, inventory=200)"),
        ])
    return logs, diag


def build_auth_lock_fixture() -> tuple[list[LogEntry], dict[str, dict[str, Any]]]:
    logs = _baseline_logs("auth")
    diag = _base_diagnostics()
    diag["auth-svc"]["deploy_sha"] = "9b2d88e"
    diag["auth-svc"]["previous_sha"] = "9b2d31f"
    diag["auth-svc"]["recent_deploy_diff"] = FAULT_DEPLOY_DIFFS["upstream_502_cascade"]
    diag["auth-svc"]["jwks_signer"] = {"waiting_threads": 64, "lock_mode": "global_mutex_reentrant_risk"}

    for c in range(6):
        t = 6.0 + c * 1.1
        tr = f"tr-bench-auth-{c + 1:02d}"
        logs.extend([
            LogEntry(timestamp=_iso(t + 0.08), log_id=f"log-auth-lk{c}", service="auth-svc", level="ERROR", trace_id=tr, span_id=f"sp-auth-lk{c}", parent_span_id=f"sp-gw-lk{c}", operation="POST /v1/token/verify", pod_name="auth-svc-prod-01", latency_ms=1180.0 + c * 50, http_status=502, deploy_sha="9b2d88e", cpu_pct=93.0, mem_pct=58.0, message="RS256 token verification stalled >800ms — worker blocked acquiring JWKS signing lock (waiting_threads=64)"),
            LogEntry(timestamp=_iso(t + 0.16), log_id=f"log-gw-lk{c}", service="api-gateway", level="ERROR", trace_id=tr, span_id=f"sp-gw-lk{c}", parent_span_id="", operation="POST /api/v2/orders", pod_name="api-gateway-prod-01", latency_ms=1220.0 + c * 50, http_status=502, deploy_sha="4e8c12a", cpu_pct=46.0, mem_pct=43.0, message="502 Bad Gateway from auth-svc /v1/token/verify — rejecting order request"),
        ])
    return logs, diag


def build_noisy_warn_fixture() -> tuple[list[LogEntry], dict[str, dict[str, Any]]]:
    logs = _baseline_logs("warn")
    for c in range(6):
        t = 6.0 + c * 1.1
        tr = f"tr-bench-warn-{c + 1:02d}"
        logs.extend([
            LogEntry(timestamp=_iso(t + 0.03), log_id=f"log-gw-w{c}a", service="api-gateway", level="WARN", trace_id=tr, span_id=f"sp-gw-w{c}a", parent_span_id="", operation="POST /api/v2/orders", pod_name="api-gateway-prod-01", latency_ms=22.0, http_status=200, deploy_sha="4e8c12a", cpu_pct=21.0, mem_pct=37.0, message="Deprecated client header X-Legacy-SDK-Version=1.4 — scheduled for sunset"),
            LogEntry(timestamp=_iso(t + 0.06), log_id=f"log-auth-w{c}b", service="auth-svc", level="WARN", trace_id=tr, span_id=f"sp-auth-w{c}b", parent_span_id=f"sp-gw-w{c}a", operation="POST /v1/token/verify", pod_name="auth-svc-prod-01", latency_ms=17.0, http_status=200, deploy_sha="9b2d31f", cpu_pct=22.0, mem_pct=39.0, message="Deprecated JWT claim 'legacy_scope' detected on /v1/token/verify — removal scheduled in v4.2"),
        ])
    return logs, _base_diagnostics()


def run_benchmark() -> dict[str, Any]:
    scenarios = [
        ("cache_stampede", True, "redis-cache", False, *build_cache_stampede_fixture()),
        ("canary_bad_deploy", True, "payments-svc", True, *build_canary_fixture()),
        ("retry_storm_cascade", True, "checkout-svc", False, *build_retry_storm_fixture()),
        ("db_pool_exhaustion", True, "db-proxy", False, *build_db_pool_fixture()),
        ("oom_memory_leak", True, "payments-svc", False, *build_oom_fixture()),
        ("upstream_502_cascade", True, "auth-svc", False, *build_auth_lock_fixture()),
        ("noisy_warn_decoy", False, "NONE", False, *build_noisy_warn_fixture()),
    ]

    rows: list[dict[str, Any]] = []
    mttds: list[int] = []
    rca_lats: list[float] = []
    root_ok = 0
    outage_total = 0
    decoy_ok = 0
    decoy_total = 0
    ev_grounded = 0
    ev_cited = 0
    total_tool_steps = 0

    for idx, (name, should_trigger, expected_root, expect_canary, logs, mock_diag) in enumerate(scenarios, start=1):
        det = AnomalyDetector()
        triggers = []
        for lg in logs:
            trig = det.ingest(lg, now_ts=parse_timestamp_sec(lg.timestamp))
            if trig is not None:
                triggers.append(trig)

        triggered = len(triggers) > 0
        if not should_trigger:
            decoy_total += 1
            if not triggered and det.gate_suppressed_count > 0:
                decoy_ok += 1
            rows.append({
                "scenario": name,
                "gate": "SUPPRESSED" if not triggered else f"FALSE_ALARM({len(triggers)})",
                "expected_root": "NONE",
                "predicted_root": "NONE" if not triggered else triggers[0].trigger_service,
                "root_match": not triggered,
                "canary_ok": True,
                "tool_steps": 0,
                "rca_latency_ms": None,
                "model": "none (0 tokens)",
                "evidence_grounded": "N/A",
            })
            continue

        outage_total += 1
        first_trig = triggers[0]
        mttds.append(first_trig.mttd_ms)
        valid_ids = {lg.log_id for lg in logs}

        rca, rca_status, model_used, lat_ms, steps, _diff = analyze_incident(
            incident_id=f"EVAL2-{1000 + idx}",
            trigger_service=first_trig.trigger_service,
            trigger_reason=first_trig.trigger_reason,
            deploy_shas=det.get_deploy_shas(),
            logs=logs[-40:],
            all_buffer_logs=logs,
            mock_diagnostics=mock_diag,
        )

        rca_lats.append(lat_ms)
        total_tool_steps += len(steps)
        match = rca.root_cause_service.strip() == expected_root
        canary_match = (bool(rca.is_canary_fault) == expect_canary) if expect_canary else True
        if match:
            root_ok += 1
        g = sum(1 for lid in rca.evidence_log_ids if lid in valid_ids)
        ev_grounded += g
        ev_cited += len(rca.evidence_log_ids)

        rows.append({
            "scenario": name,
            "gate": "OPENED(1)" if len(triggers) == 1 else f"DUP({len(triggers)})",
            "expected_root": expected_root,
            "predicted_root": rca.root_cause_service,
            "root_match": match,
            "canary_ok": canary_match,
            "tool_steps": len(steps),
            "rca_latency_ms": lat_ms,
            "rca_status": rca_status,
            "model": model_used,
            "blast_radius": rca.blast_radius,
            "evidence_grounded": f"{g}/{len(rca.evidence_log_ids)}",
        })

    summary = {
        "scenarios_tested": len(scenarios),
        "avg_mttd_ms": round(sum(mttds) / len(mttds), 1) if mttds else 0.0,
        "false_alarm_suppression_rate_pct": round(decoy_ok / decoy_total * 100.0, 1) if decoy_total else 100.0,
        "root_cause_service_accuracy_pct": round(root_ok / outage_total * 100.0, 1) if outage_total else 0.0,
        "avg_tool_steps_per_incident": round(total_tool_steps / outage_total, 1) if outage_total else 0.0,
        "avg_rca_latency_ms": round(sum(rca_lats) / len(rca_lats), 1) if rca_lats else 0.0,
        "evidence_grounding_pct": round(ev_grounded / ev_cited * 100.0, 1) if ev_cited else 0.0,
    }
    return {"scenarios": rows, "summary": summary}


if __name__ == "__main__":
    results = run_benchmark()
    print("\n=== Sentinel AIOps V2 Adversarial Multi-Step Replay Benchmark ===")
    for row in results["scenarios"]:
        print(
            f"{row['scenario']:<22} | {row['gate']:<11} | exp={row['expected_root']:<13} | "
            f"pred={row['predicted_root']:<13} | match={'PASS' if row['root_match'] else 'FAIL'} | "
            f"tools={row['tool_steps']} | model={row['model']}"
        )
    print("\nSummary:", json.dumps(results["summary"], indent=2))
    out_path = Path(__file__).resolve().parent / "benchmark_results.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
