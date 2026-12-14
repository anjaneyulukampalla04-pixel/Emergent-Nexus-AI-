# Aether Intelligence — Multi-Provider LLM Management & Automatic Failover Architecture

## 1. Architecture Overview

All LLM calls in Aether Intelligence (`TaskAgent`, `OrchestratorAgent`, and `SpecializedAgent`) are routed through a single centralized component: **`LLMProviderManager`** (`backend/app/llm/manager.py`).

```mermaid
flowchart TD
    UI[Dashboard / TaskWorkspace / WorkflowView] --> API[FastAPI Routers & WorkflowRunner]
    API --> Agents[TaskAgent / OrchestratorAgent / SpecializedAgent]
    Agents --> Manager[Centralized LLMProviderManager]
    Manager --> Resolver[Resolve Enabled Workspace Providers by Priority]
    Resolver --> CB{Circuit Breaker Open?}
    CB -- Yes --> Skip[Skip Provider in Cooldown]
    CB -- No --> Compat{Capability & Context Check}
    Compat -- No --> Next[Try Next Eligible Provider]
    Compat -- Yes --> Adapter[Provider Adapter Layer]
    Adapter --> OpenAI[OpenAI / OpenAI-Compatible Adapter]
    Adapter --> Gemini[Google Gemini REST Adapter]
    Adapter --> Anthropic[Anthropic Claude REST Adapter]
    Adapter -- Success --> RecordOK[Update Health, Usage, Status Banner]
    Adapter -- Error --> Classify[classify_llm_error]
    Classify -- Non-Retryable 400/404/Context/Schema --> Abort[Return Clean User Error]
    Classify -- Transient 429/5xx/Timeout/Network --> Retry{Retries Left?}
    Retry -- Yes --> Backoff[Exponential Backoff + Jitter / Retry-After] --> Adapter
    Retry -- No --> Next
    Classify -- Auth 401/403 / Quota / Billing --> Next
    Next --> More{More Eligible Providers?}
    More -- Yes --> StatusSwitch[Update Status: Switching to Backup Provider] --> Compat
    More -- No --> Exhausted[AllProvidersExhaustedError — Safe Error]
```

## 2. Database Schema & Encryption at Rest

- **`llm_provider_configs`**: Stores workspace-isolated provider definitions (`provider`, `model_name`, `base_url`, `priority`, `is_enabled`, capability flags, health metrics, circuit breaker `cooldown_until`, and `encrypted_api_key` encrypted using **Fernet AES-128-CBC + HMAC-SHA256** via `app/security/encryption.py`). Only `key_fingerprint` (masked preview, e.g., `sk-...9988`) is ever returned to API clients or UI components.
- **`llm_failover_events`**: Records every failure category, HTTP status, retry attempt, original provider/model, fallback provider/model, recovery outcome, latency, token usage, cost, and sanitized summary (`sanitize_secret_strings` strips any token patterns).
- **`tasks` & `workflows` extensions**: Added `active_provider`, `active_model`, `failover_status`, and `failover_message` columns (auto-migrated in SQLite via `app/database.py` and in PostgreSQL via `alembic/versions/002_llm_provider_failover.py`).

## 3. Environment Variables Configuration

Configure primary and optional backup keys in `backend/.env` (never commit real secrets):

```env
OPENAI_API_KEY=your-openai-api-key-here
OPENAI_MODEL=gpt-4o-mini
LLM_PROVIDER=openai

# Optional automatic failover keys (seeded encrypted per workspace if DB empty)
OPENAI_SECONDARY_API_KEY=your-backup-openai-api-key-here
GEMINI_API_KEY=your-google-gemini-api-key-here
GEMINI_MODEL=gemini-2.5-flash
ANTHROPIC_API_KEY=your-anthropic-api-key-here
ANTHROPIC_MODEL=claude-3-5-sonnet-20241022
CUSTOM_LLM_API_KEY=
CUSTOM_LLM_BASE_URL=
CUSTOM_LLM_MODEL=

LLM_REQUEST_TIMEOUT_SECONDS=45.0
LLM_MAX_RETRIES_PER_PROVIDER=1
LLM_CIRCUIT_BREAKER_THRESHOLD=3
LLM_CIRCUIT_BREAKER_COOLDOWN_SECONDS=60
```

## 4. Adding Primary & Secondary API Keys

1. Open Aether Intelligence -> **Enterprise Admin** (`/enterprise?tab=llm-providers`) or click **LLM Providers & Failover** on the main Dashboard.
2. Add your **Primary** configuration (`Priority = 1`, e.g., OpenAI `gpt-4o-mini`).
3. Add a **Secondary** configuration (`Priority = 2`, either a backup key or cross-provider such as Google Gemini `gemini-2.5-flash` or Anthropic Claude).
4. Click **Test** on each provider to verify live connectivity.
5. Set priority ordering, toggle enabled/disabled status, or rotate keys without downtime.

## 5. Verifying Automatic Failover

### Automated Mocked Test Suite
Run the full backend verification suite (uses mocked provider adapters and does not consume real API quota):
```bash
cd aether-intelligence/backend
python -m pytest -v tests/test_llm_failover.py
```

### Live Provider Verification Procedure (Owner Credentials)
1. Configure a valid backup provider (e.g., Gemini or secondary OpenAI key) at **Priority 2** in **LLM Providers & Failover**.
2. Register a deliberately invalid or quota-exhausted key at **Priority 1** (or temporarily disable Priority 1 after a `401` test).
3. Submit a task in **Task Workspace** (`/workspace`) or start a multi-agent workflow in **Orchestration** (`/orchestration`).
4. Observe the status indicator (`Task recovered successfully — Backup AI provider connected. Task execution resumed.`), confirm the task succeeds cleanly, and inspect **Failover & Recovery Event Log** in **LLM Providers & Failover**.
