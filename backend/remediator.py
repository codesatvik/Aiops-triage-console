"""Closed-loop remediation dry-run preview, execution, and post-action verification engine."""

from datetime import datetime, timezone
from typing import Any

import httpx

from backend.config import SERVICE_URLS
from backend.models import RemediationMetricsSnapshot, ServiceMetrics
from backend.topology import REMEDIATION_ACTION_CATALOG, TOPOLOGY_SPECS


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


async def fetch_service_diagnostics_async(
    client: httpx.AsyncClient, service: str
) -> dict[str, Any]:
    url = SERVICE_URLS.get(service)
    if not url:
        return {"service": service, "error": f"Unknown service '{service}'"}
    try:
        resp = await client.get(f"{url}/diagnostics", timeout=3.0)
        if resp.status_code == 200:
            return resp.json()
        return {"service": service, "error": f"HTTP {resp.status_code}"}
    except Exception as exc:
        return {"service": service, "error": str(exc)}


def build_dry_run_preview(
    *,
    target_service: str,
    action_type: str,
    live_diag: dict[str, Any],
) -> dict[str, Any]:
    meta = REMEDIATION_ACTION_CATALOG.get(
        action_type,
        {"label": action_type, "risk": "MEDIUM", "description": "Execute service remediation."},
    )
    spec = TOPOLOGY_SPECS.get(target_service)
    cur_sha = str(live_diag.get("deploy_sha") or (spec.default_sha if spec else "unknown"))
    prev_sha = str(live_diag.get("previous_sha") or (spec.previous_sha if spec else "unknown"))
    cur_canary = str(live_diag.get("canary_sha") or "none")
    cur_canary_pct = int(live_diag.get("canary_pct") or 0)
    cur_replicas = int(live_diag.get("replicas") or (spec.replicas if spec else 2))

    changes: list[dict[str, str]] = []
    if action_type == "rollback_deploy":
        changes.append({"field": "deploy_sha", "before": f"#{cur_sha}", "after": f"#{prev_sha}"})
        changes.append({"field": "config_state", "before": "active_release", "after": "last_known_good"})
    elif action_type == "rollback_canary":
        changes.append({"field": "canary_sha", "before": f"#{cur_canary}", "after": "none"})
        changes.append({"field": "canary_traffic_pct", "before": f"{cur_canary_pct}%", "after": "0%"})
        changes.append({"field": "stable_traffic_pct", "before": f"{100 - cur_canary_pct}%", "after": "100%"})
    elif action_type == "flush_and_restore_cache":
        rd = live_diag.get("redis") or {}
        changes.append({"field": "eviction_policy", "before": str(rd.get("eviction_policy", "allkeys-random")), "after": "volatile-lru"})
        changes.append({"field": "pricing_key_ttl_sec", "before": f"{rd.get('pricing_key_ttl_sec', 2)}s", "after": "300s"})
        changes.append({"field": "singleflight_coalesce", "before": str(rd.get("singleflight_coalesce", False)), "after": "True"})
    elif action_type == "recycle_pool":
        pg = live_diag.get("pgbouncer") or {}
        changes.append({"field": "pool_max", "before": str(pg.get("pool_max", 24)), "after": "100"})
        changes.append({"field": "pool_queued", "before": str(pg.get("pool_queued", 40)), "after": "0"})
        changes.append({"field": "idle_transaction_timeout", "before": f"{pg.get('idle_transaction_timeout_sec', 0)}s", "after": "15s"})
    elif action_type == "trip_circuit_breaker":
        rp = live_diag.get("retry_policy") or {}
        changes.append({"field": "inventory_max_retries", "before": str(rp.get("inventory_max_retries", 6)), "after": "1"})
        changes.append({"field": "backoff_ms", "before": f"{rp.get('backoff_ms', 0)}ms", "after": "250ms"})
        changes.append({"field": "circuit_breaker", "before": "disabled", "after": "OPEN (protected)"})
    elif action_type == "restart_pod":
        changes.append({"field": "pod_state", "before": f"rss={live_diag.get('rss_mib', '?')}MiB", "after": "clean rolling restart"})
        changes.append({"field": "deploy_sha", "before": f"#{cur_sha}", "after": f"#{prev_sha}"})
    elif action_type == "scale_replicas":
        changes.append({"field": "replicas", "before": str(cur_replicas), "after": str(min(12, cur_replicas + 2))})

    return {
        "target_service": target_service,
        "action_type": action_type,
        "label": meta["label"],
        "risk_level": meta["risk"],
        "description": meta["description"],
        "changes": changes,
        "guardrails": [
            "Scoped strictly to single microservice deployment target",
            "Automatic post-action SLO verification runs immediately after execution",
            "Audit event & before/after telemetry persisted to MongoDB Atlas",
        ],
    }


def snapshot_metrics_for_services(
    all_metrics: list[ServiceMetrics], target_services: list[str]
) -> list[RemediationMetricsSnapshot]:
    wanted = set(target_services)
    snaps: list[RemediationMetricsSnapshot] = []
    for m in all_metrics:
        if not wanted or m.service in wanted:
            snaps.append(
                RemediationMetricsSnapshot(
                    service=m.service,
                    p95_ms=m.p95_ms,
                    error_rate_pct=m.error_rate_pct,
                    mem_pct=m.mem_pct,
                    status=m.status,
                )
            )
    return snaps


def evaluate_recovery_verified(
    after_metrics: list[RemediationMetricsSnapshot],
) -> tuple[bool, str]:
    if not after_metrics:
        return False, "No post-remediation telemetry received yet."
    unhealthy = [
        m for m in after_metrics if m.status == "CRITICAL" or m.error_rate_pct >= 10.0
    ]
    if not unhealthy:
        avg_err = round(sum(m.error_rate_pct for m in after_metrics) / len(after_metrics), 1)
        max_p95 = round(max(m.p95_ms for m in after_metrics), 1)
        return (
            True,
            f"SLO recovery verified across {len(after_metrics)} services (avg_err={avg_err}%, max_p95={max_p95}ms).",
        )
    bad_summary = ", ".join(
        f"{m.service}(err={m.error_rate_pct}%, p95={m.p95_ms}ms)" for m in unhealthy
    )
    return False, f"Residual degradation detected after action: {bad_summary}"
