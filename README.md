# Sentinel AIOps — Incident & Log Triage Console

> **"Mini Datadog + AI On-Call SRE"** — A production-grade AIOps incident triage platform combining a 1-click Chaos Fault Injector, a zero-LLM deterministic sliding-window anomaly gate, structured Gemini Root-Cause Analysis (RCA) via the `google-genai` Interactions API, MongoDB Atlas incident & runbook memory, and a matte-obsidian SRE Command Console.

---

## Key Capabilities

- **3-Container Simulated Microservice Fleet (`/services/sim_service`):** One lean Python image running `auth-svc`, `payments-svc`, and `db-proxy` with real cross-service `trace_id` propagation (`auth-svc → payments-svc → db-proxy`), `/health` probes, and live `/chaos` fault injection.
- **Zero-LLM Deterministic Anomaly Gate (`/backend/detector.py`):** Evaluates 30-second sliding windows per service against hard error-rate (`> 15%`, `n ≥ 5`, `errors ≥ 2`) and `p95` latency z-score (`z > 3.0`) thresholds with cooldown deduplication and a live **Noise Suppressed** counter—blocking benign `WARN` bursts so zero LLM tokens are wasted on false alarms.
- **Structured Gemini RCA Engine (`/backend/rca_agent.py`):** Triggered **only** after the deterministic gate opens an incident. Calls `gemini-helium` (with automatic failover to `gemini-3.5-flash-lite` and a deterministic heuristic fallback) via the official `google-genai` **Interactions API** (`client.interactions.create(...)`), enforcing flat Pydantic v2 structured JSON (`IncidentRCA`) with verbatim `evidence_log_ids`, ordered `blast_radius`, executable mitigation commands, and a blameless Markdown postmortem.
- **MongoDB Atlas Incident & Runbook Memory (`/backend/storage.py`):** Persists opened incidents, anomalous log snapshots, and operator resolution notes in MongoDB Atlas (`pymongo` + `certifi`, with graceful in-memory fallback). New incidents automatically retrieve up to 2 similar past resolved incidents as runbook memory for Gemini.
- **Domain-Authentic SRE Command Console (`/frontend`):** PagerDuty + Datadog/Grafana matte-obsidian UI (`#0B0E11` / `#12161C` / `#1E242D`, `Inter` + `JetBrains Mono` `tabular-nums`) streamed in real time over Server-Sent Events (`/api/stream`), featuring live SVG latency sparklines, clickable `trace_id` cross-highlighting, amber `[RCA EVIDENCE]` log tags, Blast Radius chain visualization, 1-click Copy runbook commands, Acknowledge/Resolve controls, a Postmortem slide-over drawer (`Download .md`), and an Incident History tab.

---

## Live Console Screenshots

### 1. Operational Baseline & Noisy WARN Decoy Suppression (0 LLM Calls)
![Sentinel AIOps Operational Console with Noise Suppressed Counter](docs/screenshots/console-operational-decoy.png)

### 2. Active SEV-1 Incident — `db_pool_exhaustion` with Live Gemini RCA & `[RCA EVIDENCE]` Log Highlights
![Sentinel AIOps Active SEV-1 Incident with Blast Radius Chain and RCA Evidence](docs/screenshots/console-sev1-rca.png)

---

## System Architecture

```mermaid
flowchart LR
    subgraph Fleet["Simulated Microservice Fleet"]
        AUTH["auth-svc (:8001)"]
        PAY["payments-svc (:8002)"]
        DBP["db-proxy (:8003)"]
        AUTH -->|"POST /work (shared trace_id)"| PAY
        PAY -->|"POST /work (shared trace_id)"| DBP
    end

    subgraph ControlPlane["FastAPI Control Plane (:8000)"]
        ING["POST /api/logs/ingest"]
        RING["Ring Buffer (500 logs)"]
        GATE["Deterministic Anomaly Gate (30s Window, 0 LLM)"]
        CHAOS["Chaos Controller (/api/chaos/*)"]
        RCA["Gemini RCA Agent (google-genai Interactions API)"]
        SSE["SSE Broadcaster (GET /api/stream)"]
    end

    subgraph External["AI & Persistence"]
        GEM["Gemini API (gemini-helium / gemini-3.5-flash-lite)"]
        ATLAS["MongoDB Atlas (Incidents + Runbook Memory)"]
    end

    subgraph UI["SRE Command Console (:5173)"]
        CONSOLE["React + TypeScript + Tailwind Matte Obsidian UI"]
    end

    AUTH -->|"Structured JSON Logs"| ING
    PAY -->|"Structured JSON Logs"| ING
    DBP -->|"Structured JSON Logs"| ING

    ING --> RING
    ING --> GATE
    ING --> SSE

    GATE -->|"Hard Threshold Breach (1 Incident / Outage)"| RCA
    GATE -.->|"Benign WARN Suppressed (0 Tokens)"| SSE

    RCA -->|"Structured IncidentRCA JSON"| GEM
    RCA <-->|"Similar Past Resolved Incidents"| ATLAS
    RCA -->|"Incident + RCA Update"| SSE

    CHAOS -->|"POST /chaos"| AUTH
    CHAOS -->|"POST /chaos"| PAY
    CHAOS -->|"POST /chaos"| DBP

    SSE -->|"Unbuffered EventStream"| CONSOLE
    CONSOLE -->|"Trigger Chaos / Ack / Resolve"| CHAOS
    CONSOLE -->|"Resolve Note -> Atlas"| ATLAS
```

---

## Repository Structure

```text
├── AGENTS.md                       # Strict workspace engineering invariants
├── compose.yaml                    # Modern Docker Compose spec (no obsolete version key)
├── .env.example                    # Non-secret environment variable template
├── requirements.txt                # Root Python dependencies (for local dev & eval)
├── services/sim_service/           # 1 lightweight image -> auth-svc, payments-svc, db-proxy
│   ├── Dockerfile
│   ├── requirements.txt
│   └── main.py
├── backend/                        # FastAPI control plane, anomaly gate, Gemini RCA, Atlas store
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── config.py
│   ├── models.py
│   ├── detector.py
│   ├── storage.py
│   ├── rca_agent.py
│   └── main.py
├── frontend/                       # React 18 + Vite + TypeScript + Tailwind SRE Console
│   ├── Dockerfile
│   ├── nginx.conf                  # Unbuffered Nginx SSE reverse proxy for /api/stream
│   ├── package.json
│   └── src/
├── scripts/
│   └── run_local_stack.py          # Local 4-service orchestrator mirroring compose.yaml
└── eval/
    ├── replay_benchmark.py         # Deterministic 4-scenario evaluation harness
    └── benchmark_results.json      # Measured benchmark run output
```

---

## Quickstart

### Prerequisites
- Set `GEMINI_API_KEY` and `MONGODB_URI` (or `MONGODB_URL`) in your **host OS environment variables**. Both `compose.yaml` and Python (`load_dotenv(override=False)`) read host environment variables directly without duplicating secrets into tracked files.

### Option A: Docker Compose (Recommended)

```bash
docker compose up --build -d
```

Check container health:

```bash
docker compose ps
```

Open the SRE Command Console at **`http://localhost:5173`** (API docs at `http://localhost:8000/docs`).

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

# 2. Launch backend (:8000) + auth-svc (:8001), payments-svc (:8002), db-proxy (:8003)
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
| `GEMINI_MODEL` | No | `gemini-helium` | Primary Gemini model for structured Incident RCA. |
| `GEMINI_FALLBACK_MODEL` | No | `gemini-3.5-flash-lite` | Automatic fallback model on transient primary timeouts/rate limits. |
| `MONGODB_URI` | Recommended | *(falls back to `MONGODB_URL`)* | MongoDB Atlas SRV connection string (`mongodb+srv://...`). Degrades gracefully to in-memory storage if unreachable. |
| `MONGODB_DB_NAME` | No | `aiops_triage` | MongoDB database storing `incidents`, `anomalous_log_snapshots`, and `counters`. |
| `CLUSTER_NAME` | No | `prod-ap-south-1` | Cluster badge displayed in the SRE console header. |
| `BACKEND_PORT` | No | `8000` | Host port mapped to the FastAPI control plane. |
| `FRONTEND_PORT` | No | `5173` | Host port mapped to the Nginx-served React console. |

---

## Built-In Chaos Scenarios & Control Plane API

| Scenario ID | Console Button | Simulated Fault Mechanics | Expected Gate & RCA Behavior |
| :--- | :--- | :--- | :--- |
| `db_pool_exhaustion` | `[SIM] DB Pool` | `db-proxy` (`#c8f1a92`) hits 100/100 PgBouncer connections (`503`, `sqlstate=53300`), cascading `503` timeouts to `payments-svc` and tail latency spikes to `auth-svc`. | Opens `SEV-1` incident; RCA isolates `db-proxy` (`db-proxy → payments-svc → auth-svc`). |
| `oom_memory_leak` | `[SIM] OOM Leak` | `payments-svc` (`#a41e70d`) RSS climbs to ~99% followed by `OOMKilled (Exit 137)` crash-loop logs and upstream `502` resets in `auth-svc`. | Opens `SEV-1` incident; RCA isolates `payments-svc` (`payments-svc → auth-svc`). |
| `upstream_502_cascade` | `[SIM] 502 Cascade` | `auth-svc` (`#9b2d31f`) RS256 token signing stalls (JWKS mutex deadlock), causing cascading `502 Bad Gateway` errors in `payments-svc`. | Opens `SEV-1` incident; RCA isolates `auth-svc` (`auth-svc → payments-svc`). |
| `noisy_warn_decoy` | `[SIM] Warn Decoy` | `auth-svc` emits deprecation `WARN` bursts at normal latency (`14–32ms`) and `0%` 5xx errors. | **Suppressed by deterministic gate** (`Noise Suppressed` increments; **0 incidents**, **0 Gemini tokens**). |

**Core Endpoints:**
- `POST /api/logs/ingest` — Ingest structured JSON logs into the ring buffer, SSE broadcaster, and anomaly gate.
- `GET /api/stream` — Live Server-Sent Events (`snapshot`, `log`, `metrics`, `incident`).
- `POST /api/chaos/trigger` / `POST /api/chaos/recover` — Dispatch fault injection or full fleet recovery.
- `GET /api/incidents`, `POST /api/incidents/{id}/ack`, `POST /api/incidents/{id}/resolve` — Incident lifecycle & MongoDB Atlas runbook persistence.

---

## Replay Benchmark Results

Run the deterministic 4-scenario replay harness directly from the repository root:

```bash
python eval/replay_benchmark.py
```

Measured output (recorded in [`eval/benchmark_results.json`](eval/benchmark_results.json)):

| Scenario | Gate Action | Expected Root | Predicted Root | Match | Replay MTTD (ms) | RCA Latency (ms) | Evidence Grounded | Model |
| :--- | :--- | :--- | :--- | :--- | ---: | ---: | :---: | :--- |
| `db_pool_exhaustion` | `OPENED(1)` | `db-proxy` | `db-proxy` | **PASS** | 1 | 5,319.5 | 5/5 | `gemini-3.5-flash-lite` |
| `oom_memory_leak` | `OPENED(1)` | `payments-svc` | `payments-svc` | **PASS** | 1 | 7,801.2 | 5/5 | `gemini-3.5-flash-lite` |
| `upstream_502_cascade` | `OPENED(1)` | `auth-svc` | `auth-svc` | **PASS** | 1 | 8,277.6 | 6/6 | `gemini-3.5-flash-lite` |
| `noisy_warn_decoy` | `SUPPRESSED` (12 WARNs) | `NONE` | `NONE` | **PASS** | — | — | N/A | `none (0 tokens)` |

### Aggregate Benchmark Metrics

| Metric | Measured Result |
| :--- | ---: |
| **Average Replay MTTD** *(first anomalous log to gate trigger)* | **1.0 ms** *(3,927 ms live multi-container wall-clock)* |
| **False-Alarm Suppression Rate** *(decoy WARN burst)* | **100.0%** *(12/12 blocked, 0 LLM calls)* |
| **Root-Cause Service Accuracy** | **100.0%** *(3/3 outages)* |
| **Average Gemini RCA Latency** | **7,132.8 ms** |
| **Evidence `log_id` Grounding Accuracy** | **100.0%** *(16/16 cited IDs verbatim in slice)* |

> **Failover Verification:** During live runs, `gemini-helium` succeeded end-to-end on `INC-1001` (`db-proxy` root cause, 98% confidence, 6/6 grounded evidence log IDs), and when `gemini-helium` hit transient upstream 503/timeout pressure during the replay benchmark, the RCA engine cleanly failed over to `gemini-3.5-flash-lite` with 100% root-cause accuracy and 0 dropped incidents.
