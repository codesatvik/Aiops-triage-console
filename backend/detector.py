from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import math
import time
from typing import Optional

from backend.config import (
    ERROR_RATE_THRESHOLD,
    INCIDENT_COOLDOWN_SECONDS,
    MIN_LOGS_FOR_TRIGGER,
    P95_ZSCORE_THRESHOLD,
    SERVICE_NAMES,
    WINDOW_SECONDS,
)
from backend.models import (
    LogEntry,
    ServiceMetrics,
    TopologyEdgeMetric,
    TopologyNodeMetric,
    TopologySnapshot,
)
from backend.topology import DEFAULT_SHAS, TOPOLOGY_EDGES, TOPOLOGY_SPECS


def parse_timestamp_sec(ts_str: str) -> float:
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return time.time()


def compute_p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil(0.95 * len(ordered)) - 1))
    return ordered[idx]


@dataclass
class DetectionTrigger:
    trigger_service: str
    trigger_reason: str
    mttd_ms: int
    detected_at_sec: float
    error_rate_pct: float
    p95_ms: float
    z_score: float


class _ServiceWindowState:
    def __init__(self, name: str, default_sha: str, replicas: int = 2) -> None:
        self.name = name
        self.window: deque[tuple[float, LogEntry]] = deque()
        self.sparkline: deque[float] = deque(maxlen=24)
        # Healthy latency priors so detection works immediately on startup
        self.baseline_mean: float = 28.0 if name in ("api-gateway", "checkout-svc") else 20.0
        self.baseline_var: float = 81.0  # std = 9.0ms
        self.deploy_sha: str = default_sha
        self.canary_sha: str = ""
        self.canary_pct: int = 0
        self.replicas: int = replicas
        self.circuit_breaker_open: bool = False
        self.last_cpu: float = 20.0
        self.last_mem: float = 40.0
        self.first_anomalous_ts: Optional[float] = None


class AnomalyDetector:
    """Deterministic sliding-window anomaly gate + live DAG telemetry aggregator. Zero LLM calls."""

    def __init__(
        self,
        window_seconds: float = WINDOW_SECONDS,
        error_rate_threshold: float = ERROR_RATE_THRESHOLD,
        min_logs_for_trigger: int = MIN_LOGS_FOR_TRIGGER,
        p95_zscore_threshold: float = P95_ZSCORE_THRESHOLD,
        cooldown_seconds: float = INCIDENT_COOLDOWN_SECONDS,
    ) -> None:
        self.window_seconds = window_seconds
        self.error_rate_threshold = error_rate_threshold
        self.min_logs_for_trigger = min_logs_for_trigger
        self.p95_zscore_threshold = p95_zscore_threshold
        self.cooldown_seconds = cooldown_seconds

        self.services: dict[str, _ServiceWindowState] = {
            svc: _ServiceWindowState(
                svc,
                DEFAULT_SHAS.get(svc, "0000000"),
                replicas=TOPOLOGY_SPECS[svc].replicas if svc in TOPOLOGY_SPECS else 2,
            )
            for svc in SERVICE_NAMES
        }
        self.gate_suppressed_count: int = 0
        self.active_incident_open: bool = False
        self.last_incident_opened_ts: float = 0.0

    def _get_service(self, name: str) -> _ServiceWindowState:
        if name not in self.services:
            self.services[name] = _ServiceWindowState(name, "0000000")
        return self.services[name]

    def _evict(self, st: _ServiceWindowState, now_ts: float) -> None:
        cutoff = now_ts - self.window_seconds
        while st.window and st.window[0][0] < cutoff:
            st.window.popleft()

    def _is_error_log(self, log: LogEntry) -> bool:
        return log.level == "ERROR" or log.http_status >= 500

    def _is_anomalous_log(self, log: LogEntry) -> bool:
        return self._is_error_log(log) or log.latency_ms >= 180.0 or log.mem_pct >= 92.0

    def sync_runtime_metadata(
        self,
        service: str,
        *,
        deploy_sha: Optional[str] = None,
        canary_sha: Optional[str] = None,
        canary_pct: Optional[int] = None,
        replicas: Optional[int] = None,
        circuit_breaker_open: Optional[bool] = None,
    ) -> None:
        st = self._get_service(service)
        if deploy_sha is not None:
            st.deploy_sha = deploy_sha
        if canary_sha is not None:
            st.canary_sha = "" if canary_sha == "none" else canary_sha
        if canary_pct is not None:
            st.canary_pct = canary_pct
        if replicas is not None:
            st.replicas = replicas
        if circuit_breaker_open is not None:
            st.circuit_breaker_open = circuit_breaker_open

    def ingest(
        self, log: LogEntry, now_ts: Optional[float] = None
    ) -> Optional[DetectionTrigger]:
        ts = now_ts if now_ts is not None else parse_timestamp_sec(log.timestamp)
        st = self._get_service(log.service)
        st.window.append((ts, log))
        self._evict(st, ts)

        if log.is_canary:
            st.canary_sha = log.deploy_sha
            if st.canary_pct == 0:
                st.canary_pct = 35
        else:
            st.deploy_sha = log.deploy_sha

        st.last_cpu = log.cpu_pct
        st.last_mem = log.mem_pct
        st.sparkline.append(round(log.latency_ms, 1))

        # Update rolling healthy baseline only on healthy INFO / 2xx traffic
        if log.level == "INFO" and log.http_status < 400 and log.latency_ms < 140.0:
            alpha = 0.05
            diff = log.latency_ms - st.baseline_mean
            st.baseline_mean += alpha * diff
            st.baseline_var = max(
                20.0, (1.0 - alpha) * (st.baseline_var + alpha * diff * diff)
            )

        # Track first anomalous log timestamp in active window for accurate MTTD
        if self._is_anomalous_log(log):
            if st.first_anomalous_ts is None:
                st.first_anomalous_ts = ts
        else:
            if not any(self._is_anomalous_log(entry) for _, entry in st.window):
                st.first_anomalous_ts = None

        total = len(st.window)
        error_count = sum(1 for _, entry in st.window if self._is_error_log(entry))
        error_rate = error_count / total if total else 0.0
        latencies = [entry.latency_ms for _, entry in st.window]
        p95_ms = compute_p95(latencies)
        baseline_std = max(math.sqrt(st.baseline_var), 6.0)
        z_score = (p95_ms - st.baseline_mean) / baseline_std

        err_breach = (
            total >= self.min_logs_for_trigger
            and error_rate > self.error_rate_threshold
            and error_count >= 2
        )
        lat_breach = (
            total >= self.min_logs_for_trigger
            and z_score > self.p95_zscore_threshold
            and p95_ms >= 180.0
        )

        if not (err_breach or lat_breach):
            # Benign WARN burst stayed below hard thresholds -> Gate suppresses noise (0 LLM calls)
            if log.level == "WARN" and log.http_status < 500:
                self.gate_suppressed_count += 1
            return None

        # Deduplication & cooldown guard: 1 incident per ongoing outage wave
        if self.active_incident_open:
            return None
        if (
            self.last_incident_opened_ts > 0
            and (ts - self.last_incident_opened_ts) < self.cooldown_seconds
        ):
            return None

        self.active_incident_open = True
        self.last_incident_opened_ts = ts
        first_ts = st.first_anomalous_ts if st.first_anomalous_ts is not None else ts
        mttd_ms = max(1, int((ts - first_ts) * 1000))

        reasons: list[str] = []
        if err_breach:
            reasons.append(f"error_rate={error_rate * 100:.1f}% ({error_count}/{total} logs)")
        if lat_breach:
            reasons.append(f"p95={p95_ms:.0f}ms (z={z_score:.1f})")
        trigger_reason = " AND ".join(reasons)

        return DetectionTrigger(
            trigger_service=log.service,
            trigger_reason=trigger_reason,
            mttd_ms=mttd_ms,
            detected_at_sec=ts,
            error_rate_pct=round(error_rate * 100.0, 1),
            p95_ms=round(p95_ms, 1),
            z_score=round(z_score, 2),
        )

    def mark_incident_closed(self) -> None:
        self.active_incident_open = False
        self.last_incident_opened_ts = 0.0
        for st in self.services.values():
            st.first_anomalous_ts = None

    def reset_for_recovery(self, clear_windows: bool = True) -> None:
        self.last_incident_opened_ts = 0.0
        for name, st in self.services.items():
            st.first_anomalous_ts = None
            st.canary_sha = ""
            st.canary_pct = 0
            st.circuit_breaker_open = False
            if name in TOPOLOGY_SPECS:
                st.deploy_sha = TOPOLOGY_SPECS[name].default_sha
                st.replicas = TOPOLOGY_SPECS[name].replicas
            if clear_windows:
                st.window.clear()

    def get_deploy_shas(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for name, st in self.services.items():
            if st.canary_sha and st.canary_pct > 0:
                out[name] = f"{st.deploy_sha} (canary:{st.canary_sha}@{st.canary_pct}%)"
            else:
                out[name] = st.deploy_sha
        return out

    def _compute_service_metric(
        self, name: str, now_ts: float
    ) -> ServiceMetrics:
        st = self._get_service(name)
        self._evict(st, now_ts)
        total = len(st.window)
        error_count = sum(1 for _, entry in st.window if self._is_error_log(entry))
        warn_count = sum(1 for _, entry in st.window if entry.level == "WARN")
        error_rate_pct = (error_count / total * 100.0) if total else 0.0
        latencies = [entry.latency_ms for _, entry in st.window]
        p95_ms = compute_p95(latencies)
        baseline_std = max(math.sqrt(st.baseline_var), 6.0)
        z_score = (p95_ms - st.baseline_mean) / baseline_std if total else 0.0
        rps = round(total / max(1.0, self.window_seconds), 2)

        if (
            (
                total >= self.min_logs_for_trigger
                and error_rate_pct > self.error_rate_threshold * 100
                and error_count >= 2
            )
            or st.last_mem >= 95.0
            or (
                total >= self.min_logs_for_trigger
                and z_score > self.p95_zscore_threshold
                and p95_ms >= 260.0
            )
        ):
            status = "CRITICAL"
        elif (
            error_count >= 1
            or (z_score > 2.2 and p95_ms >= 110.0)
            or st.last_mem >= 80.0
            or (name == "redis-cache" and warn_count >= 3)
        ):
            status = "DEGRADED"
        else:
            status = "HEALTHY"

        spec = TOPOLOGY_SPECS.get(name)
        return ServiceMetrics(
            service=name,
            tier=spec.tier if spec else "core",
            status=status,
            p95_ms=round(p95_ms, 1),
            error_rate_pct=round(error_rate_pct, 1),
            rps=rps,
            mem_pct=round(st.last_mem, 1),
            cpu_pct=round(st.last_cpu, 1),
            deploy_sha=st.deploy_sha,
            canary_sha=st.canary_sha,
            canary_pct=st.canary_pct,
            replicas=st.replicas,
            circuit_breaker_open=st.circuit_breaker_open,
            log_count_30s=total,
            z_score=round(z_score, 2),
            sparkline=list(st.sparkline),
        )

    def get_service_metrics(self, now_ts: Optional[float] = None) -> list[ServiceMetrics]:
        ts = now_ts if now_ts is not None else time.time()
        return [self._compute_service_metric(name, ts) for name in SERVICE_NAMES]

    def get_topology_snapshot(self, now_ts: Optional[float] = None) -> TopologySnapshot:
        ts = now_ts if now_ts is not None else time.time()
        metrics_by_svc = {m.service: m for m in self.get_service_metrics(ts)}

        nodes: list[TopologyNodeMetric] = []
        for name in SERVICE_NAMES:
            m = metrics_by_svc[name]
            spec = TOPOLOGY_SPECS[name]
            nodes.append(
                TopologyNodeMetric(
                    service=name,
                    tier=spec.tier,
                    x=spec.x,
                    y=spec.y,
                    status=m.status,
                    p95_ms=m.p95_ms,
                    error_rate_pct=m.error_rate_pct,
                    rps=m.rps,
                    mem_pct=m.mem_pct,
                    cpu_pct=m.cpu_pct,
                    deploy_sha=m.deploy_sha,
                    canary_sha=m.canary_sha,
                    canary_pct=m.canary_pct,
                    replicas=m.replicas,
                    circuit_breaker_open=m.circuit_breaker_open,
                )
            )

        edges: list[TopologyEdgeMetric] = []
        for src, dst in TOPOLOGY_EDGES:
            dst_st = self._get_service(dst)
            self._evict(dst_st, ts)
            dst_logs = [entry for _, entry in dst_st.window]
            if dst_logs:
                err_cnt = sum(1 for lg in dst_logs if self._is_error_log(lg))
                err_pct = round(err_cnt / len(dst_logs) * 100.0, 1)
                avg_lat = round(sum(lg.latency_ms for lg in dst_logs) / len(dst_logs), 1)
                rps = round(len(dst_logs) / max(1.0, self.window_seconds), 2)
            else:
                err_pct = 0.0
                avg_lat = 0.0
                rps = 0.0

            src_status = metrics_by_svc[src].status
            dst_status = metrics_by_svc[dst].status
            if dst_status == "CRITICAL" or (src_status == "CRITICAL" and err_pct > 15.0):
                e_status = "CRITICAL"
            elif dst_status == "DEGRADED" or err_pct > 0.0 or avg_lat > 140.0:
                e_status = "DEGRADED"
            else:
                e_status = "HEALTHY"

            edges.append(
                TopologyEdgeMetric(
                    source=src,
                    target=dst,
                    rps=rps,
                    avg_latency_ms=avg_lat,
                    error_rate_pct=err_pct,
                    status=e_status,
                )
            )

        return TopologySnapshot(nodes=nodes, edges=edges)
