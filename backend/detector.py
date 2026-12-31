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
from backend.models import LogEntry, ServiceMetrics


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
    def __init__(self, name: str, default_sha: str) -> None:
        self.name = name
        self.window: deque[tuple[float, LogEntry]] = deque()
        self.sparkline: deque[float] = deque(maxlen=20)
        # Healthy latency priors so detection works immediately on startup without cold-start blindness
        self.baseline_mean: float = 22.0
        self.baseline_var: float = 64.0  # std = 8.0ms
        self.deploy_sha: str = default_sha
        self.last_cpu: float = 20.0
        self.last_mem: float = 40.0
        self.first_anomalous_ts: Optional[float] = None


DEFAULT_SHAS = {
    "auth-svc": "9b2d31f",
    "payments-svc": "a41e70d",
    "db-proxy": "c8f1a92",
}


class AnomalyDetector:
    """Deterministic sliding-window anomaly gate. Zero LLM calls."""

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
            svc: _ServiceWindowState(svc, DEFAULT_SHAS.get(svc, "0000000"))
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
        return self._is_error_log(log) or log.latency_ms >= 150.0 or log.mem_pct >= 92.0

    def ingest(
        self, log: LogEntry, now_ts: Optional[float] = None
    ) -> Optional[DetectionTrigger]:
        ts = now_ts if now_ts is not None else parse_timestamp_sec(log.timestamp)
        st = self._get_service(log.service)
        st.window.append((ts, log))
        self._evict(st, ts)

        st.deploy_sha = log.deploy_sha
        st.last_cpu = log.cpu_pct
        st.last_mem = log.mem_pct
        st.sparkline.append(round(log.latency_ms, 1))

        # Update rolling healthy baseline only on healthy INFO / 2xx traffic
        if log.level == "INFO" and log.http_status < 400 and log.latency_ms < 120.0:
            alpha = 0.05
            diff = log.latency_ms - st.baseline_mean
            st.baseline_mean += alpha * diff
            st.baseline_var = max(16.0, (1.0 - alpha) * (st.baseline_var + alpha * diff * diff))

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
        baseline_std = max(math.sqrt(st.baseline_var), 5.0)
        z_score = (p95_ms - st.baseline_mean) / baseline_std

        err_breach = (
            total >= self.min_logs_for_trigger
            and error_rate > self.error_rate_threshold
            and error_count >= 2
        )
        lat_breach = (
            total >= self.min_logs_for_trigger
            and z_score > self.p95_zscore_threshold
            and p95_ms >= 120.0
        )

        if not (err_breach or lat_breach):
            # Benign WARN burst stayed below hard thresholds -> Gate suppresses noise (0 LLM calls)
            if log.level == "WARN" and log.http_status < 500:
                self.gate_suppressed_count += 1
            return None

        # Deduplication & cooldown guard: 1 incident per ongoing outage wave
        if self.active_incident_open:
            return None
        if self.last_incident_opened_ts > 0 and (ts - self.last_incident_opened_ts) < self.cooldown_seconds:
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
        for st in self.services.values():
            st.first_anomalous_ts = None
            if clear_windows:
                st.window.clear()

    def get_deploy_shas(self) -> dict[str, str]:
        return {name: st.deploy_sha for name, st in self.services.items()}

    def get_service_metrics(self, now_ts: Optional[float] = None) -> list[ServiceMetrics]:
        ts = now_ts if now_ts is not None else time.time()
        results: list[ServiceMetrics] = []
        for name in SERVICE_NAMES:
            st = self._get_service(name)
            self._evict(st, ts)
            total = len(st.window)
            error_count = sum(1 for _, entry in st.window if self._is_error_log(entry))
            error_rate_pct = (error_count / total * 100.0) if total else 0.0
            latencies = [entry.latency_ms for _, entry in st.window]
            p95_ms = compute_p95(latencies)
            baseline_std = max(math.sqrt(st.baseline_var), 5.0)
            z_score = (p95_ms - st.baseline_mean) / baseline_std if total else 0.0

            if (
                (total >= self.min_logs_for_trigger and error_rate_pct > self.error_rate_threshold * 100 and error_count >= 2)
                or st.last_mem >= 95.0
                or (total >= self.min_logs_for_trigger and z_score > self.p95_zscore_threshold and p95_ms >= 250.0)
            ):
                status = "CRITICAL"
            elif (
                error_count >= 1
                or (z_score > 2.2 and p95_ms >= 90.0)
                or st.last_mem >= 80.0
            ):
                status = "DEGRADED"
            else:
                status = "HEALTHY"

            results.append(
                ServiceMetrics(
                    service=name,
                    status=status,
                    p95_ms=round(p95_ms, 1),
                    error_rate_pct=round(error_rate_pct, 1),
                    mem_pct=round(st.last_mem, 1),
                    cpu_pct=round(st.last_cpu, 1),
                    deploy_sha=st.deploy_sha,
                    log_count_30s=total,
                    z_score=round(z_score, 2),
                    sparkline=list(st.sparkline),
                )
            )
        return results
