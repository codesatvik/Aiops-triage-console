"""Read-only SRE diagnostic tool registry exposed to the Agentic Gemini RCA Engine."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import time
from typing import Any, Callable, Optional

import httpx

from backend.config import SERVICE_URLS
from backend.detector import parse_timestamp_sec
from backend.models import IncidentRecord, InvestigationStep, LogEntry, TraceDetail, TraceSpan
from backend.topology import TOPOLOGY_EDGES, TOPOLOGY_SPECS

# Gemini Interactions API tool declarations (strict JSON schema format)
AGENT_TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "query_logs",
        "description": (
            "Query structured logs from the live ring buffer. Use to inspect WARN/ERROR patterns, "
            "compare canary vs stable pods, or inspect a specific service like redis-cache, checkout-svc, or db-proxy."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "service": {
                    "type": "string",
                    "description": "Optional service name filter (e.g. 'redis-cache', 'payments-svc', 'db-proxy'). Omit for all services.",
                },
                "level": {
                    "type": "string",
                    "description": "Optional log level filter: INFO, WARN, or ERROR.",
                },
                "canary_only": {
                    "type": "boolean",
                    "description": "Set true to return only logs emitted by canary pods.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum log entries to return (1 to 25).",
                },
            },
            "required": [],
        },
    },
    {
        "type": "function",
        "name": "inspect_trace",
        "description": (
            "Reconstruct the full cross-service distributed trace span tree for a trace_id, showing "
            "parent->child spans, exact hop latencies, retries, canary flags, and where errors originated."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "trace_id": {
                    "type": "string",
                    "description": "Exact trace_id string from a log entry (e.g. 'tr-abc123...').",
                }
            },
            "required": ["trace_id"],
        },
    },
    {
        "type": "function",
        "name": "probe_service_runtime",
        "description": (
            "Probe live runtime diagnostics for a microservice: PgBouncer pool counters, Redis hit rate/evictions/TTL, "
            "checkout retry policy & circuit breaker, auth JWKS lock contention, RSS memory, canary traffic split, and replicas."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "service": {
                    "type": "string",
                    "description": "Exact microservice name to probe (api-gateway, auth-svc, checkout-svc, redis-cache, payments-svc, inventory-svc, or db-proxy).",
                }
            },
            "required": ["service"],
        },
    },
    {
        "type": "function",
        "name": "get_deploy_diff",
        "description": (
            "Retrieve the latest deployment SHA, previous SHA, canary rollout status, and git/config diff lines "
            "for a service to determine whether a recent release introduced the failure."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "service": {
                    "type": "string",
                    "description": "Exact microservice name to check recent deploy diffs for.",
                }
            },
            "required": ["service"],
        },
    },
    {
        "type": "function",
        "name": "search_incident_memory",
        "description": (
            "Search resolved past incidents in MongoDB Atlas runbook memory matching one or more affected services."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "services": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of affected microservice names.",
                }
            },
            "required": ["services"],
        },
    },
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def build_trace_detail(trace_id: str, logs: list[LogEntry]) -> Optional[TraceDetail]:
    """Reconstruct an ordered parent->child span waterfall for a given trace_id."""
    matching = [lg for lg in logs if lg.trace_id == trace_id]
    if not matching:
        return None

    # Sort chronologically by timestamp; break ties by topology depth (upstream first)
    tier_order = {
        "api-gateway": 0,
        "auth-svc": 1,
        "checkout-svc": 2,
        "redis-cache": 3,
        "payments-svc": 4,
        "inventory-svc": 5,
        "db-proxy": 6,
    }
    matching.sort(key=lambda lg: (tier_order.get(lg.service, 9), parse_timestamp_sec(lg.timestamp)))

    # Compute start offset relative to root span end/start timestamps
    # Note: child spans finish BEFORE their parent finishes, so parent start ~= parent_end - parent_dur
    end_times = [parse_timestamp_sec(lg.timestamp) * 1000.0 for lg in matching]
    start_times = [end_ts - lg.latency_ms for end_ts, lg in zip(end_times, matching)]
    trace_start_ms = min(start_times)
    trace_end_ms = max(end_times)
    total_dur = max(1.0, round(trace_end_ms - trace_start_ms, 1))

    spans: list[TraceSpan] = []
    for lg, st_ms in zip(matching, start_times):
        offset = max(0.0, round(st_ms - trace_start_ms, 1))
        spans.append(
            TraceSpan(
                span_id=lg.span_id or f"sp-{lg.log_id[-6:]}",
                parent_span_id=lg.parent_span_id,
                service=lg.service,
                operation=lg.operation or f"{lg.service} request",
                pod_name=lg.pod_name or f"{lg.service}-prod-01",
                deploy_sha=lg.deploy_sha,
                is_canary=lg.is_canary,
                start_offset_ms=offset,
                duration_ms=round(lg.latency_ms, 1),
                http_status=lg.http_status,
                level=lg.level,
                retries=lg.retries,
                log_id=lg.log_id,
                message=lg.message,
            )
        )

    # Ensure total duration covers every span bar cleanly
    max_bar_end = max((s.start_offset_ms + s.duration_ms for s in spans), default=total_dur)
    total_dur = max(total_dur, round(max_bar_end, 1))

    return TraceDetail(
        trace_id=trace_id,
        root_service=matching[0].service,
        started_at=matching[0].timestamp,
        total_duration_ms=total_dur,
        has_error=any(lg.level == "ERROR" or lg.http_status >= 500 for lg in matching),
        spans=spans,
        logs=matching,
    )


def _fetch_live_diagnostics(service: str) -> dict[str, Any]:
    url = SERVICE_URLS.get(service)
    if not url:
        return {"service": service, "error": f"Unknown service '{service}'"}
    try:
        with httpx.Client(timeout=2.5) as client:
            resp = client.get(f"{url}/diagnostics")
            if resp.status_code == 200:
                return resp.json()
            return {"service": service, "error": f"HTTP {resp.status_code} from /diagnostics"}
    except Exception as exc:
        return {"service": service, "error": f"Unreachable ({type(exc).__name__})"}


@dataclass
class DiagnosticToolContext:
    logs: list[LogEntry]
    similar_incidents: list[IncidentRecord] = field(default_factory=list)
    mock_diagnostics: Optional[dict[str, dict[str, Any]]] = None
    on_step: Optional[Callable[[InvestigationStep], None]] = None
    steps: list[InvestigationStep] = field(default_factory=list)
    observed_log_ids: set[str] = field(default_factory=set)
    observed_trace_ids: set[str] = field(default_factory=set)
    discovered_deploy_diffs: dict[str, dict[str, Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for lg in self.logs:
            self.observed_log_ids.add(lg.log_id)
            self.observed_trace_ids.add(lg.trace_id)

    def _get_diagnostics(self, service: str) -> dict[str, Any]:
        if self.mock_diagnostics is not None:
            if service in self.mock_diagnostics:
                return self.mock_diagnostics[service]
            spec = TOPOLOGY_SPECS.get(service)
            return {
                "service": service,
                "deploy_sha": spec.default_sha if spec else "unknown",
                "previous_sha": spec.previous_sha if spec else "unknown",
                "canary_sha": "none",
                "canary_pct": 0,
                "replicas": spec.replicas if spec else 2,
                "recent_deploy_diff": None,
            }
        return _fetch_live_diagnostics(service)

    def execute_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        t0 = time.perf_counter()
        args = arguments if isinstance(arguments, dict) else {}
        status = "OK"
        finding = ""
        result: dict[str, Any] = {}

        try:
            if tool_name == "query_logs":
                result, finding = self._tool_query_logs(args)
            elif tool_name == "inspect_trace":
                result, finding = self._tool_inspect_trace(args)
            elif tool_name == "probe_service_runtime":
                result, finding = self._tool_probe_runtime(args)
            elif tool_name == "get_deploy_diff":
                result, finding = self._tool_get_deploy_diff(args)
            elif tool_name == "search_incident_memory":
                result, finding = self._tool_search_memory(args)
            else:
                status = "ERROR"
                result = {"error": f"Unknown tool '{tool_name}'"}
                finding = f"Unknown tool requested: {tool_name}"
        except Exception as exc:
            status = "ERROR"
            result = {"error": str(exc)}
            finding = f"Tool error: {exc}"

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        args_summary = ", ".join(f"{k}={json.dumps(v)}" for k, v in args.items()) or "default"
        step = InvestigationStep(
            step_index=len(self.steps) + 1,
            timestamp=utc_now_iso(),
            tool_name=tool_name,
            arguments_summary=args_summary[:140],
            finding_summary=finding[:240],
            duration_ms=elapsed_ms,
            status=status,  # type: ignore[arg-type]
        )
        self.steps.append(step)
        if self.on_step is not None:
            try:
                self.on_step(step)
            except Exception:
                pass
        return result

    def _tool_query_logs(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        svc = (args.get("service") or "").strip()
        lvl = (args.get("level") or "").strip().upper()
        canary_only = bool(args.get("canary_only", False))
        limit = max(1, min(25, int(args.get("limit") or 15)))

        filtered = self.logs
        if svc:
            filtered = [lg for lg in filtered if lg.service == svc]
        if lvl in ("INFO", "WARN", "ERROR"):
            filtered = [lg for lg in filtered if lg.level == lvl]
        if canary_only:
            filtered = [lg for lg in filtered if lg.is_canary]

        selected = filtered[-limit:]
        for lg in selected:
            self.observed_log_ids.add(lg.log_id)
            self.observed_trace_ids.add(lg.trace_id)

        err_count = sum(1 for lg in selected if lg.level == "ERROR" or lg.http_status >= 500)
        warn_count = sum(1 for lg in selected if lg.level == "WARN")
        canary_count = sum(1 for lg in selected if lg.is_canary)

        compact = [
            {
                "log_id": lg.log_id,
                "ts": lg.timestamp,
                "service": lg.service,
                "level": lg.level,
                "trace_id": lg.trace_id,
                "pod": lg.pod_name,
                "is_canary": lg.is_canary,
                "sha": lg.deploy_sha,
                "status": lg.http_status,
                "latency_ms": lg.latency_ms,
                "mem_pct": lg.mem_pct,
                "retries": lg.retries,
                "message": lg.message,
            }
            for lg in selected
        ]
        scope = svc or "all services"
        finding = (
            f"Matched {len(compact)} logs on {scope} "
            f"(errors={err_count}, warns={warn_count}, canary={canary_count})"
        )
        return {"count": len(compact), "logs": compact}, finding

    def _tool_inspect_trace(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        trace_id = (args.get("trace_id") or "").strip()
        detail = build_trace_detail(trace_id, self.logs)
        if detail is None:
            return {"error": f"No spans found for trace_id '{trace_id}'"}, f"Trace {trace_id} not found in buffer"

        for lg in detail.logs:
            self.observed_log_ids.add(lg.log_id)
        self.observed_trace_ids.add(trace_id)

        spans_out = [
            {
                "service": s.service,
                "operation": s.operation,
                "pod": s.pod_name,
                "sha": s.deploy_sha,
                "is_canary": s.is_canary,
                "status": s.http_status,
                "level": s.level,
                "duration_ms": s.duration_ms,
                "retries": s.retries,
                "log_id": s.log_id,
                "message": s.message,
            }
            for s in detail.spans
        ]
        chain = " -> ".join(f"{s.service}({s.http_status}/{s.duration_ms:.0f}ms)" for s in detail.spans)
        return (
            {
                "trace_id": trace_id,
                "total_duration_ms": detail.total_duration_ms,
                "span_count": len(spans_out),
                "spans": spans_out,
            },
            f"Traced {len(spans_out)} spans ({detail.total_duration_ms:.0f}ms): {chain}",
        )

    def _tool_probe_runtime(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        service = (args.get("service") or "").strip()
        diag = self._get_diagnostics(service)
        if diag.get("recent_deploy_diff"):
            self.discovered_deploy_diffs[service] = diag["recent_deploy_diff"]

        highlights: list[str] = [f"sha=#{diag.get('deploy_sha', '?')}"]
        if diag.get("canary_pct", 0) > 0:
            highlights.append(f"canary=#{diag.get('canary_sha')}@{diag.get('canary_pct')}%")
        if "pgbouncer" in diag:
            pg = diag["pgbouncer"]
            highlights.append(
                f"pool={pg.get('pool_active')}/{pg.get('pool_max')} queued={pg.get('pool_queued')} idle_to={pg.get('idle_transaction_timeout_sec')}s"
            )
        if "redis" in diag:
            rd = diag["redis"]
            highlights.append(
                f"hit_rate={rd.get('hit_rate_pct')}% evict={rd.get('evictions_per_sec')}/s ttl={rd.get('pricing_key_ttl_sec')}s policy={rd.get('eviction_policy')}"
            )
        if "retry_policy" in diag:
            rp = diag["retry_policy"]
            highlights.append(
                f"max_retries={rp.get('inventory_max_retries')} backoff={rp.get('backoff_ms')}ms cb={rp.get('circuit_breaker_enabled')}"
            )
        if "jwks_signer" in diag:
            jw = diag["jwks_signer"]
            highlights.append(
                f"waiting_threads={jw.get('waiting_threads')} lock={jw.get('lock_mode')}"
            )
        highlights.append(f"rss={diag.get('rss_mib', '?')}MiB")
        return diag, f"{service}: " + ", ".join(highlights)

    def _tool_get_deploy_diff(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        service = (args.get("service") or "").strip()
        diag = self._get_diagnostics(service)
        diff = diag.get("recent_deploy_diff")
        if diff:
            self.discovered_deploy_diffs[service] = diff
            return (
                {
                    "service": service,
                    "has_recent_diff": True,
                    "deploy_sha": diag.get("deploy_sha"),
                    "previous_sha": diag.get("previous_sha"),
                    "canary_sha": diag.get("canary_sha"),
                    "canary_pct": diag.get("canary_pct"),
                    "diff": diff,
                },
                f"{service} diff found (#{diff.get('sha')}): {diff.get('summary')}",
            )
        return (
            {
                "service": service,
                "has_recent_diff": False,
                "deploy_sha": diag.get("deploy_sha"),
                "previous_sha": diag.get("previous_sha"),
                "canary_pct": diag.get("canary_pct", 0),
                "message": "No recent code or config changes deployed on this service.",
            },
            f"{service}: no recent deploy diff (stable #{diag.get('deploy_sha', '?')})",
        )

    def _tool_search_memory(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        services = set(args.get("services") or [])
        matches = []
        for past in self.similar_incidents:
            overlap = services.intersection(
                set([past.trigger_service] + (past.rca.blast_radius if past.rca else []))
            )
            if not services or overlap:
                matches.append(
                    {
                        "incident_id": past.incident_id,
                        "root_cause_service": past.rca.root_cause_service if past.rca else past.trigger_service,
                        "summary": past.rca.summary if past.rca else past.trigger_reason,
                        "resolution_note": past.resolution_note or "No operator note.",
                    }
                )
        matches = matches[:3]
        return (
            {"matches": matches},
            f"Found {len(matches)} similar resolved incident(s) in Atlas memory",
        )


def topology_summary_text() -> str:
    edges_str = ", ".join(f"{a} -> {b}" for a, b in TOPOLOGY_EDGES)
    return (
        "7-service DAG topology: "
        f"{edges_str}. "
        "Note: checkout-svc reads redis-cache first; cache misses fall back to payments-svc & inventory-svc -> db-proxy."
    )
