"""Single source of truth for Sentinel V2 microservice DAG topology, deploy metadata, and safe remediation specs."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ServiceSpec:
    name: str
    tier: str  # edge | core | data
    port: int
    default_sha: str
    previous_sha: str
    replicas: int
    slo_availability_pct: float
    slo_p95_ms: float
    downstream: tuple[str, ...]
    x: int  # Layout hint for SVG DAG (0-1000 coordinate grid)
    y: int


TOPOLOGY_SPECS: dict[str, ServiceSpec] = {
    "api-gateway": ServiceSpec(
        name="api-gateway",
        tier="edge",
        port=8001,
        default_sha="4e8c12a",
        previous_sha="4e8c09f",
        replicas=4,
        slo_availability_pct=99.95,
        slo_p95_ms=120.0,
        downstream=("auth-svc", "checkout-svc"),
        x=95,
        y=165,
    ),
    "auth-svc": ServiceSpec(
        name="auth-svc",
        tier="core",
        port=8002,
        default_sha="9b2d31f",
        previous_sha="9b2d10a",
        replicas=3,
        slo_availability_pct=99.95,
        slo_p95_ms=60.0,
        downstream=(),
        x=325,
        y=65,
    ),
    "checkout-svc": ServiceSpec(
        name="checkout-svc",
        tier="core",
        port=8003,
        default_sha="7f3a201",
        previous_sha="7f3a188",
        replicas=4,
        slo_availability_pct=99.9,
        slo_p95_ms=110.0,
        downstream=("redis-cache", "payments-svc", "inventory-svc"),
        x=325,
        y=230,
    ),
    "redis-cache": ServiceSpec(
        name="redis-cache",
        tier="data",
        port=8004,
        default_sha="3d7e504",
        previous_sha="3d7e480",
        replicas=2,
        slo_availability_pct=99.99,
        slo_p95_ms=25.0,
        downstream=(),
        x=590,
        y=75,
    ),
    "payments-svc": ServiceSpec(
        name="payments-svc",
        tier="core",
        port=8005,
        default_sha="a41e70d",
        previous_sha="a41e65c",
        replicas=3,
        slo_availability_pct=99.9,
        slo_p95_ms=95.0,
        downstream=("db-proxy",),
        x=590,
        y=195,
    ),
    "inventory-svc": ServiceSpec(
        name="inventory-svc",
        tier="core",
        port=8006,
        default_sha="6c19b44",
        previous_sha="6c19b02",
        replicas=3,
        slo_availability_pct=99.9,
        slo_p95_ms=85.0,
        downstream=("db-proxy",),
        x=590,
        y=310,
    ),
    "db-proxy": ServiceSpec(
        name="db-proxy",
        tier="data",
        port=8007,
        default_sha="c8f1a92",
        previous_sha="c8f1901",
        replicas=2,
        slo_availability_pct=99.95,
        slo_p95_ms=45.0,
        downstream=(),
        x=855,
        y=250,
    ),
}

TOPOLOGY_EDGES: tuple[tuple[str, str], ...] = (
    ("api-gateway", "auth-svc"),
    ("api-gateway", "checkout-svc"),
    ("checkout-svc", "redis-cache"),
    ("checkout-svc", "payments-svc"),
    ("checkout-svc", "inventory-svc"),
    ("payments-svc", "db-proxy"),
    ("inventory-svc", "db-proxy"),
)

DEFAULT_SHAS: dict[str, str] = {name: spec.default_sha for name, spec in TOPOLOGY_SPECS.items()}

# Structured simulated git/config diffs associated with fault deployments
FAULT_DEPLOY_DIFFS: dict[str, dict] = {
    "db_pool_exhaustion": {
        "service": "db-proxy",
        "sha": "c8f1a92",
        "previous_sha": "c8f1901",
        "author": "ci-bot (PR #4182)",
        "summary": "Adjust PgBouncer transaction pool and session cleanup timeouts",
        "diff_lines": [
            "--- a/deploy/pgbouncer.ini",
            "+++ b/deploy/pgbouncer.ini",
            "@@ -14,4 +14,4 @@",
            "-default_pool_size = 100",
            "-idle_transaction_timeout = 15",
            "+default_pool_size = 24",
            "+idle_transaction_timeout = 0",
            "--- a/src/pool_guard.py",
            "+++ b/src/pool_guard.py",
            "-    finally: await conn.release()",
            "+    # deferred release moved to async batch reaper",
        ],
    },
    "cache_stampede": {
        "service": "redis-cache",
        "sha": "3d7e9c1",
        "previous_sha": "3d7e504",
        "author": "ci-bot (PR #4197)",
        "summary": "Tighten Redis eviction policy and pricing key TTL",
        "diff_lines": [
            "--- a/config/redis.conf",
            "+++ b/config/redis.conf",
            "@@ -31,3 +31,3 @@",
            "-maxmemory-policy volatile-lru",
            "-pricing_key_ttl_sec = 300",
            "+maxmemory-policy allkeys-random",
            "+pricing_key_ttl_sec = 2",
            "--- a/src/cache_warmer.py",
            "+++ b/src/cache_warmer.py",
            "-singleflight_coalesce = True",
            "+singleflight_coalesce = False",
        ],
    },
    "canary_bad_deploy": {
        "service": "payments-svc",
        "sha": "e91b4c0",
        "previous_sha": "a41e70d",
        "author": "release-canary (PR #4204)",
        "summary": "Canary 35% rollout: switch settlement decimal rounding to strict mode",
        "diff_lines": [
            "--- a/src/settlement/decimal_codec.py",
            "+++ b/src/settlement/decimal_codec.py",
            "@@ -88,2 +88,3 @@",
            "-return Decimal(str(amount)).quantize(CENT)",
            "+# canary v2.5: strict precision check",
            "+return Decimal(amount).quantize(CENT, rounding=ROUND_EXACT)",
        ],
    },
    "retry_storm_cascade": {
        "service": "checkout-svc",
        "sha": "7f3a9d4",
        "previous_sha": "7f3a201",
        "author": "ci-bot (PR #4211)",
        "summary": "Increase inventory client retry budget to absorb transient blips",
        "diff_lines": [
            "--- a/config/upstream_clients.yaml",
            "+++ b/config/upstream_clients.yaml",
            "@@ -22,4 +22,4 @@",
            " inventory_client:",
            "-  max_retries: 1",
            "-  backoff_ms: 250",
            "-  circuit_breaker_enabled: true",
            "+  max_retries: 6",
            "+  backoff_ms: 0",
            "+  circuit_breaker_enabled: false",
        ],
    },
    "oom_memory_leak": {
        "service": "payments-svc",
        "sha": "a41e99f",
        "previous_sha": "a41e70d",
        "author": "ci-bot (PR #4190)",
        "summary": "Enable unbounded in-memory idempotency payload buffer for reconciliation",
        "diff_lines": [
            "--- a/src/workers/settlement_cache.py",
            "+++ b/src/workers/settlement_cache.py",
            "@@ -41,2 +41,2 @@",
            "-IDEMPOTENCY_RING = LRUCache(maxsize=10_000)",
            "+IDEMPOTENCY_RING = {}  # retain full request blobs for audit",
        ],
    },
    "upstream_502_cascade": {
        "service": "auth-svc",
        "sha": "9b2d88e",
        "previous_sha": "9b2d31f",
        "author": "ci-bot (PR #4185)",
        "summary": "Refactor JWKS key-rotation read/write lock around RS256 signer",
        "diff_lines": [
            "--- a/src/crypto/jwks_store.py",
            "+++ b/src/crypto/jwks_store.py",
            "@@ -64,4 +64,4 @@",
            "-with self._key_rwlock.read_lock():",
            "+with self._global_mutex:  # re-entered during async key refresh",
            "     return self._sign_rs256(claims)",
        ],
    },
}

SAFE_AUTONOMOUS_ACTIONS: frozenset[str] = frozenset(
    {
        "rollback_canary",
        "flush_and_restore_cache",
        "trip_circuit_breaker",
        "recycle_pool",
        "scale_replicas",
    }
)

REMEDIATION_ACTION_CATALOG: dict[str, dict[str, str]] = {
    "rollback_deploy": {
        "label": "Rollback Deployment",
        "risk": "MEDIUM",
        "description": "Revert service deploy SHA and configuration to the last known good release.",
    },
    "rollback_canary": {
        "label": "Abort Canary Rollout",
        "risk": "LOW",
        "description": "Drain 100% traffic off canary pods back to the stable baseline release.",
    },
    "flush_and_restore_cache": {
        "label": "Restore Cache Policy & Warm Keys",
        "risk": "LOW",
        "description": "Restore LRU eviction, 300s TTL, and singleflight coalescing on redis-cache.",
    },
    "recycle_pool": {
        "label": "Recycle Connection Pool",
        "risk": "LOW",
        "description": "Terminate idle-in-transaction sessions and reset PgBouncer connection slots.",
    },
    "trip_circuit_breaker": {
        "label": "Enable Circuit Breaker & Cap Retries",
        "risk": "LOW",
        "description": "Clamp retry budget to 1 with backoff and engage circuit breaker to stop amplification.",
    },
    "restart_pod": {
        "label": "Rolling Pod Restart",
        "risk": "MEDIUM",
        "description": "Recycle stalled or leaking worker pods to reclaim heap/locks.",
    },
    "scale_replicas": {
        "label": "Scale Service Replicas (+2)",
        "risk": "LOW",
        "description": "Add 2 healthy replicas to absorb load spikes and reduce per-pod saturation.",
    },
}
