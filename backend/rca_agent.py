"""Multi-step Agentic SRE RCA Engine using google-genai Interactions API + diagnostic tools."""

import json
import logging
import time
from typing import Any, Callable, Optional
import uuid

from google import genai
import httpx
from pydantic import BaseModel, Field

from backend.agent_tools import (
    AGENT_TOOL_DECLARATIONS,
    DiagnosticToolContext,
    topology_summary_text,
    utc_now_iso,
)
from backend.config import (
    AGENT_MAX_TOOL_TURNS,
    GEMINI_API_KEY,
    GEMINI_FALLBACK_MODEL,
    GEMINI_MODEL,
    GROQ_API_KEY,
    GROQ_FALLBACK_MODEL,
)
from backend.models import (
    DeployDiffPayload,
    FollowUpQA,
    HypothesisItem,
    IncidentRCA,
    IncidentRecord,
    InvestigationStep,
    LogEntry,
    MitigationStep,
)

logger = logging.getLogger("sentinel.rca")

INVESTIGATION_SYSTEM_INSTRUCTION = f"""You are a Principal Site Reliability Engineer (SRE) conducting live automated Root-Cause Analysis (RCA) on a production microservice fleet.

{topology_summary_text()}

Investigation protocol:
1. NEVER jump to conclusions from the triggering service alone—downstream victims (like db-proxy or inventory-svc) often throw 503s under sudden QPS surge when an upstream deploy (like redis-cache TTL/eviction changes OR checkout-svc aggressive retries/disabled circuit breaker) causes traffic amplification!
   - Key SRE causation rule: If a saturated service (e.g. db-proxy or inventory-svc) has `has_recent_diff: false` while an upstream caller (e.g. checkout-svc or redis-cache) has a recent deploy diff (`has_recent_diff: true`) introducing retry amplification (`max_retries=6, backoff=0, circuit_breaker=false`) or cache misses (`ttl=2s`), the UPSTREAM service with the faulty deploy is ALWAYS the single `root_cause_service`.
2. Use your diagnostic tools methodically before concluding:
   - Call `inspect_trace` on a failing trace_id to trace the exact hop-by-hop propagation.
   - Call `probe_service_runtime` and `get_deploy_diff` on the triggering service AND key upstream/downstream suspects (especially redis-cache, checkout-svc, payments-svc, db-proxy, auth-svc) to find the TRUE origin (config change, canary SHA, pool leak, TTL/eviction drop, retry amplification, JWKS deadlock, or memory leak).
   - Call `query_logs` if you need to check canary vs stable pods or WARN bursts on upstream services like redis-cache.
3. Keep tool calls focused and efficient (2 to 4 rounds total; batch parallel tool calls when probing multiple suspect services).
4. Distinguish clearly between the CONFIRMED root cause and RULED_OUT victim services.
5. For mitigation_steps, map executable actions to exact Sentinel action_type values:
   - `rollback_deploy` (reverts bad deploy SHA on root_cause_service)
   - `rollback_canary` (aborts canary split on canary-faulty service)
   - `flush_and_restore_cache` (restores Redis TTL/LRU/singleflight on redis-cache)
   - `recycle_pool` (resets PgBouncer pool on db-proxy)
   - `trip_circuit_breaker` (clamps retry budget & opens circuit breaker on checkout-svc)
   - `restart_pod` (rolling restart to reclaim memory/locks)
   - `scale_replicas` (adds +2 replicas)
   - `manual_only` (for verification or read-only checks)
"""

SYNTHESIS_PROMPT = (
    "Investigation complete. Now synthesize all tool findings, trace spans, runtime diagnostics, "
    "and deploy diffs into the final strictly valid IncidentRCA JSON matching the required schema.\n"
    "Rules:\n"
    "- root_cause_service MUST be the single originating cause (e.g. redis-cache for a cache stampede that overloaded db-proxy; checkout-svc for a retry storm; payments-svc for canary 500s or OOM).\n"
    "- blast_radius MUST be ordered starting with root_cause_service first, followed by impacted services in propagation order.\n"
    "- hypotheses MUST include 2 to 4 entries: 1 CONFIRMED root cause and 1 to 3 RULED_OUT suspects/victims with disproving evidence.\n"
    "- evidence_log_ids MUST contain 3 to 6 exact log_id strings verbatim from the logs/traces you inspected.\n"
    "- key_trace_ids MUST contain 1 to 3 exact trace_id strings verbatim.\n"
    "- mitigation_steps MUST include 3 to 4 ordered steps with executable action_type + target_service on actionable steps.\n"
    "- postmortem_markdown MUST include ## Summary, ## Timeline, ## Root Cause, ## Blast Radius, and ## Action Items."
)


class _FollowUpSchema(BaseModel):
    answer: str = Field(
        description="Direct, technical SRE answer grounded strictly in telemetry and tool outputs"
    )
    cited_log_ids: list[str] = Field(
        default_factory=list,
        description="Exact log_id strings supporting the answer",
    )
    cited_trace_ids: list[str] = Field(
        default_factory=list,
        description="Exact trace_id strings supporting the answer",
    )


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

    steps = getattr(interaction, "steps", None)
    if steps:
        for item in reversed(steps):
            candidate = getattr(item, "text", None)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                return item["text"].strip()

    raise ValueError("Gemini Interactions API response contained no text output")


def _extract_function_calls(interaction: object) -> list[dict[str, Any]]:
    """Defensively extract function_call items from interaction.outputs or interaction.steps."""
    raw_items: list[Any] = []
    for attr in ("outputs", "steps"):
        val = getattr(interaction, attr, None)
        if val:
            raw_items.extend(val)

    calls: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in raw_items:
        item_type = getattr(item, "type", None) if not isinstance(item, dict) else item.get("type")
        if item_type != "function_call":
            continue
        call_id = (
            getattr(item, "id", None) if not isinstance(item, dict) else item.get("id")
        ) or f"call-{len(calls) + 1}"
        if call_id in seen_ids:
            continue
        seen_ids.add(call_id)
        name = getattr(item, "name", None) if not isinstance(item, dict) else item.get("name")
        args = (
            getattr(item, "arguments", None)
            if not isinstance(item, dict)
            else item.get("arguments")
        )
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {}
        calls.append({"id": call_id, "name": name or "", "arguments": args or {}})
    return calls


def _build_initial_prompt(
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
            "pod": lg.pod_name,
            "is_canary": lg.is_canary,
            "sha": lg.deploy_sha,
            "status": lg.http_status,
            "latency_ms": lg.latency_ms,
            "mem_pct": lg.mem_pct,
            "retries": lg.retries,
            "message": lg.message,
        }
        for lg in logs[-28:]
    ]

    past_memory = [
        {
            "incident_id": past.incident_id,
            "root_cause_service": past.rca.root_cause_service if past.rca else past.trigger_service,
            "summary": past.rca.summary if past.rca else past.trigger_reason,
            "resolution_note": past.resolution_note or "No operator note.",
        }
        for past in similar_incidents[:2]
    ]

    payload = {
        "incident_id": incident_id,
        "trigger_service": trigger_service,
        "trigger_reason": trigger_reason,
        "fleet_deploy_shas": deploy_shas,
        "initial_log_slice": compact_logs,
        "similar_past_resolved_incidents": past_memory,
    }
    return (
        "An active production incident just opened. Use your diagnostic tools "
        "(inspect_trace, probe_service_runtime, get_deploy_diff, query_logs) to confirm "
        "the true root cause and rule out downstream symptoms before summarizing:\n"
        + json.dumps(payload, indent=2)
    )


def _sanitize_rca(rca: IncidentRCA, ctx: DiagnosticToolContext, logs: list[LogEntry]) -> IncidentRCA:
    valid_log_ids = ctx.observed_log_ids | {lg.log_id for lg in logs}
    filtered_logs = [lid for lid in rca.evidence_log_ids if lid in valid_log_ids]
    if not filtered_logs:
        anomalous = [
            lg.log_id
            for lg in logs
            if lg.level == "ERROR" or lg.http_status >= 500 or lg.mem_pct >= 92.0 or lg.level == "WARN"
        ]
        filtered_logs = anomalous[:5] if anomalous else [lg.log_id for lg in logs[-4:]]
    rca.evidence_log_ids = list(dict.fromkeys(filtered_logs))[:6]

    valid_trace_ids = ctx.observed_trace_ids | {lg.trace_id for lg in logs}
    filtered_traces = [tid for tid in rca.key_trace_ids if tid in valid_trace_ids]
    if not filtered_traces:
        err_traces = [
            lg.trace_id for lg in logs if lg.level == "ERROR" or lg.http_status >= 500
        ]
        filtered_traces = list(dict.fromkeys(err_traces))[-3:]
    rca.key_trace_ids = list(dict.fromkeys(filtered_traces))[:3]

    if rca.root_cause_service not in rca.blast_radius:
        rca.blast_radius = [rca.root_cause_service] + [
            s for s in rca.blast_radius if s != rca.root_cause_service
        ]
    return rca


def _pick_primary_deploy_diff(
    root_service: str, ctx: DiagnosticToolContext
) -> Optional[DeployDiffPayload]:
    raw = ctx.discovered_deploy_diffs.get(root_service)
    if raw is None and ctx.discovered_deploy_diffs:
        # Check if root service has a diff via direct lookup
        probe = ctx._get_diagnostics(root_service)
        raw = probe.get("recent_deploy_diff")
    elif raw is None:
        probe = ctx._get_diagnostics(root_service)
        raw = probe.get("recent_deploy_diff")

    if not raw or not isinstance(raw, dict):
        return None
    return DeployDiffPayload(
        service=root_service,
        sha=str(raw.get("sha", "")),
        previous_sha=str(raw.get("previous_sha", "")),
        author=str(raw.get("author", "")),
        summary=str(raw.get("summary", "")),
        diff_lines=[str(line) for line in (raw.get("diff_lines") or [])],
    )


def _run_deterministic_preflight_probes(
    ctx: DiagnosticToolContext, logs: list[LogEntry], trigger_service: str
) -> list[dict[str, Any]]:
    """Run targeted read-only probes if an LLM fails before calling tools, ensuring rich grounded evidence."""
    findings: list[dict[str, Any]] = []
    err_traces = [lg.trace_id for lg in logs if lg.level == "ERROR" or lg.http_status >= 500]
    if err_traces:
        findings.append(
            {"tool": "inspect_trace", "result": ctx.execute_tool("inspect_trace", {"trace_id": err_traces[-1]})}
        )

    suspects = list(
        dict.fromkeys(
            [trigger_service, "redis-cache", "checkout-svc", "payments-svc", "db-proxy", "auth-svc"]
        )
    )
    for svc in suspects:
        res = ctx.execute_tool("probe_service_runtime", {"service": svc})
        findings.append({"tool": f"probe_service_runtime({svc})", "result": res})
        if res.get("recent_deploy_diff"):
            diff_res = ctx.execute_tool("get_deploy_diff", {"service": svc})
            findings.append({"tool": f"get_deploy_diff({svc})", "result": diff_res})
    return findings


def _call_groq_structured_fallback(
    *,
    prompt: str,
    tool_transcript: list[dict[str, Any]],
) -> Optional[IncidentRCA]:
    """Optional tertiary overflow via Groq JSON API ONLY if both Gemini models fail and GROQ key is configured."""
    if not GROQ_API_KEY:
        return None
    try:
        schema_str = json.dumps(IncidentRCA.model_json_schema())
        messages = [
            {
                "role": "system",
                "content": (
                    INVESTIGATION_SYSTEM_INSTRUCTION
                    + "\nReturn ONLY raw JSON matching this exact JSON Schema:\n"
                    + schema_str
                ),
            },
            {
                "role": "user",
                "content": (
                    prompt
                    + "\n\nCollected diagnostic tool evidence:\n"
                    + json.dumps(tool_transcript, indent=2)
                    + "\n\n"
                    + SYNTHESIS_PROMPT
                ),
            },
        ]
        with httpx.Client(timeout=28.0) as client:
            resp = client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {GROQ_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": GROQ_FALLBACK_MODEL,
                    "messages": messages,
                    "response_format": {"type": "json_object"},
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            return IncidentRCA.model_validate_json(content)
    except Exception as exc:
        logger.warning("Groq tertiary fallback failed: %s", exc)
        return None


def _build_deterministic_fallback_rca(
    *,
    incident_id: str,
    trigger_service: str,
    trigger_reason: str,
    deploy_shas: dict[str, str],
    logs: list[LogEntry],
    ctx: DiagnosticToolContext,
    error_reason: str,
) -> IncidentRCA:
    """Evidence-driven heuristic fallback using probed runtime telemetry & deploy diffs."""
    if not ctx.steps:
        _run_deterministic_preflight_probes(ctx, logs, trigger_service)

    anomalous = [
        lg for lg in logs if lg.level == "ERROR" or lg.http_status >= 500 or lg.mem_pct >= 92.0
    ]
    all_msgs = " ".join(lg.message.lower() for lg in logs)
    err_traces = list(dict.fromkeys(lg.trace_id for lg in anomalous))[-3:]

    redis_diag = ctx._get_diagnostics("redis-cache")
    chk_diag = ctx._get_diagnostics("checkout-svc")
    pay_diag = ctx._get_diagnostics("payments-svc")
    db_diag = ctx._get_diagnostics("db-proxy")
    auth_diag = ctx._get_diagnostics("auth-svc")

    # 1. Cache stampede: Redis hit rate collapsed & eviction policy/TTL diff present
    if (
        redis_diag.get("redis", {}).get("hit_rate_pct", 95.0) < 30.0
        or "redis-cache" in ctx.discovered_deploy_diffs
    ):
        root_svc = "redis-cache"
        sha = str(redis_diag.get("deploy_sha", "3d7e9c1"))
        blast = ["redis-cache", "checkout-svc", "db-proxy", "payments-svc", "inventory-svc", "api-gateway"]
        summary = (
            f"redis-cache deploy #{sha} reduced pricing key TTL to 2s and disabled singleflight coalescing, "
            "collapsing hit rate below 10% and unleashing a 5x cache-miss stampede that saturated db-proxy."
        )
        hypotheses = [
            HypothesisItem(
                service="redis-cache",
                hypothesis="Bad TTL/eviction deploy triggered cache-miss stampede",
                verdict="CONFIRMED",
                evidence_summary=f"Runtime probe shows hit_rate={redis_diag.get('redis', {}).get('hit_rate_pct')}% and deploy diff #{sha} changed ttl 300s->2s.",
            ),
            HypothesisItem(
                service="db-proxy",
                hypothesis="Primary database pool regression on db-proxy",
                verdict="RULED_OUT",
                evidence_summary="db-proxy had no recent deploy diff; pool saturation was secondary to 5x upstream cache-bypass QPS.",
            ),
        ]
        steps = [
            MitigationStep(
                step_title="Restore Redis LRU policy, 300s TTL & warm pricing keys",
                command="redis-cli CONFIG SET maxmemory-policy volatile-lru && sentinel-cli cache warm --service redis-cache",
                rationale="Immediately halts cache-miss stampede and drains downstream db-proxy QPS surge.",
                action_type="flush_and_restore_cache",
                target_service="redis-cache",
                risk_level="LOW",
            ),
            MitigationStep(
                step_title=f"Roll back redis-cache deploy #{sha}",
                command="kubectl rollout undo deployment/redis-cache -n prod-ap-south-1",
                rationale="Permanently reverts pricing_key_ttl_sec=2 and restores singleflight coalescing.",
                action_type="rollback_deploy",
                target_service="redis-cache",
                risk_level="MEDIUM",
            ),
            MitigationStep(
                step_title="Verify db-proxy pool queue and checkout 2xx recovery",
                command="curl -fsS http://redis-cache:8004/diagnostics && curl -fsS http://db-proxy:8007/diagnostics",
                rationale="Confirms cache hit rate > 90% and PgBouncer queued connections dropped to 0.",
                action_type="manual_only",
                target_service="db-proxy",
                risk_level="LOW",
            ),
        ]
        is_canary = False

    # 2. Canary bad deploy on payments-svc
    elif pay_diag.get("canary_pct", 0) > 0 or any(lg.is_canary and lg.http_status >= 500 for lg in anomalous):
        root_svc = "payments-svc"
        sha = str(pay_diag.get("canary_sha", "e91b4c0"))
        blast = ["payments-svc", "checkout-svc", "api-gateway"]
        summary = (
            f"payments-svc canary release #{sha} ({pay_diag.get('canary_pct', 35)}% traffic) introduced a "
            "ROUND_EXACT decimal serialization panic causing HTTP 500s exclusively on canary pods while stable pods remained healthy."
        )
        hypotheses = [
            HypothesisItem(
                service="payments-svc",
                hypothesis=f"Canary release #{sha} decimal codec regression",
                verdict="CONFIRMED",
                evidence_summary=f"100% of HTTP 500 charges came from canary pods on #{sha}; diff shows ROUND_EXACT change.",
            ),
            HypothesisItem(
                service="db-proxy",
                hypothesis="Downstream database timeout",
                verdict="RULED_OUT",
                evidence_summary="Stable payments-svc pods and db-proxy queries continued succeeding at 200 OK with <25ms latency.",
            ),
        ]
        steps = [
            MitigationStep(
                step_title=f"Abort payments-svc canary rollout #{sha}",
                command="kubectl argo rollouts abort payments-svc -n prod-ap-south-1",
                rationale="Immediately shifts 100% of charge traffic off failing canary pods back to stable release.",
                action_type="rollback_canary",
                target_service="payments-svc",
                risk_level="LOW",
            ),
            MitigationStep(
                step_title="Verify HTTP 500 rate drops to 0% on checkout-svc",
                command="curl -fsS http://payments-svc:8005/diagnostics",
                rationale="Confirms canary_pct=0 and stable pods serve all POST /v1/charges.",
                action_type="manual_only",
                target_service="payments-svc",
                risk_level="LOW",
            ),
        ]
        is_canary = True

    # 3. Retry storm amplification from checkout-svc
    elif (
        chk_diag.get("retry_policy", {}).get("inventory_max_retries", 1) >= 4
        or "checkout-svc" in ctx.discovered_deploy_diffs
        or "immediate retries" in all_msgs
    ):
        root_svc = "checkout-svc"
        sha = str(chk_diag.get("deploy_sha", "7f3a9d4"))
        blast = ["checkout-svc", "inventory-svc", "db-proxy", "api-gateway"]
        summary = (
            f"checkout-svc deploy #{sha} raised inventory retries to 6 with 0ms backoff and disabled circuit breaking, "
            "amplifying request load 6x and cascading saturation across inventory-svc and db-proxy."
        )
        hypotheses = [
            HypothesisItem(
                service="checkout-svc",
                hypothesis="Unthrottled retry policy caused traffic amplification storm",
                verdict="CONFIRMED",
                evidence_summary=f"Deploy diff #{sha} set max_retries=6, backoff=0ms, circuit_breaker=false.",
            ),
            HypothesisItem(
                service="inventory-svc",
                hypothesis="Independent inventory-svc software defect",
                verdict="RULED_OUT",
                evidence_summary="inventory-svc had no recent deploy; worker queue saturation tracked inbound retry attempt counts.",
            ),
        ]
        steps = [
            MitigationStep(
                step_title="Engage circuit breaker & clamp checkout-svc retries",
                command="sentinel-cli policy clamp --service checkout-svc --max-retries 1 --backoff-ms 250 --circuit-breaker on",
                rationale="Immediately halts 6x retry amplification against inventory-svc and db-proxy.",
                action_type="trip_circuit_breaker",
                target_service="checkout-svc",
                risk_level="LOW",
            ),
            MitigationStep(
                step_title=f"Roll back checkout-svc deploy #{sha}",
                command="kubectl rollout undo deployment/checkout-svc -n prod-ap-south-1",
                rationale="Reverts upstream_clients.yaml to safe retry and backoff defaults.",
                action_type="rollback_deploy",
                target_service="checkout-svc",
                risk_level="MEDIUM",
            ),
            MitigationStep(
                step_title="Verify inventory-svc queue drains",
                command="curl -fsS http://inventory-svc:8006/health && curl -fsS http://checkout-svc:8003/diagnostics",
                rationale="Confirms retry storm ended and inventory reservation latency normalized.",
                action_type="manual_only",
                target_service="inventory-svc",
                risk_level="LOW",
            ),
        ]
        is_canary = False

    # 4. Direct db-proxy pool exhaustion
    elif (
        db_diag.get("pgbouncer", {}).get("idle_transaction_timeout_sec", 15) == 0
        or "db-proxy" in ctx.discovered_deploy_diffs
        or "idle_in_tx" in all_msgs
    ):
        root_svc = "db-proxy"
        sha = str(db_diag.get("deploy_sha", "c8f1a92"))
        blast = ["db-proxy", "payments-svc", "inventory-svc", "checkout-svc", "api-gateway"]
        summary = (
            f"db-proxy deploy #{sha} shrank default_pool_size from 100 to 24 and disabled idle transaction timeouts, "
            "exhausting PgBouncer slots (24/24) and cascading 503 failures across payments-svc, inventory-svc, and checkout-svc."
        )
        hypotheses = [
            HypothesisItem(
                service="db-proxy",
                hypothesis="PgBouncer pool shrink & connection leak in deploy",
                verdict="CONFIRMED",
                evidence_summary=f"Deploy diff #{sha} reduced pool_max to 24 and removed conn.release(); sqlstate=53300 on all callers.",
            ),
            HypothesisItem(
                service="payments-svc",
                hypothesis="Payments service timeout defect",
                verdict="RULED_OUT",
                evidence_summary="Both payments-svc and inventory-svc failed simultaneously waiting on shared db-proxy.",
            ),
        ]
        steps = [
            MitigationStep(
                step_title="Recycle PgBouncer pool & terminate idle transactions",
                command="psql -h db-proxy.internal -p 6432 -U pgbouncer -c 'SHOW POOLS; RECONNECT;'",
                rationale="Immediately reclaims leaked slots and restores pool capacity to 100.",
                action_type="recycle_pool",
                target_service="db-proxy",
                risk_level="LOW",
            ),
            MitigationStep(
                step_title=f"Roll back db-proxy deploy #{sha}",
                command="kubectl rollout undo deployment/db-proxy -n prod-ap-south-1",
                rationale="Reverts pgbouncer.ini and restores connection release guard.",
                action_type="rollback_deploy",
                target_service="db-proxy",
                risk_level="MEDIUM",
            ),
            MitigationStep(
                step_title="Verify payments & inventory 200 OK recovery",
                command="curl -fsS http://db-proxy:8007/diagnostics",
                rationale="Confirms pool_queued=0 and healthy latency across callers.",
                action_type="manual_only",
                target_service="db-proxy",
                risk_level="LOW",
            ),
        ]
        is_canary = False

    # 5. OOM memory leak on payments-svc
    elif "oomkilled" in all_msgs or "exit 137" in all_msgs or any(
        lg.service == "payments-svc" and lg.mem_pct >= 95.0 for lg in logs
    ):
        root_svc = "payments-svc"
        sha = str(pay_diag.get("deploy_sha", "a41e99f"))
        blast = ["payments-svc", "checkout-svc", "api-gateway"]
        summary = (
            f"payments-svc deploy #{sha} replaced the bounded LRU idempotency ring with an unbounded dict, "
            "driving worker RSS past the 2048MiB cgroup limit into OOMKilled (Exit 137) crash-loops."
        )
        hypotheses = [
            HypothesisItem(
                service="payments-svc",
                hypothesis="Unbounded heap leak causing cgroup OOMKilled",
                verdict="CONFIRMED",
                evidence_summary=f"RSS climbed to ~99.5% with Exit 137 crash-loops; diff #{sha} removed LRUCache cap.",
            ),
            HypothesisItem(
                service="db-proxy",
                hypothesis="Database query stall backing up memory",
                verdict="RULED_OUT",
                evidence_summary="db-proxy remained healthy (<25ms, 0% errors) throughout the payments-svc memory ramp.",
            ),
        ]
        steps = [
            MitigationStep(
                step_title=f"Roll back payments-svc deploy #{sha}",
                command="kubectl rollout undo deployment/payments-svc -n prod-ap-south-1",
                rationale="Restores bounded LRUCache idempotency store and stops RSS growth.",
                action_type="rollback_deploy",
                target_service="payments-svc",
                risk_level="MEDIUM",
            ),
            MitigationStep(
                step_title="Rolling restart payments-svc pods to clear leaking heap",
                command="kubectl rollout restart deployment/payments-svc -n prod-ap-south-1",
                rationale="Reclaims leaked worker memory and clears CrashLoopBackOff state.",
                action_type="restart_pod",
                target_service="payments-svc",
                risk_level="MEDIUM",
            ),
        ]
        is_canary = False

    # 6. Auth JWKS mutex deadlock
    elif (
        auth_diag.get("jwks_signer", {}).get("waiting_threads", 0) > 0
        or "jwks" in all_msgs
        or "auth-svc" in ctx.discovered_deploy_diffs
    ):
        root_svc = "auth-svc"
        sha = str(auth_diag.get("deploy_sha", "9b2d88e"))
        blast = ["auth-svc", "api-gateway"]
        summary = (
            f"auth-svc deploy #{sha} replaced the JWKS read/write lock with a non-reentrant global mutex, "
            "deadlocking RS256 token verification and causing 502 Bad Gateway rejections at api-gateway."
        )
        hypotheses = [
            HypothesisItem(
                service="auth-svc",
                hypothesis="JWKS signing mutex deadlock stalled token verification",
                verdict="CONFIRMED",
                evidence_summary=f"64 threads blocked on global_mutex in deploy #{sha}; api-gateway failed on auth step before checkout.",
            ),
            HypothesisItem(
                service="checkout-svc",
                hypothesis="Downstream checkout outage",
                verdict="RULED_OUT",
                evidence_summary="api-gateway aborted requests with 502 on auth-svc verification; checkout-svc was unaffected.",
            ),
        ]
        steps = [
            MitigationStep(
                step_title=f"Roll back auth-svc deploy #{sha}",
                command="kubectl rollout undo deployment/auth-svc -n prod-ap-south-1",
                rationale="Restores RWMutex read lock for RS256 token signing.",
                action_type="rollback_deploy",
                target_service="auth-svc",
                risk_level="MEDIUM",
            ),
            MitigationStep(
                step_title="Rolling restart deadlocked auth-svc pods",
                command="kubectl rollout restart deployment/auth-svc -n prod-ap-south-1",
                rationale="Unblocks 64 stalled signing workers immediately.",
                action_type="restart_pod",
                target_service="auth-svc",
                risk_level="MEDIUM",
            ),
        ]
        is_canary = False
    else:
        root_svc = trigger_service
        sha = deploy_shas.get(root_svc, "none").split()[0]
        affected = list(dict.fromkeys([lg.service for lg in anomalous] or [trigger_service]))
        blast = [root_svc] + [s for s in affected if s != root_svc]
        summary = (
            f"Deterministic anomaly gate detected an outage on {root_svc} ({trigger_reason}). "
            f"Evidence-driven fallback RCA synthesized while LLM provider returned ({error_reason})."
        )
        hypotheses = [
            HypothesisItem(
                service=root_svc,
                hypothesis="Service-level fault or resource saturation",
                verdict="CONFIRMED",
                evidence_summary=f"Gate triggered on {trigger_service}: {trigger_reason}.",
            )
        ]
        steps = [
            MitigationStep(
                step_title=f"Roll back deployment on {root_svc}",
                command=f"kubectl rollout undo deployment/{root_svc} -n prod-ap-south-1",
                rationale="Reverts latest changes on the failing service.",
                action_type="rollback_deploy",
                target_service=root_svc,
                risk_level="MEDIUM",
            ),
            MitigationStep(
                step_title=f"Rolling restart {root_svc} pods",
                command=f"kubectl rollout restart deployment/{root_svc} -n prod-ap-south-1",
                rationale="Clears transient stuck workers or memory pressure.",
                action_type="restart_pod",
                target_service=root_svc,
                risk_level="MEDIUM",
            ),
        ]
        is_canary = False

    evidence_ids = [lg.log_id for lg in anomalous[:5]] or [lg.log_id for lg in logs[-4:]]
    postmortem = (
        f"# Blameless Postmortem — {incident_id}\n\n"
        f"## Summary\n{summary}\n\n"
        f"## Timeline\n"
        f"- **Detection:** Deterministic anomaly gate opened on `{trigger_service}` ({trigger_reason}).\n"
        f"- **Investigation:** Automated diagnostic probes isolated `{root_svc}` (fallback reason: `{error_reason}`).\n\n"
        f"## Root Cause\nOriginating failure isolated to `{root_svc}` (`#{sha}`).\n\n"
        f"## Blast Radius\n`{' -> '.join(blast)}`\n\n"
        f"## Action Items\n"
        f"- Add automated canary & config-diff regression gate for `{root_svc}`.\n"
        f"- Add pre-merge chaos test covering `{root_svc}` failure propagation.\n"
    )
    return IncidentRCA(
        severity="SEV-1",
        root_cause_service=root_svc,
        triggering_deploy_sha=sha,
        is_canary_fault=is_canary,
        blast_radius=blast,
        summary=summary,
        hypotheses=hypotheses,
        evidence_log_ids=evidence_ids,
        key_trace_ids=err_traces,
        mitigation_steps=steps,
        confidence=78,
        postmortem_markdown=postmortem,
    )


def _run_gemini_agentic_loop(
    *,
    client: genai.Client,
    model_name: str,
    initial_prompt: str,
    ctx: DiagnosticToolContext,
    prior_tool_transcript: list[dict[str, Any]],
    is_primary: bool,
) -> tuple[IncidentRCA, list[dict[str, Any]]]:
    """
    Runs multi-turn tool-calling investigation using google-genai Interactions API,
    then chains a final Pydantic v2 schema-enforced synthesis interaction.
    """
    interactions_api = client.interactions
    if hasattr(interactions_api, "with_options"):
        interactions_api = interactions_api.with_options(max_retries=0 if is_primary else 1)

    turn_input: Any = initial_prompt
    if prior_tool_transcript:
        turn_input = (
            initial_prompt
            + "\n\nDiagnostic tool findings already collected:\n"
            + json.dumps(prior_tool_transcript, indent=2)
            + "\nContinue investigating any missing suspects or proceed directly to final conclusions."
        )

    last_interaction_id: Optional[str] = None
    transcript = list(prior_tool_transcript)

    # Phase 1: Tool-calling investigation turns (up to AGENT_MAX_TOOL_TURNS)
    for _turn in range(AGENT_MAX_TOOL_TURNS):
        kwargs: dict[str, Any] = {
            "model": model_name,
            "input": turn_input,
            "tools": AGENT_TOOL_DECLARATIONS,
            "timeout": 22.0 if is_primary else 28.0,
        }
        if last_interaction_id:
            kwargs["previous_interaction_id"] = last_interaction_id
        else:
            kwargs["system_instruction"] = INVESTIGATION_SYSTEM_INSTRUCTION

        interaction = interactions_api.create(**kwargs)
        last_interaction_id = getattr(interaction, "id", None)
        calls = _extract_function_calls(interaction)

        if not calls:
            # Agent finished gathering evidence -> proceed to strict JSON synthesis
            break

        tool_results_payload: list[dict[str, Any]] = []
        for fc in calls:
            res = ctx.execute_tool(fc["name"], fc["arguments"])
            transcript.append(
                {"tool": fc["name"], "arguments": fc["arguments"], "result": res}
            )
            tool_results_payload.append(
                {
                    "type": "function_result",
                    "name": fc["name"],
                    "call_id": fc["id"],
                    "result": json.dumps(res),
                }
            )
        turn_input = tool_results_payload

    # Phase 2: Strict flat Pydantic v2 structured JSON synthesis
    synth_kwargs: dict[str, Any] = {
        "model": model_name,
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema": IncidentRCA.model_json_schema(),
        },
        "timeout": 24.0 if is_primary else 30.0,
    }
    if last_interaction_id:
        synth_kwargs["previous_interaction_id"] = last_interaction_id
        synth_kwargs["input"] = SYNTHESIS_PROMPT
    else:
        synth_kwargs["system_instruction"] = INVESTIGATION_SYSTEM_INSTRUCTION
        synth_kwargs["input"] = (
            initial_prompt
            + "\n\nCollected diagnostic tool evidence:\n"
            + json.dumps(transcript, indent=2)
            + "\n\n"
            + SYNTHESIS_PROMPT
        )

    final_interaction = interactions_api.create(**synth_kwargs)
    raw_text = _extract_interaction_text(final_interaction)
    parsed = IncidentRCA.model_validate_json(raw_text)
    return parsed, transcript


def analyze_incident(
    *,
    incident_id: str,
    trigger_service: str,
    trigger_reason: str,
    deploy_shas: dict[str, str],
    logs: list[LogEntry],
    similar_incidents: Optional[list[IncidentRecord]] = None,
    all_buffer_logs: Optional[list[LogEntry]] = None,
    mock_diagnostics: Optional[dict[str, dict[str, Any]]] = None,
    on_step: Optional[Callable[[InvestigationStep], None]] = None,
) -> tuple[IncidentRCA, str, str, float, list[InvestigationStep], Optional[DeployDiffPayload]]:
    """
    Runs multi-step Agentic SRE RCA using google-genai Interactions API + diagnostic tools.
    Returns: (rca, rca_status, model_used, latency_ms, investigation_steps, deploy_diff)
    """
    t0 = time.perf_counter()
    similar = similar_incidents or []
    tool_logs = all_buffer_logs if all_buffer_logs is not None else logs

    ctx = DiagnosticToolContext(
        logs=tool_logs,
        similar_incidents=similar,
        mock_diagnostics=mock_diagnostics,
        on_step=on_step,
    )

    initial_prompt = _build_initial_prompt(
        incident_id=incident_id,
        trigger_service=trigger_service,
        trigger_reason=trigger_reason,
        deploy_shas=deploy_shas,
        logs=logs,
        similar_incidents=similar,
    )

    transcript: list[dict[str, Any]] = []
    last_err = "GEMINI_API_KEY unset"

    if GEMINI_API_KEY:
        models_to_try = list(dict.fromkeys([GEMINI_MODEL, GEMINI_FALLBACK_MODEL]))

        for idx, model_name in enumerate(models_to_try):
            is_primary = idx == 0 and len(models_to_try) > 1
            try:
                call_t0 = time.perf_counter()
                client = genai.Client(
                    api_key=GEMINI_API_KEY,
                    http_options={
                        "retry_options": {"attempts": 1 if is_primary else 2},
                        "timeout": 20000 if is_primary else 28000,
                    },
                )
                parsed, transcript = _run_gemini_agentic_loop(
                    client=client,
                    model_name=model_name,
                    initial_prompt=initial_prompt,
                    ctx=ctx,
                    prior_tool_transcript=transcript,
                    is_primary=is_primary,
                )
                sanitized = _sanitize_rca(parsed, ctx, logs)
                diff_payload = _pick_primary_deploy_diff(sanitized.root_cause_service, ctx)
                elapsed_ms = round((time.perf_counter() - call_t0) * 1000.0, 1)
                logger.info(
                    "Agentic RCA complete for %s via %s in %.1fms (%d tool steps, root=%s, conf=%d%%)",
                    incident_id,
                    model_name,
                    elapsed_ms,
                    len(ctx.steps),
                    sanitized.root_cause_service,
                    sanitized.confidence,
                )
                return sanitized, "COMPLETE", model_name, elapsed_ms, ctx.steps, diff_payload
            except Exception as exc:
                last_err = f"{model_name}: {type(exc).__name__}: {exc}"
                logger.warning("Agentic RCA failed on %s: %s", model_name, exc)

    # Optional tertiary overflow via Groq if both Gemini models failed AND GROQ key is present
    if GROQ_API_KEY:
        if not transcript:
            transcript = _run_deterministic_preflight_probes(ctx, logs, trigger_service)
        groq_t0 = time.perf_counter()
        groq_rca = _call_groq_structured_fallback(
            prompt=initial_prompt, tool_transcript=transcript
        )
        if groq_rca is not None:
            sanitized = _sanitize_rca(groq_rca, ctx, logs)
            diff_payload = _pick_primary_deploy_diff(sanitized.root_cause_service, ctx)
            elapsed_ms = round((time.perf_counter() - groq_t0) * 1000.0, 1)
            return sanitized, "COMPLETE", f"groq/{GROQ_FALLBACK_MODEL}", elapsed_ms, ctx.steps, diff_payload

    # Final graceful deterministic fallback (never crashes!)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    fallback_rca = _build_deterministic_fallback_rca(
        incident_id=incident_id,
        trigger_service=trigger_service,
        trigger_reason=trigger_reason,
        deploy_shas=deploy_shas,
        logs=logs,
        ctx=ctx,
        error_reason=last_err,
    )
    sanitized = _sanitize_rca(fallback_rca, ctx, logs)
    diff_payload = _pick_primary_deploy_diff(sanitized.root_cause_service, ctx)
    return sanitized, "FALLBACK", "heuristic-fallback", elapsed_ms, ctx.steps, diff_payload


def answer_followup_question(
    *,
    incident: IncidentRecord,
    question: str,
    all_buffer_logs: list[LogEntry],
    similar_incidents: Optional[list[IncidentRecord]] = None,
) -> FollowUpQA:
    """Runs a bounded 2-turn tool-enabled SRE follow-up query on an incident."""
    t0 = time.perf_counter()
    ctx = DiagnosticToolContext(
        logs=all_buffer_logs or incident.anomalous_logs,
        similar_incidents=similar_incidents or [],
    )
    context_payload = {
        "incident_id": incident.incident_id,
        "status": incident.status,
        "trigger_service": incident.trigger_service,
        "trigger_reason": incident.trigger_reason,
        "rca_summary": incident.rca.summary if incident.rca else "RCA pending",
        "root_cause_service": incident.rca.root_cause_service if incident.rca else incident.trigger_service,
        "blast_radius": incident.rca.blast_radius if incident.rca else [],
        "correlated_traces": incident.correlated_traces[:5],
        "operator_question": question,
    }
    prompt = (
        "Answer the on-call SRE's follow-up diagnostic question using live tools if needed. "
        "Be concise, concrete, and cite exact log_ids or trace_ids:\n"
        + json.dumps(context_payload, indent=2)
    )

    if GEMINI_API_KEY:
        models_to_try = list(dict.fromkeys([GEMINI_MODEL, GEMINI_FALLBACK_MODEL]))
        for idx, model_name in enumerate(models_to_try):
            is_primary = idx == 0 and len(models_to_try) > 1
            try:
                client = genai.Client(
                    api_key=GEMINI_API_KEY,
                    http_options={
                        "retry_options": {"attempts": 1 if is_primary else 2},
                        "timeout": 18000 if is_primary else 24000,
                    },
                )
                api = client.interactions
                last_id: Optional[str] = None
                turn_input: Any = prompt
                for _ in range(2):
                    kwargs: dict[str, Any] = {
                        "model": model_name,
                        "input": turn_input,
                        "tools": AGENT_TOOL_DECLARATIONS,
                        "timeout": 18.0,
                    }
                    if last_id:
                        kwargs["previous_interaction_id"] = last_id
                    else:
                        kwargs["system_instruction"] = INVESTIGATION_SYSTEM_INSTRUCTION
                    inter = api.create(**kwargs)
                    last_id = getattr(inter, "id", None)
                    calls = _extract_function_calls(inter)
                    if not calls:
                        break
                    tool_results = []
                    for fc in calls:
                        res = ctx.execute_tool(fc["name"], fc["arguments"])
                        tool_results.append(
                            {
                                "type": "function_result",
                                "name": fc["name"],
                                "call_id": fc["id"],
                                "result": json.dumps(res),
                            }
                        )
                    turn_input = tool_results

                synth = api.create(
                    model=model_name,
                    previous_interaction_id=last_id,
                    input="Return strictly valid JSON answering the SRE question.",
                    response_format={
                        "type": "text",
                        "mime_type": "application/json",
                        "schema": _FollowUpSchema.model_json_schema(),
                    },
                    timeout=20.0,
                )
                parsed = _FollowUpSchema.model_validate_json(_extract_interaction_text(synth))
                valid_logs = ctx.observed_log_ids | {lg.log_id for lg in incident.anomalous_logs}
                valid_traces = ctx.observed_trace_ids | set(incident.correlated_traces)
                return FollowUpQA(
                    qa_id=f"qa-{uuid.uuid4().hex[:8]}",
                    timestamp=utc_now_iso(),
                    question=question,
                    answer=parsed.answer,
                    cited_log_ids=[l for l in parsed.cited_log_ids if l in valid_logs][:5],
                    cited_trace_ids=[t for t in parsed.cited_trace_ids if t in valid_traces][:3],
                    tools_used=list(dict.fromkeys(s.tool_name for s in ctx.steps)),
                    model_used=model_name,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                )
            except Exception as exc:
                logger.warning("Follow-up query failed on %s: %s", model_name, exc)

    # Deterministic fallback answer using live probe
    target = incident.rca.root_cause_service if incident.rca else incident.trigger_service
    diag = ctx.execute_tool("probe_service_runtime", {"service": target})
    return FollowUpQA(
        qa_id=f"qa-{uuid.uuid4().hex[:8]}",
        timestamp=utc_now_iso(),
        question=question,
        answer=(
            f"Live diagnostic probe on {target}: deploy #{diag.get('deploy_sha', '?')}, "
            f"canary={diag.get('canary_sha', 'none')}@{diag.get('canary_pct', 0)}%, "
            f"replicas={diag.get('replicas', '?')}, rss={diag.get('rss_mib', '?')}MiB."
        ),
        cited_log_ids=[lg.log_id for lg in incident.anomalous_logs[:3]],
        cited_trace_ids=incident.correlated_traces[:2],
        tools_used=[s.tool_name for s in ctx.steps],
        model_used="heuristic-fallback",
        latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
    )
