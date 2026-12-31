"""Deterministic replay benchmark for Sentinel AIOps Anomaly Gate & Gemini RCA Engine.

Replays 4 fixed, timestamped multi-service log fixtures (3 real outages + 1 noisy WARN decoy)
through AnomalyDetector and invokes the live Gemini Interactions API RCA engine ONLY when
the deterministic gate opens an incident.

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

BASE_EPOCH = datetime(2026, 12, 31, 17, 0, 0, tzinfo=timezone.utc)


def _iso(offset_sec: float) -> str:
    dt = BASE_EPOCH + timedelta(seconds=offset_sec)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _baseline_logs(prefix: str) -> list[LogEntry]:
    """12 healthy baseline logs (4 full cross-service traces across auth -> payments -> db-proxy)."""
    logs: list[LogEntry] = []
    for cycle in range(4):
        t = cycle * 1.2
        trace_id = f"tr-{prefix}-ok-{cycle + 1:02d}"
        logs.append(
            LogEntry(
                timestamp=_iso(t + 0.05),
                log_id=f"log-dbp-{prefix}ok{cycle + 1:02d}",
                service="db-proxy",
                level="INFO",
                trace_id=trace_id,
                latency_ms=16.5 + cycle * 1.4,
                http_status=200,
                deploy_sha="c8f1a92",
                cpu_pct=21.0,
                mem_pct=41.5,
                message=f"SELECT ledger_balances executed in {16.5 + cycle * 1.4:.1f}ms (pool=14/100)",
            )
        )
        logs.append(
            LogEntry(
                timestamp=_iso(t + 0.12),
                log_id=f"log-pay-{prefix}ok{cycle + 1:02d}",
                service="payments-svc",
                level="INFO",
                trace_id=trace_id,
                latency_ms=27.0 + cycle * 1.6,
                http_status=200,
                deploy_sha="a41e70d",
                cpu_pct=26.0,
                mem_pct=46.0,
                message=f"POST /v1/charges settled in {27.0 + cycle * 1.6:.1f}ms (downstream=200)",
            )
        )
        logs.append(
            LogEntry(
                timestamp=_iso(t + 0.20),
                log_id=f"log-auth-{prefix}ok{cycle + 1:02d}",
                service="auth-svc",
                level="INFO",
                trace_id=trace_id,
                latency_ms=20.0 + cycle * 1.1,
                http_status=200,
                deploy_sha="9b2d31f",
                cpu_pct=22.0,
                mem_pct=39.0,
                message=f"JWT session verified for /v1/session in {20.0 + cycle * 1.1:.1f}ms (downstream=200)",
            )
        )
    return logs


def build_db_pool_fixture() -> list[LogEntry]:
    logs = _baseline_logs("db")
    for cycle in range(6):
        t = 6.0 + cycle * 1.1
        trace_id = f"tr-bench-db-{cycle + 1:02d}"
        queued = 42 + cycle * 3
        logs.append(
            LogEntry(
                timestamp=_iso(t + 0.10),
                log_id=f"log-dbp-pool{cycle + 1:02d}",
                service="db-proxy",
                level="ERROR",
                trace_id=trace_id,
                latency_ms=1180.0 + cycle * 95.0,
                http_status=503,
                deploy_sha="c8f1a92",
                cpu_pct=84.5 + cycle * 1.2,
                mem_pct=71.0 + cycle * 0.6,
                message=(
                    f"PgBouncer connection pool exhausted (100/100 active, {queued} queued) "
                    "— unclosed transaction leak introduced in deploy #c8f1a92 [sqlstate=53300]"
                ),
            )
        )
        logs.append(
            LogEntry(
                timestamp=_iso(t + 0.22),
                log_id=f"log-pay-pool{cycle + 1:02d}",
                service="payments-svc",
                level="ERROR",
                trace_id=trace_id,
                latency_ms=1320.0 + cycle * 105.0,
                http_status=503,
                deploy_sha="a41e70d",
                cpu_pct=58.0,
                mem_pct=54.0,
                message=(
                    "Upstream db-proxy 503 timeout on POST /v1/charges — "
                    "pool acquisition exceeded 1000ms"
                ),
            )
        )
        is_504 = cycle % 2 == 1
        logs.append(
            LogEntry(
                timestamp=_iso(t + 0.34),
                log_id=f"log-auth-pool{cycle + 1:02d}",
                service="auth-svc",
                level="ERROR" if is_504 else "WARN",
                trace_id=trace_id,
                latency_ms=720.0 + cycle * 45.0,
                http_status=504 if is_504 else 200,
                deploy_sha="9b2d31f",
                cpu_pct=48.0,
                mem_pct=44.0,
                message=(
                    "Session audit write degraded — downstream payments-svc tail latency spike "
                    "(p99 > 900ms)"
                ),
            )
        )
    return logs


def build_oom_leak_fixture() -> list[LogEntry]:
    logs = _baseline_logs("oom")
    mem_ramp = [82.5, 95.8, 98.6, 99.1, 99.4, 99.6]
    for cycle in range(6):
        t = 6.0 + cycle * 1.1
        trace_id = f"tr-bench-oom-{cycle + 1:02d}"
        mem_val = mem_ramp[cycle]
        # db-proxy stays completely healthy
        logs.append(
            LogEntry(
                timestamp=_iso(t + 0.05),
                log_id=f"log-dbp-oom{cycle + 1:02d}",
                service="db-proxy",
                level="INFO",
                trace_id=f"tr-bench-dbhb-{cycle + 1:02d}",
                latency_ms=17.2 + cycle * 0.5,
                http_status=200,
                deploy_sha="c8f1a92",
                cpu_pct=19.0,
                mem_pct=41.0,
                message="SELECT ledger_balances executed in 17.5ms (pool=12/100)",
            )
        )
        if cycle == 0:
            logs.append(
                LogEntry(
                    timestamp=_iso(t + 0.14),
                    log_id=f"log-pay-oom{cycle + 1:02d}",
                    service="payments-svc",
                    level="WARN",
                    trace_id=trace_id,
                    latency_ms=165.0,
                    http_status=200,
                    deploy_sha="a41e70d",
                    cpu_pct=71.0,
                    mem_pct=mem_val,
                    message=(
                        "Heap allocation spike detected in settlement worker "
                        "(RSS 1690MiB/2048MiB, GC pause 140ms)"
                    ),
                )
            )
            logs.append(
                LogEntry(
                    timestamp=_iso(t + 0.25),
                    log_id=f"log-auth-oom{cycle + 1:02d}",
                    service="auth-svc",
                    level="INFO",
                    trace_id=trace_id,
                    latency_ms=26.0,
                    http_status=200,
                    deploy_sha="9b2d31f",
                    cpu_pct=24.0,
                    mem_pct=40.0,
                    message="JWT session verified for /v1/session in 26.0ms (downstream=200)",
                )
            )
        else:
            logs.append(
                LogEntry(
                    timestamp=_iso(t + 0.16),
                    log_id=f"log-pay-oom{cycle + 1:02d}",
                    service="payments-svc",
                    level="ERROR",
                    trace_id=trace_id,
                    latency_ms=940.0 + cycle * 85.0,
                    http_status=503,
                    deploy_sha="a41e70d",
                    cpu_pct=91.5,
                    mem_pct=mem_val,
                    message=(
                        f"Container OOMKilled (Exit 137) — worker RSS 2046MiB/2048MiB cgroup limit exceeded; "
                        f"CrashLoopBackOff restart #{cycle} (deploy #a41e70d)"
                    ),
                )
            )
            logs.append(
                LogEntry(
                    timestamp=_iso(t + 0.28),
                    log_id=f"log-auth-oom{cycle + 1:02d}",
                    service="auth-svc",
                    level="ERROR",
                    trace_id=trace_id,
                    latency_ms=540.0 + cycle * 55.0,
                    http_status=502,
                    deploy_sha="9b2d31f",
                    cpu_pct=39.0,
                    mem_pct=42.0,
                    message=(
                        "Downstream payments-svc connection reset during session checkout — "
                        "upstream peer closed socket (502)"
                    ),
                )
            )
    return logs


def build_upstream_502_fixture() -> list[LogEntry]:
    logs = _baseline_logs("502")
    for cycle in range(6):
        t = 6.0 + cycle * 1.1
        trace_id = f"tr-bench-502-{cycle + 1:02d}"
        logs.append(
            LogEntry(
                timestamp=_iso(t + 0.08),
                log_id=f"log-auth-502{cycle + 1:02d}",
                service="auth-svc",
                level="ERROR",
                trace_id=trace_id,
                latency_ms=1020.0 + cycle * 70.0,
                http_status=502 if cycle % 2 == 0 else 500,
                deploy_sha="9b2d31f",
                cpu_pct=91.0 + cycle * 0.9,
                mem_pct=58.0,
                message=(
                    "RS256 token signing stalled — JWKS key-rotation mutex deadlock "
                    "on /v1/token/verify (deploy #9b2d31f)"
                ),
            )
        )
        logs.append(
            LogEntry(
                timestamp=_iso(t + 0.20),
                log_id=f"log-pay-502{cycle + 1:02d}",
                service="payments-svc",
                level="ERROR",
                trace_id=trace_id,
                latency_ms=1080.0 + cycle * 75.0,
                http_status=502,
                deploy_sha="a41e70d",
                cpu_pct=51.0,
                mem_pct=50.0,
                message=(
                    "502 Bad Gateway from auth-svc /v1/token/verify — "
                    "cascading checkout authorization failure"
                ),
            )
        )
        logs.append(
            LogEntry(
                timestamp=_iso(t + 0.30),
                log_id=f"log-dbp-502{cycle + 1:02d}",
                service="db-proxy",
                level="INFO",
                trace_id=f"tr-bench-dbok-{cycle + 1:02d}",
                latency_ms=15.8 + cycle * 0.6,
                http_status=200,
                deploy_sha="c8f1a92",
                cpu_pct=18.0,
                mem_pct=41.0,
                message="SELECT ledger_balances executed in 16.0ms (pool=11/100)",
            )
        )
    return logs


def build_noisy_warn_decoy_fixture() -> list[LogEntry]:
    logs = _baseline_logs("warn")
    for cycle in range(6):
        t = 6.0 + cycle * 1.1
        trace_id = f"tr-bench-warn-{cycle + 1:02d}"
        # 2 benign deprecation WARNs per cycle on auth-svc (12 total), 0% 5xx, normal latency
        for dup in range(2):
            logs.append(
                LogEntry(
                    timestamp=_iso(t + 0.04 + dup * 0.03),
                    log_id=f"log-auth-warn{cycle + 1:02d}{dup}",
                    service="auth-svc",
                    level="WARN",
                    trace_id=trace_id if dup == 0 else f"{trace_id}-b",
                    latency_ms=19.0 + cycle * 1.2 + dup,
                    http_status=200,
                    deploy_sha="9b2d31f",
                    cpu_pct=23.5,
                    mem_pct=39.5,
                    message=(
                        "Deprecated header X-Legacy-Client-Version on /v1/session — "
                        "removal scheduled in v4.2"
                    ),
                )
            )
        logs.append(
            LogEntry(
                timestamp=_iso(t + 0.14),
                log_id=f"log-dbp-warn{cycle + 1:02d}",
                service="db-proxy",
                level="INFO",
                trace_id=trace_id,
                latency_ms=18.0 + cycle * 0.7,
                http_status=200,
                deploy_sha="c8f1a92",
                cpu_pct=20.0,
                mem_pct=41.0,
                message="SELECT ledger_balances executed in 18.4ms (pool=14/100)",
            )
        )
        logs.append(
            LogEntry(
                timestamp=_iso(t + 0.22),
                log_id=f"log-pay-warn{cycle + 1:02d}",
                service="payments-svc",
                level="INFO",
                trace_id=trace_id,
                latency_ms=26.5 + cycle * 0.9,
                http_status=200,
                deploy_sha="a41e70d",
                cpu_pct=25.0,
                mem_pct=46.5,
                message="POST /v1/charges settled in 27.1ms (downstream=200)",
            )
        )
    return logs


def select_correlated_slice(logs: list[LogEntry]) -> list[LogEntry]:
    anomalous_traces = {
        lg.trace_id
        for lg in logs
        if lg.level == "ERROR" or lg.http_status >= 500 or lg.latency_ms >= 150.0 or lg.mem_pct >= 90.0
    }
    selected = [
        lg
        for lg in logs
        if lg.trace_id in anomalous_traces
        or lg.level == "ERROR"
        or lg.http_status >= 500
        or lg.mem_pct >= 88.0
    ]
    return selected[-35:] if selected else logs[-25:]


def run_benchmark() -> dict[str, Any]:
    scenarios = [
        ("db_pool_exhaustion", True, "db-proxy", build_db_pool_fixture()),
        ("oom_memory_leak", True, "payments-svc", build_oom_leak_fixture()),
        ("upstream_502_cascade", True, "auth-svc", build_upstream_502_fixture()),
        ("noisy_warn_decoy", False, "NONE", build_noisy_warn_decoy_fixture()),
    ]

    rows: list[dict[str, Any]] = []
    outage_mttds: list[int] = []
    rca_latencies: list[float] = []
    root_correct = 0
    outage_total = 0
    decoy_total = 0
    decoy_suppressed_ok = 0
    evidence_grounded_total = 0
    evidence_cited_total = 0

    for idx, (name, should_trigger, expected_root, fixture_logs) in enumerate(scenarios, start=1):
        detector = AnomalyDetector()
        triggers = []
        for lg in fixture_logs:
            trig = detector.ingest(lg, now_ts=parse_timestamp_sec(lg.timestamp))
            if trig is not None:
                triggers.append(trig)

        triggered = len(triggers) > 0
        dedupe_ok = len(triggers) <= 1

        if not should_trigger:
            decoy_total += 1
            if not triggered and detector.gate_suppressed_count > 0:
                decoy_suppressed_ok += 1
            rows.append(
                {
                    "scenario": name,
                    "gate_action": "SUPPRESSED" if not triggered else f"FALSE_ALARM({len(triggers)})",
                    "incidents_opened": len(triggers),
                    "suppressed_warns": detector.gate_suppressed_count,
                    "expected_root": expected_root,
                    "predicted_root": "NONE" if not triggered else triggers[0].trigger_service,
                    "root_match": not triggered,
                    "mttd_ms": None,
                    "rca_latency_ms": None,
                    "rca_status": "SKIPPED_BY_GATE",
                    "model": "none (0 tokens)",
                    "evidence_grounded": "N/A",
                }
            )
            continue

        outage_total += 1
        if not triggered:
            rows.append(
                {
                    "scenario": name,
                    "gate_action": "MISSED",
                    "incidents_opened": 0,
                    "suppressed_warns": detector.gate_suppressed_count,
                    "expected_root": expected_root,
                    "predicted_root": "NONE",
                    "root_match": False,
                    "mttd_ms": None,
                    "rca_latency_ms": None,
                    "rca_status": "NOT_RUN",
                    "model": "none",
                    "evidence_grounded": "0/0",
                }
            )
            continue

        first_trigger = triggers[0]
        outage_mttds.append(first_trigger.mttd_ms)
        log_slice = select_correlated_slice(fixture_logs)
        valid_ids = {lg.log_id for lg in log_slice}

        rca, rca_status, model_used, rca_latency_ms = analyze_incident(
            incident_id=f"EVAL-{1000 + idx}",
            trigger_service=first_trigger.trigger_service,
            trigger_reason=first_trigger.trigger_reason,
            deploy_shas=detector.get_deploy_shas(),
            logs=log_slice,
            similar_incidents=[],
        )

        rca_latencies.append(rca_latency_ms)
        is_match = rca.root_cause_service.strip() == expected_root
        if is_match:
            root_correct += 1

        grounded = sum(1 for lid in rca.evidence_log_ids if lid in valid_ids)
        evidence_grounded_total += grounded
        evidence_cited_total += len(rca.evidence_log_ids)

        rows.append(
            {
                "scenario": name,
                "gate_action": "OPENED(1)" if dedupe_ok else f"DUPLICATE({len(triggers)})",
                "incidents_opened": len(triggers),
                "suppressed_warns": detector.gate_suppressed_count,
                "expected_root": expected_root,
                "predicted_root": rca.root_cause_service,
                "root_match": is_match,
                "mttd_ms": first_trigger.mttd_ms,
                "rca_latency_ms": rca_latency_ms,
                "rca_status": rca_status,
                "model": model_used,
                "blast_radius": rca.blast_radius,
                "confidence": rca.confidence,
                "evidence_grounded": f"{grounded}/{len(rca.evidence_log_ids)}",
            }
        )

    avg_mttd_ms = round(sum(outage_mttds) / len(outage_mttds), 1) if outage_mttds else 0.0
    false_alarm_suppression_pct = (
        round((decoy_suppressed_ok / decoy_total) * 100.0, 1) if decoy_total else 100.0
    )
    root_cause_accuracy_pct = (
        round((root_correct / outage_total) * 100.0, 1) if outage_total else 0.0
    )
    avg_rca_latency_ms = (
        round(sum(rca_latencies) / len(rca_latencies), 1) if rca_latencies else 0.0
    )
    evidence_grounding_pct = (
        round((evidence_grounded_total / evidence_cited_total) * 100.0, 1)
        if evidence_cited_total
        else 0.0
    )

    summary = {
        "avg_mttd_ms": avg_mttd_ms,
        "false_alarm_suppression_rate_pct": false_alarm_suppression_pct,
        "root_cause_service_accuracy_pct": root_cause_accuracy_pct,
        "avg_rca_latency_ms": avg_rca_latency_ms,
        "evidence_grounding_pct": evidence_grounding_pct,
    }
    return {"scenarios": rows, "summary": summary}


def print_report(report: dict[str, Any]) -> None:
    rows = report["scenarios"]
    summary = report["summary"]

    header = (
        f"{'Scenario':<22} | {'Gate':<11} | {'Expected':<12} | {'Predicted':<12} | "
        f"{'Match':<5} | {'MTTD (ms)':>9} | {'RCA (ms)':>9} | {'Model':<21}"
    )
    sep = "-" * len(header)
    print("\n=== Sentinel AIOps Deterministic Replay Benchmark ===")
    print(sep)
    print(header)
    print(sep)
    for row in rows:
        mttd_str = str(row["mttd_ms"]) if row["mttd_ms"] is not None else "-"
        rca_str = f"{row['rca_latency_ms']:.1f}" if row["rca_latency_ms"] is not None else "-"
        match_str = "PASS" if row["root_match"] else "FAIL"
        print(
            f"{row['scenario']:<22} | {row['gate_action']:<11} | {row['expected_root']:<12} | "
            f"{row['predicted_root']:<12} | {match_str:<5} | {mttd_str:>9} | {rca_str:>9} | "
            f"{row['model']:<21}"
        )
    print(sep)
    print("\nAggregate Metrics:")
    print(f"  Avg MTTD (ms):                   {summary['avg_mttd_ms']} ms")
    print(f"  False-Alarm Suppression Rate:    {summary['false_alarm_suppression_rate_pct']}%")
    print(f"  Root-Cause Service Accuracy:     {summary['root_cause_service_accuracy_pct']}%")
    print(f"  Avg RCA Latency (ms):            {summary['avg_rca_latency_ms']} ms")
    print(f"  Evidence Log ID Grounding:       {summary['evidence_grounding_pct']}%\n")


if __name__ == "__main__":
    results = run_benchmark()
    print_report(results)
    out_path = Path(__file__).resolve().parent / "benchmark_results.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Saved detailed benchmark results to {out_path}")
