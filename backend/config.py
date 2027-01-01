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

# Optional tertiary LLM overflow (used ONLY if both Gemini models fail)
GROQ_API_KEY: str = (
    os.environ.get("GROQ_API_KEY") or os.environ.get("GROQAI_API") or ""
).strip()
GROQ_FALLBACK_MODEL: str = (
    os.environ.get("GROQ_FALLBACK_MODEL", "llama-3.3-70b-versatile").strip()
    or "llama-3.3-70b-versatile"
)

# Support MONGODB_URI primary and MONGODB_URL fallback seamlessly
MONGODB_URI: str = (
    os.environ.get("MONGODB_URI") or os.environ.get("MONGODB_URL") or ""
).strip()
MONGODB_DB_NAME: str = (
    os.environ.get("MONGODB_DB_NAME", "aiops_triage").strip() or "aiops_triage"
)

# Optional MongoDB AI / Voyage key (wired cleanly for Part 2 semantic vector memory)
MONGODB_AI_API_KEY: str = (
    os.environ.get("VOYAGE_API_KEY")
    or os.environ.get("MONGODB_AI_API_KEY")
    or os.environ.get("MONGODBAPI")
    or ""
).strip()

CLUSTER_NAME: str = (
    os.environ.get("CLUSTER_NAME", "prod-ap-south-1").strip() or "prod-ap-south-1"
)

SERVICE_NAMES: tuple[str, ...] = (
    "api-gateway",
    "auth-svc",
    "checkout-svc",
    "redis-cache",
    "payments-svc",
    "inventory-svc",
    "db-proxy",
)

SERVICE_URLS: dict[str, str] = {
    "api-gateway": os.environ.get("API_GATEWAY_URL", "http://api-gateway:8001").rstrip("/"),
    "auth-svc": os.environ.get("AUTH_SVC_URL", "http://auth-svc:8002").rstrip("/"),
    "checkout-svc": os.environ.get("CHECKOUT_SVC_URL", "http://checkout-svc:8003").rstrip("/"),
    "redis-cache": os.environ.get("REDIS_CACHE_URL", "http://redis-cache:8004").rstrip("/"),
    "payments-svc": os.environ.get("PAYMENTS_SVC_URL", "http://payments-svc:8005").rstrip("/"),
    "inventory-svc": os.environ.get("INVENTORY_SVC_URL", "http://inventory-svc:8006").rstrip("/"),
    "db-proxy": os.environ.get("DB_PROXY_URL", "http://db-proxy:8007").rstrip("/"),
}

# Deterministic Anomaly Detection thresholds
WINDOW_SECONDS: float = float(os.environ.get("WINDOW_SECONDS", "30.0"))
ERROR_RATE_THRESHOLD: float = float(os.environ.get("ERROR_RATE_THRESHOLD", "0.15"))
MIN_LOGS_FOR_TRIGGER: int = int(os.environ.get("MIN_LOGS_FOR_TRIGGER", "5"))
P95_ZSCORE_THRESHOLD: float = float(os.environ.get("P95_ZSCORE_THRESHOLD", "3.0"))
INCIDENT_COOLDOWN_SECONDS: float = float(os.environ.get("INCIDENT_COOLDOWN_SECONDS", "45.0"))
RING_BUFFER_SIZE: int = int(os.environ.get("RING_BUFFER_SIZE", "2000"))

# Agentic RCA & Closed-Loop Remediation settings
AGENT_MAX_TOOL_TURNS: int = int(os.environ.get("AGENT_MAX_TOOL_TURNS", "4"))
REMEDIATION_VERIFY_SECONDS: float = float(os.environ.get("REMEDIATION_VERIFY_SECONDS", "10.0"))
