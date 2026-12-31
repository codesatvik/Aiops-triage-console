import os
from dotenv import load_dotenv

# Host OS environment variables ALWAYS take precedence over local .env files
load_dotenv(override=False)

GEMINI_API_KEY: str = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL: str = os.environ.get("GEMINI_MODEL", "gemini-helium").strip() or "gemini-helium"
GEMINI_FALLBACK_MODEL: str = (
    os.environ.get("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip()
    or "gemini-3.5-flash-lite"
)

# Support MONGODB_URI primary and MONGODB_URL fallback seamlessly
MONGODB_URI: str = (
    os.environ.get("MONGODB_URI") or os.environ.get("MONGODB_URL") or ""
).strip()
MONGODB_DB_NAME: str = (
    os.environ.get("MONGODB_DB_NAME", "aiops_triage").strip() or "aiops_triage"
)

CLUSTER_NAME: str = os.environ.get("CLUSTER_NAME", "prod-ap-south-1").strip() or "prod-ap-south-1"

SERVICE_NAMES: tuple[str, ...] = ("auth-svc", "payments-svc", "db-proxy")

SERVICE_URLS: dict[str, str] = {
    "auth-svc": os.environ.get("AUTH_SVC_URL", "http://auth-svc:8001").rstrip("/"),
    "payments-svc": os.environ.get("PAYMENTS_SVC_URL", "http://payments-svc:8002").rstrip("/"),
    "db-proxy": os.environ.get("DB_PROXY_URL", "http://db-proxy:8003").rstrip("/"),
}

# Deterministic Anomaly Detection thresholds
WINDOW_SECONDS: float = float(os.environ.get("WINDOW_SECONDS", "30.0"))
ERROR_RATE_THRESHOLD: float = float(os.environ.get("ERROR_RATE_THRESHOLD", "0.15"))
MIN_LOGS_FOR_TRIGGER: int = int(os.environ.get("MIN_LOGS_FOR_TRIGGER", "5"))
P95_ZSCORE_THRESHOLD: float = float(os.environ.get("P95_ZSCORE_THRESHOLD", "3.0"))
INCIDENT_COOLDOWN_SECONDS: float = float(os.environ.get("INCIDENT_COOLDOWN_SECONDS", "45.0"))
RING_BUFFER_SIZE: int = int(os.environ.get("RING_BUFFER_SIZE", "500"))
