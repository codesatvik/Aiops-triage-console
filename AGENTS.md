# Workspace Engineering Rules (`AGENTS.md`)

This repository implements the **Sentinel AIOps Incident & Log Triage Console** ("Mini Datadog + AI On-Call SRE"). Every agent and contributor MUST follow these four strict invariants:

## 1. System Environment Variables First
- Always check host OS/system environment variables first (`GEMINI_API_KEY`, `MONGODB_URI`, plus `MONGODB_URL` fallback and any optional AI keys) before creating `.env` files or asking for credentials.
- In Python, load configuration directly from `os.environ` after calling `load_dotenv(override=False)` so host OS environment variables always take precedence over local `.env` files.
- Support `MONGODB_URI` as the primary MongoDB Atlas variable and fall back to `MONGODB_URL` when `MONGODB_URI` is unset.
- In `compose.yaml`, pass host shell environment variables directly into containers (`${GEMINI_API_KEY:-}`, `${MONGODB_URI:-${MONGODB_URL:-}}`) without duplicating secrets into tracked files.
- Never commit `.env` or print secret values to logs/stdout. Only pause and ask for a key if a required variable is genuinely missing from the host environment.

## 2. Current Gemini SDK & Model Contract
- Use the official `google-genai` Python SDK with the **Interactions API** (`client.interactions.create(...)`).
- Default model: `gemini-helium` (configurable via `GEMINI_MODEL`).
- Fallback model: `gemini-3.5-flash-lite` (configurable via `GEMINI_FALLBACK_MODEL`).
- Enforce strict Pydantic v2 structured JSON outputs via:
  ```python
  response_format={
      "type": "text",
      "mime_type": "application/json",
      "schema": Model.model_json_schema(),
  }
  ```
- Keep output schemas flat: avoid deeply nested unions (`anyOf`/`oneOf`) and excessive enum branches.
- Do NOT pass unsupported sampling parameters (`temperature`, `top_p`, `top_k`) that are rejected or ignored by `gemini-3.5-flash-lite`.
- Wrap every LLM call in `try/except` with graceful deterministic fallback so rate limits or transient API issues never crash incident triage.

## 3. Modern Docker Compose Spec
- Use `compose.yaml` with **NO** obsolete top-level `version:` key.
- Every `depends_on` entry MUST pair with a real `healthcheck` and `condition: service_healthy`.
- Keep containers lean (`python:3.12-slim`, `node:22-alpine`, `nginx:1.27-alpine`) and disable proxy buffering on Nginx SSE routes (`/api/stream`).

## 4. Zero "AI Slop" Frontend
- Strictly forbid purple, indigo, violet, fuchsia, or neon-blue gradients (`bg-gradient-*`), glassmorphism glow cards (`backdrop-blur`), sparkle/wand/robot/bot icons, or generic chatbot bubbles.
- Follow the PagerDuty + Datadog/Grafana matte obsidian/graphite SRE on-call desk aesthetic:
  - Canvas `#0B0E11`, Panel `#12161C`, Elevated Surface `#171C24`, Hairline Border `#1E242D`, Primary Text `#E2E8F0`, Metadata `#8B95A5`.
  - Strict operational status semantics ONLY: Operational Emerald `#10B981`, Warning Amber `#F59E0B`, Critical Crimson `#EF4444`, Acknowledged Slate `#64748B`.
  - Crisp `Inter` UI sans for chrome + `JetBrains Mono` with `tabular-nums` for UTC timestamps, `trace_id`s, latency readouts, deploy SHAs, commands, and raw log lines.
