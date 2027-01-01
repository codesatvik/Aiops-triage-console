# Sentinel AIOps v2.0 — Agentic Incident & Log Triage Console

> **"Mini Datadog + Agentic AI On-Call SRE"** — A closed-loop AIOps observability, root-cause investigation, and remediation platform combining a **7-service fan-out microservice DAG**, **7 realistic & deceptive chaos scenarios** (plus a Custom Fault Composer), a **zero-LLM deterministic sliding-window anomaly gate**, a **multi-step tool-calling Gemini RCA agent** via the `google-genai` Interactions API, **executable remediation with post-action SLO verification**, MongoDB Atlas incident memory, and a matte-obsidian SRE Command Console.

---

## What's New in v2.0

- **7-Service Fan-Out Microservice DAG & Canary Deploys (`/services/sim_service`):** Upgraded from a 3-node linear chain to a single lean Python image running 7 interconnected containers (`api-gateway` → `auth-svc`, `checkout-svc` → `redis-cache`, `payments-svc`, `inventory-svc` → shared `db-proxy`) with true 8-span distributed traces (`trace_id`, `span_id`, `parent_span_id`, `pod_name`, `is_canary`, `retries`), live `/diagnostics` probes, and realistic git/config deploy diffs.
- **Multi-Step Agentic Tool-Calling RCA (`/backend/agent_tools.py`, `/backend/rca_agent.py`):** Replaced single-shot log dumps with an observable multi-turn `google-genai` **Interactions API** agent (`previous_interaction_id`) equipped with 5 read-only SRE tools (`inspect_trace`, `probe_service_runtime`, `get_deploy_diff`, `query_logs`, `search_incident_memory`). Every tool call streams live into the console over SSE before a final Pydantic v2 schema-enforced synthesis (`IncidentRCA`) produces ranked **Confirmed vs. Ruled-Out Hypotheses**, deploy diffs, verbatim evidence log/trace IDs, and executable mitigations.
- **Closed-Loop Executable Remediation & Post-Action Verification (`/backend/remediator.py`):** Mitigation runbook steps execute real state-changing actions against live microservice containers (`rollback_deploy`, `rollback_canary`, `flush_and_restore_cache`, `recycle_pool`, `trip_circuit_breaker`, `restart_pod`, `scale_replicas`) with inline **Dry-Run Diff Previews**, **Autonomy Modes** (`MANUAL` / `APPROVE_TO_RUN` / `AUTO_SAFE`), an automatic **10-second SLO verification loop**, before/after metric recovery cards, and measured **MTTR**.
- **High-Density SRE Console V2 (`/frontend`):** Strict matte-obsidian aesthetic (`#0B0E11` / `#12161C` / `#1E242D`, `Inter` + `JetBrains Mono` `tabular-nums`, zero gradients/slop) featuring an **Interactive Live SVG Service Dependency DAG**, **Distributed Trace Waterfall Drawer**, **Structured Log Query Bar & 24-Bucket Volume Histogram**, **Topology & Traces** runtime probe tab, **Interactive Telemetry Follow-Up Queries**, and keyboard-first shortcuts (`/`, `t`, `a`, `p`, `Esc`).
- **Deceptive & Amplification Chaos Scenarios + Adversarial 7-Scenario Benchmark (`/eval/replay_benchmark.py`):** Added realistic non-giveaway outages—**Cache Stampede** (Redis TTL drop masquerading as `db-proxy` 503s), **Bad Canary 35%** (canary-only HTTP 500s while stable pods stay 200 OK), and **Retry Storm Amplification** (6x unthrottled retries melting `inventory-svc` + `db-proxy`)—achieving **100.0% root-cause accuracy (6/6 outages)**, **100.0% false-alarm suppression**, and **100.0% evidence grounding (26/26 log IDs)**.

---

## Live Console v2.0 Screenshots

### 1. Operational 7-Service DAG & Noisy WARN Decoy Suppression (0 LLM Tokens)
All 7 services remain `HEALTHY` inside the live SVG DAG while the deterministic sliding-window gate blocks benign `WARN` bursts (`SUPPRESSED: 105`, zero Gemini calls).
![Sentinel AIOps v2 Operational 7-Service DAG and Noise Suppression](docs/screenshots/v2-console-operational-dag.png)

### 2. Active SEV-1 Deceptive `cache_stampede` — Live Blast Radius DAG & Multi-Step Agentic RCA
Even though `db-proxy` trips the deterministic gate with 100% HTTP 503s, the Gemini agent calls `inspect_trace`, `probe_service_runtime`, and `get_deploy_diff` to isolate **`redis-cache` (`#3d7e9c1`)** as `ROOT CAUSE` and rule out `db-proxy`.
![Sentinel AIOps v2 Active SEV-1 Agentic Tool-Calling RCA](docs/screenshots/v2-sev1-agentic-rca.png)

### 3. Distributed Trace Waterfall Drawer (8-Span Cross-Service Propagation)
Clicking any `trace_id` opens a Jaeger/Datadog-style waterfall showing exact span timings across all 7 services, HTTP status bars, and correlated span log payloads with `Locate in Tail`.
![Sentinel AIOps v2 Distributed Trace Waterfall Drawer](docs/screenshots/v2-trace-waterfall-drawer.png)

### 4. Topology & Traces Tab — Full 7-Service DAG, Live `/diagnostics` Probe & Deploy Diff
Clicking any node on the full dependency DAG probes live container diagnostics (`hit_rate_pct`, `evictions_per_sec`, `pricing_key_ttl_sec`, PgBouncer pools, retry budgets) alongside syntax-highlighted deploy diffs and recent distributed traces.
![Sentinel AIOps v2 Topology and Runtime Probe View](docs/screenshots/v2-topology-runtime-probe.png)

### 5. Closed-Loop Remediation — Verified SLO Recovery & Measured MTTR
Executing `rollback_deploy` (`#3d7e9c1 → #3d7e504`) directly against `redis-cache` triggers an automatic post-action verification window confirming `0.0%` error rate and normalized `p95` across all 6 impacted services.
![Sentinel AIOps v2 Closed-Loop Verified Remediation and MTTR](docs/screenshots/v2-closed-loop-remediation.png)

---

## System Architecture

```mermaid
flowchart LR
    subgraph Fleet["7-Service Simulated Microservice DAG"]
        GW["api-gateway (:8001)"]
        AUTH["auth-svc (:8002)"]
        CHK["checkout-svc (:8003)"]
        RDS["redis-cache (:8004)"]
        PAY["payments-svc (:8005)"]
        INV["inventory-svc (:8006)"]
        DBP["db-proxy (:8007)"]
        GW --> AUTH
        GW --> CHK
        CHK --> RDS
        CHK --> PAY
        CHK --> INV
        PAY --> DBP
        INV --> DBP
    end

    subgraph ControlPlane["FastAPI Control Plane (:8000)"]
        ING["POST /api/logs/ingest"]
        RING["Ring Buffer (2000 logs + spans)"]
        GATE["Deterministic Anomaly Gate (30s Window, 0 LLM)"]
        TOOLS["SRE Diagnostic Tools (trace, runtime, diff, logs)"]
        RCA["Multi-Step Agentic RCA Engine"]
        REM["Closed-Loop Remediator & SLO Verifier"]
        SSE["Unbuffered SSE Broadcaster (GET /api/stream)"]
    end

    subgraph External["AI Providers & Persistence"]
        GEM["Gemini Interactions API (gemini-helium / gemini-3.5-flash-lite)"]
        GROQ["Optional Groq Overflow (Tertiary Fallback)"]
        ATLAS["MongoDB Atlas (Incidents + Runbook Memory)"]
    end

    subgraph UI["SRE Command Console v2 (:5173)"]
        CONSOLE["React + TypeScript + Tailwind Matte-Obsidian UI"]
    end

    GW & AUTH & CHK & RDS & PAY & INV & DBP -->|"Structured JSON Logs + Spans"| ING
    ING --> RING
    ING --> GATE
    ING --> SSE

    GATE -->|"Hard Breach (1 Incident / Wave)"| RCA
    GATE -.->|"Benign WARN Suppressed (0 Tokens)"| SSE

    RCA <-->|"Multi-Turn Tool Calls"| TOOLS
    TOOLS -->|"GET /diagnostics & Trace Slice"| Fleet
    RCA <-->|"Interactions API + Strict JSON"| GEM
    RCA -.->|"If Both Gemini Models Fail"| GROQ
    RCA <-->|"Similar Resolved Incidents"| ATLAS
    RCA -->|"Live Tool Steps + Incident RCA"| SSE

    CONSOLE -->|"Dry-Run / Execute / Chaos / Follow-Up"| REM
    REM -->|"POST /remediate"| Fleet
    REM -->|"10s Post-Action SLO Verification"| SSE
    SSE -->|"snapshot / log / metrics / investigation_step / incident"| CONSOLE
```

---

## Repository Structure

```text
├── AGENTS.md                       # Strict workspace engineering invariants
├── compose.yaml                    # Modern 9-container Docker Compose spec (no version key)
├── .env.example                    # Non-secret environment variable template
├── requirements.txt                # Root Python dependencies (local dev & eval)
├── services/sim_service/           # 1 lean Python image -> 7 DAG microservices
│   ├── Dockerfile
│   ├── requirements.txt
│   └── main.py                     # Real spans, canary routing, /diagnostics, /remediate, /chaos
├── backend/                        # FastAPI control plane, gate, agentic RCA, remediator, Atlas
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── config.py                   # Host-env-first config (Gemini, MongoDB, optional Groq/Voyage)
│   ├── topology.py                 # 7-service DAG specs, deploy diffs, safe remediation catalog
│   ├── models.py                   # Flat Pydantic v2 schemas (IncidentRCA, Traces, Remediations)
│   ├── detector.py                 # Zero-LLM sliding-window gate + live DAG edge aggregator
│   ├── agent_tools.py              # 5 read-only SRE diagnostic tools + trace waterfall builder
│   ├── rca_agent.py                # Multi-turn Gemini Interactions API RCA + follow-up Q&A
│   ├── remediator.py               # Dry-run diff preview + live execution + recovery evaluator
│   ├── storage.py                  # MongoDB Atlas persistence with graceful in-memory fallback
│   └── main.py                     # Control plane APIs, SSE broadcaster, AUTO_SAFE loop
├── frontend/                       # React 18 + Vite + TypeScript + Tailwind v2 SRE Console
│   ├── Dockerfile
│   ├── nginx.conf                  # Unbuffered Nginx SSE reverse proxy for /api/stream
│   ├── package.json
│   └── src/
│       ├── App.tsx                 # Console layout, tabs, drawers & keyboard shortcuts
│       ├── types.ts                # Shared V2 TypeScript contracts
│       ├── hooks/useAIOpsStream.ts # Real-time SSE client + remediation/trace/query APIs
│       └── components/
│           ├── CommandHeader.tsx       # 7-scenario Chaos menu, Custom Composer, Autonomy switcher
│           ├── ServiceHealthStrip.tsx  # 7-service metric cards with canary badges & sparklines
│           ├── TopologyMap.tsx         # Live interactive SVG 7-service dependency DAG
│           ├── TopologyTracesView.tsx  # Full DAG + live /diagnostics Runtime Probe + Traces list
│           ├── LogTailConsole.tsx      # Structured query bar + 24-bucket volume histogram
│           ├── TraceWaterfallDrawer.tsx# Distributed 8-span trace waterfall & payload inspector
│           ├── IncidentTriagePanel.tsx # Tool trace, hypotheses, deploy diff, remediation runner
│           ├── IncidentHistoryView.tsx # Atlas incident memory with MTTD, MTTR & audit trail
│           └── PostmortemDrawer.tsx    # Blameless Markdown postmortem viewer & .md export
├── scripts/
│   └── run_local_stack.py          # Local 8-process Python runner mirroring compose.yaml
├── docs/screenshots/               # Live V2 console screenshots
└── eval/
    ├── replay_benchmark.py         # 7-scenario adversarial multi-step replay harness
    └── benchmark_results.json      # Measured v2.0 benchmark run output
```

---

## Quickstart

### Prerequisites
Set `GEMINI_API_KEY` and `MONGODB_URI` (or `MONGODB_URL`) in your **host OS environment variables**. Both `compose.yaml` and Python (`load_dotenv(override=False)`) read host environment variables directly without copying secrets into tracked files.

### Option A: Docker Compose (Recommended — 9 Containers)

```bash
docker compose up --build -d
```

Verify all 9 containers are healthy:

```bash
docker compose ps
```

Open the SRE Command Console at **`http://localhost:5173`** (FastAPI OpenAPI docs at `http://localhost:8000/docs`).

To stop and clean up:

```bash
docker compose down
```

### Option B: Local Development (Without Docker)

```bash
# 1. Create virtualenv & install Python dependencies
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 2. Launch backend (:8000) + all 7 simulated microservices (:8001–:8007)
python scripts/run_local_stack.py

# 3. In a second terminal, launch the SRE Console (:5173)
cd frontend
npm install
npm run dev
```

---

## Environment Variables

| Variable | Required | Default | Description |
| :--- | :--- | :--- | :--- |
| `GEMINI_API_KEY` | Yes | *(host env)* | Google Gemini API key used by `google-genai` Interactions API. |
| `GEMINI_MODEL` | No | `gemini-helium` | Primary Gemini model for multi-step agentic Incident RCA. |
| `GEMINI_FALLBACK_MODEL` | No | `gemini-3.5-flash-lite` | Automatic failover model on primary timeout or 503/429 pressure. |
| `GROQ_API_KEY` | Optional | *(falls back to `GROQAI_API`)* | Tertiary LLM overflow used only if both Gemini models fail. |
| `GROQ_FALLBACK_MODEL` | No | `llama-3.3-70b-versatile` | Groq model used during tertiary overflow. |
| `MONGODB_URI` | Recommended | *(falls back to `MONGODB_URL`)* | MongoDB Atlas SRV connection string (`mongodb+srv://...`). Gracefully falls back to in-memory storage if unreachable. |
| `MONGODB_DB_NAME` | No | `aiops_triage` | MongoDB database storing `incidents`, `anomalous_log_snapshots`, and `counters`. |
| `VOYAGE_API_KEY` | Optional *(v2.5)* | *(falls back to `MONGODBAPI`)* | Wired cleanly for v2.5 Atlas Vector Search semantic runbook embeddings. |
| `CLUSTER_NAME` | No | `prod-ap-south-1` | Cluster badge displayed in the SRE console header. |
| `BACKEND_PORT` | No | `8000` | Host port mapped to the FastAPI control plane. |
| `FRONTEND_PORT` | No | `5173` | Host port mapped to the Nginx-served React console. |

---

## Built-In Chaos Scenarios & Control Plane API

| Scenario ID | Chaos Menu Label | Fault Mechanics | Expected Gate & Agentic RCA Behavior |
| :--- | :--- | :--- | :--- |
| `cache_stampede` | **Cache Stampede** *(Deceptive)* | `redis-cache` deploy `#3d7e9c1` drops pricing TTL (`300s → 2s`), switches to `allkeys-random`, and disables singleflight → hit rate falls to ~5% → `checkout-svc` falls back to DB at 5x QPS → **`db-proxy` throws 503s**. | Gate triggers on victim `db-proxy`; agent probes runtime + diffs and isolates **`redis-cache`** (`db-proxy` ruled out). |
| `canary_bad_deploy` | **Bad Canary 35%** *(Canary)* | `payments-svc` routes 35% traffic to canary SHA `#e91b4c0` (`ROUND_EXACT` decimal panic → HTTP 500) while 65% stable pods return 200 OK. | Agent isolates **`payments-svc`** with `is_canary_fault=true`, SHA `#e91b4c0`, and recommends `rollback_canary`. |
| `retry_storm_cascade` | **Retry Storm** *(Amplification)* | `checkout-svc` deploy `#7f3a9d4` sets `max_retries=6, backoff_ms=0, circuit_breaker=false`, amplifying traffic 6x and melting `inventory-svc` + `db-proxy`. | Agent proves `db-proxy` has no deploy diff and isolates **`checkout-svc`** (`#7f3a9d4`) as origin. |
| `db_pool_exhaustion` | **DB Pool Leak** *(Shared DB)* | `db-proxy` deploy `#c8f1a92` shrinks `default_pool_size` (`100 → 24`) and disables idle transaction timeouts (`sqlstate=53300`), cascading across both `payments-svc` and `inventory-svc`. | Agent isolates **`db-proxy`** (`#c8f1a92`) and maps shared blast radius up to `api-gateway`. |
| `oom_memory_leak` | **OOM Leak** *(Exit 137)* | `payments-svc` deploy `#a41e99f` replaces LRU cache with an unbounded dict → RSS hits ~99.5% → `OOMKilled (Exit 137)` crash-loops. | Agent isolates **`payments-svc`** (`#a41e99f`) and recommends rollback + rolling pod restart. |
| `upstream_502_cascade` | **Auth JWKS Lock** *(502 Edge)* | `auth-svc` deploy `#9b2d88e` introduces non-reentrant global mutex deadlock on RS256 signing (64 waiting threads) → `api-gateway` rejects orders with 502. | Agent isolates **`auth-svc`** (`#9b2d88e`) and rules out downstream checkout services. |
| `noisy_warn_decoy` | **Warn Decoy** *(0 Tokens)* | `api-gateway` and `auth-svc` emit deprecation `WARN` bursts at healthy latency and 0% 5xx errors. | **Suppressed by deterministic gate** (`SUPPRESSED` increments; **0 incidents, 0 LLM tokens**). |

**Core Control Plane Endpoints:**
- `POST /api/logs/ingest` — Ingest structured JSON logs + span metadata into the 2,000-entry ring buffer, anomaly gate, and SSE stream.
- `GET /api/stream` — Unbuffered Server-Sent Events (`snapshot`, `log`, `metrics`, `investigation_step`, `incident`).
- `GET /api/topology` & `GET /api/services/{service}/diagnostics` — Live 7-service DAG metrics and container runtime probes.
- `GET /api/traces` & `GET /api/traces/{trace_id}` — Distributed trace index and span waterfall reconstruction.
- `POST /api/chaos/trigger`, `POST /api/chaos/custom`, `POST /api/chaos/recover` — Built-in scenarios, custom service/fault/canary composer, and full fleet recovery.
- `POST /api/settings/autonomy` — Switch remediation mode (`MANUAL`, `APPROVE_TO_RUN`, `AUTO_SAFE`).
- `POST /api/incidents/{id}/remediate/dry-run` & `POST /api/incidents/{id}/remediate/execute` — Preview diff and execute live remediation with automatic 10s SLO recovery verification.
- `POST /api/incidents/{id}/ask` — Run bounded tool-enabled SRE follow-up telemetry queries on any incident.
- `GET /api/incidents`, `POST /api/incidents/{id}/ack`, `POST /api/incidents/{id}/resolve` — Incident lifecycle & MongoDB Atlas persistence.

---

## V2 Adversarial Replay Benchmark Results

Run the deterministic 7-scenario multi-step replay harness:

```bash
python eval/replay_benchmark.py
```

Measured output (recorded in [`eval/benchmark_results.json`](eval/benchmark_results.json)):

| Scenario | Gate Action | Expected Root | Predicted Root | Match | Tool Calls | RCA Latency (ms) | Evidence Grounded | Model |
| :--- | :--- | :--- | :--- | :---: | ---: | ---: | :---: | :--- |
| `cache_stampede` | `OPENED(1)` | `redis-cache` | `redis-cache` | **PASS** | 6 | 28,007.8 | 6/6 | `gemini-3.5-flash-lite` |
| `canary_bad_deploy` | `OPENED(1)` | `payments-svc` | `payments-svc` | **PASS** | 3 | 22,558.6 | 4/4 | `gemini-3.5-flash-lite` |
| `retry_storm_cascade` | `OPENED(1)` | `checkout-svc` | `checkout-svc` | **PASS** | 5 | 22,764.9 | 4/4 | `gemini-3.5-flash-lite` |
| `db_pool_exhaustion` | `OPENED(1)` | `db-proxy` | `db-proxy` | **PASS** | 4 | 14,694.6 | 4/4 | `gemini-3.5-flash-lite` |
| `oom_memory_leak` | `OPENED(1)` | `payments-svc` | `payments-svc` | **PASS** | 3 | 24,293.9 | 4/4 | `gemini-3.5-flash-lite` |
| `upstream_502_cascade` | `OPENED(1)` | `auth-svc` | `auth-svc` | **PASS** | 3 | 24,811.9 | 4/4 | `gemini-3.5-flash-lite` |
| `noisy_warn_decoy` | `SUPPRESSED` | `NONE` | `NONE` | **PASS** | 0 | — | N/A | `none (0 tokens)` |

### Aggregate v2.0 Benchmark Metrics

| Metric | Measured Result |
| :--- | ---: |
| **Root-Cause Service Accuracy** *(6 outages incl. deceptive & canary)* | **100.0%** *(6/6)* |
| **False-Alarm Suppression Rate** *(decoy WARN burst)* | **100.0%** *(0 LLM calls)* |
| **Evidence `log_id` Grounding Accuracy** | **100.0%** *(26/26 verbatim IDs)* |
| **Average Diagnostic Tool Calls / Incident** | **4.0** |
| **Average Replay MTTD** *(first anomalous log to gate trigger)* | **1.0 ms** *(1.5s–3.0s live 9-container wall-clock)* |
| **Average Multi-Step Agentic RCA Latency** | **22,855.3 ms** |

---

## Roadmap — v2.5 (Planned)

The remaining enterprise platform pillars are scoped cleanly for **v2.5**:
- **Multi-Incident Concurrency, DAG Alert Correlation & SLO Burn-Rate Engine:** Concurrent independent incidents, graph-based alert grouping, multi-window error-budget burn-rate alerts, predictive pre-OOM slope warnings, and maintenance silences.
- **Semantic Runbook Memory (MongoDB Atlas Vector Search):** Embedding-powered similar-incident & versioned runbook retrieval (with cosine fallback), historical runbook effectiveness scoring, and immutable incident audit timelines.
- **External Telemetry Ingest, Outbound Alerting & Analytics Tab:** OpenTelemetry (OTLP/JSON) & Prometheus Alertmanager webhooks, uploadable JSONL log replay, Slack/PagerDuty outbound dispatchers, SLO & Reliability Analytics dashboard, SSE `Last-Event-ID` replay, and full `pytest` unit/integration coverage.
