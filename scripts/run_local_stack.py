"""Local multi-service runner mirroring compose.yaml (V2 7-service DAG + backend)."""

import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
SIM_DIR = ROOT / "services" / "sim_service"
PYTHON = sys.executable


def wait_healthy(url: str, name: str, timeout_s: float = 20.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    print(f"[local-stack] {name} is healthy ({url})", flush=True)
                    return
        except Exception:
            pass
        time.sleep(0.4)
    raise RuntimeError(f"Timed out waiting for {name} health at {url}")


def main() -> None:
    base_env = os.environ.copy()
    base_env["PYTHONPATH"] = str(ROOT)
    base_env["PYTHONUNBUFFERED"] = "1"

    procs: list[tuple[str, subprocess.Popen]] = []

    def shutdown(*_args: object) -> None:
        print("[local-stack] Shutting down all services...", flush=True)
        for _name, proc in reversed(procs):
            if proc.poll() is None:
                proc.terminate()
        for _name, proc in reversed(procs):
            try:
                proc.wait(timeout=4)
            except Exception:
                proc.kill()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        # 1. Backend Control Plane (:8000)
        backend_env = base_env.copy()
        backend_env.update(
            {
                "API_GATEWAY_URL": "http://127.0.0.1:8001",
                "AUTH_SVC_URL": "http://127.0.0.1:8002",
                "CHECKOUT_SVC_URL": "http://127.0.0.1:8003",
                "REDIS_CACHE_URL": "http://127.0.0.1:8004",
                "PAYMENTS_SVC_URL": "http://127.0.0.1:8005",
                "INVENTORY_SVC_URL": "http://127.0.0.1:8006",
                "DB_PROXY_URL": "http://127.0.0.1:8007",
                "CLUSTER_NAME": base_env.get("CLUSTER_NAME", "prod-ap-south-1"),
            }
        )
        p_backend = subprocess.Popen(
            [PYTHON, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8000"],
            cwd=str(ROOT),
            env=backend_env,
        )
        procs.append(("backend", p_backend))
        wait_healthy("http://127.0.0.1:8000/api/health", "backend")

        fleet = [
            ("db-proxy", 8007, "c8f1a92", "c8f1901", 2, {}),
            ("redis-cache", 8004, "3d7e504", "3d7e480", 2, {}),
            ("payments-svc", 8005, "a41e70d", "a41e65c", 3, {"DB_PROXY_URL": "http://127.0.0.1:8007"}),
            ("inventory-svc", 8006, "6c19b44", "6c19b02", 3, {"DB_PROXY_URL": "http://127.0.0.1:8007"}),
            (
                "checkout-svc",
                8003,
                "7f3a201",
                "7f3a188",
                4,
                {
                    "REDIS_CACHE_URL": "http://127.0.0.1:8004",
                    "PAYMENTS_SVC_URL": "http://127.0.0.1:8005",
                    "INVENTORY_SVC_URL": "http://127.0.0.1:8006",
                },
            ),
            ("auth-svc", 8002, "9b2d31f", "9b2d10a", 3, {}),
            (
                "api-gateway",
                8001,
                "4e8c12a",
                "4e8c09f",
                4,
                {
                    "AUTH_SVC_URL": "http://127.0.0.1:8002",
                    "CHECKOUT_SVC_URL": "http://127.0.0.1:8003",
                },
            ),
        ]

        for name, port, sha, prev_sha, replicas, extra in fleet:
            svc_env = base_env.copy()
            svc_env.update(
                {
                    "SERVICE_NAME": name,
                    "SERVICE_PORT": str(port),
                    "BACKEND_INGEST_URL": "http://127.0.0.1:8000/api/logs/ingest",
                    "DEPLOY_SHA": sha,
                    "PREVIOUS_DEPLOY_SHA": prev_sha,
                    "DEFAULT_REPLICAS": str(replicas),
                    "EMIT_INTERVAL_SEC": "1.3",
                    **extra,
                }
            )
            p = subprocess.Popen(
                [PYTHON, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
                cwd=str(SIM_DIR),
                env=svc_env,
            )
            procs.append((name, p))
            wait_healthy(f"http://127.0.0.1:{port}/health", name)

        print("[local-stack] All 8 V2 services running and healthy.", flush=True)
        while True:
            for name, proc in procs:
                code = proc.poll()
                if code is not None:
                    raise RuntimeError(f"Service {name} exited unexpectedly with code {code}")
            time.sleep(1.0)
    except KeyboardInterrupt:
        shutdown()
    except Exception as exc:
        print(f"[local-stack] ERROR: {exc}", file=sys.stderr, flush=True)
        shutdown()


if __name__ == "__main__":
    main()
