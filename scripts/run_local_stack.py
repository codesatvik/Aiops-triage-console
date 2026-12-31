"""Local multi-service runner mirroring compose.yaml for dev/verification without Docker."""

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
                "AUTH_SVC_URL": "http://127.0.0.1:8001",
                "PAYMENTS_SVC_URL": "http://127.0.0.1:8002",
                "DB_PROXY_URL": "http://127.0.0.1:8003",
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

        # 2. db-proxy (:8003)
        db_env = base_env.copy()
        db_env.update(
            {
                "SERVICE_NAME": "db-proxy",
                "SERVICE_PORT": "8003",
                "BACKEND_INGEST_URL": "http://127.0.0.1:8000/api/logs/ingest",
                "DEPLOY_SHA": "c8f1a92",
                "EMIT_INTERVAL_SEC": "1.2",
            }
        )
        p_db = subprocess.Popen(
            [PYTHON, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8003", "--log-level", "warning"],
            cwd=str(SIM_DIR),
            env=db_env,
        )
        procs.append(("db-proxy", p_db))
        wait_healthy("http://127.0.0.1:8003/health", "db-proxy")

        # 3. payments-svc (:8002)
        pay_env = base_env.copy()
        pay_env.update(
            {
                "SERVICE_NAME": "payments-svc",
                "SERVICE_PORT": "8002",
                "BACKEND_INGEST_URL": "http://127.0.0.1:8000/api/logs/ingest",
                "DOWNSTREAM_URL": "http://127.0.0.1:8003",
                "DEPLOY_SHA": "a41e70d",
                "EMIT_INTERVAL_SEC": "1.2",
            }
        )
        p_pay = subprocess.Popen(
            [PYTHON, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8002", "--log-level", "warning"],
            cwd=str(SIM_DIR),
            env=pay_env,
        )
        procs.append(("payments-svc", p_pay))
        wait_healthy("http://127.0.0.1:8002/health", "payments-svc")

        # 4. auth-svc (:8001)
        auth_env = base_env.copy()
        auth_env.update(
            {
                "SERVICE_NAME": "auth-svc",
                "SERVICE_PORT": "8001",
                "BACKEND_INGEST_URL": "http://127.0.0.1:8000/api/logs/ingest",
                "DOWNSTREAM_URL": "http://127.0.0.1:8002",
                "DEPLOY_SHA": "9b2d31f",
                "EMIT_INTERVAL_SEC": "1.1",
            }
        )
        p_auth = subprocess.Popen(
            [PYTHON, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8001", "--log-level", "warning"],
            cwd=str(SIM_DIR),
            env=auth_env,
        )
        procs.append(("auth-svc", p_auth))
        wait_healthy("http://127.0.0.1:8001/health", "auth-svc")

        print("[local-stack] All 4 services running and healthy.", flush=True)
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
