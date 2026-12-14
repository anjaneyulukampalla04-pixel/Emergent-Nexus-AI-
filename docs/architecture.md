# Aether Intelligence — Architecture Documentation

## Phase 1 Architecture

```
┌─────────────────────────────────────────────────────┐
│                    Browser (React)                  │
│  Dashboard Page    │   Task Workspace Page          │
│  - Hero section    │   - TaskInput (textarea)       │
│  - Stats cards     │   - TaskStatus (badge)         │
│  - Recent tasks    │   - TaskOutput (result/copy)   │
│                    │   - Task History list          │
└──────────────────────────────┬──────────────────────┘
                               │ HTTP (Vite proxy → localhost:8000)
                               ▼
┌─────────────────────────────────────────────────────┐
│              Backend (Python + FastAPI)              │
│                                                     │
│  POST /api/v1/tasks   GET /api/v1/tasks/{id}        │
│  GET  /api/v1/tasks   GET /health   GET /           │
│                                                     │
│  ┌─────────────────────────────────────────────┐   │
│  │              TaskAgent                       │   │
│  │  - Sanitizes input (strip HTML)              │   │
│  │  - Calls OpenAI Chat Completions API         │   │
│  │  - 1 retry on transient errors               │   │
│  │  - Returns response text                     │   │
│  └─────────────────────────────────────────────┘   │
│                                                     │
│  ┌────────────┐   ┌──────────────────────────────┐  │
│  │  SQLite DB │   │  pydantic-settings (.env)    │  │
│  │  tasks     │   │  OPENAI_API_KEY              │  │
│  │  table     │   │  OPENAI_MODEL                │  │
│  └────────────┘   └──────────────────────────────┘  │
└──────────────────────────────┬──────────────────────┘
                               │ HTTPS
                               ▼
                    ┌──────────────────┐
                    │   OpenAI API     │
                    │  (gpt-4o-mini)   │
                    └──────────────────┘
```

## Data Flow (Phase 1)

1. User types a task description in TaskInput and clicks "Run Task"
2. Frontend calls `POST /api/v1/tasks` with `{ description: "..." }`
3. Backend creates a `Task` record in SQLite with `status = "pending"`
4. Backend sets `status = "processing"` and invokes `TaskAgent.execute(description)`
5. TaskAgent sanitizes the input, then calls OpenAI Chat Completions API
6. OpenAI returns a text response
7. Backend saves `result`, sets `status = "completed"`, returns `TaskResponse`
8. Frontend receives the response and renders `TaskOutput` with the result

## Task States

```
pending → processing → completed
                    ↘ failed
```

## Security Controls (Phase 1)

- API key loaded from `.env` via pydantic-settings — never hardcoded
- User input sanitized (HTML tags stripped) in both schema validator and agent
- CORS restricted to `http://localhost:5173` by default
- `.env` excluded from version control via `.gitignore`
- Agent has zero tool access — text output only
- API key never included in any HTTP response

---

## Phase 2 Architecture — Multi-Agent Orchestration

```
┌───────────────────────────────────────────────────────────────┐
│                        Browser (React)                        │
│  Dashboard           │  Task Workspace  │  Orchestration      │
│  - Workflow history  │  (Phase 1)       │  Dashboard          │
│  - Task history      │                  │  - TaskInput        │
│  - Quick launch CTAs │                  │  - Agent Roster     │
│                      │                  │  - WorkflowView     │
│                      │                  │    ↳ Plan Preview   │
│                      │                  │    ↳ Approve button │
│                      │                  │    ↳ AgentPanels    │
│                      │                  │  - Workflow History │
└──────────────────────────────────────────────────┬────────────┘
                                                   │ HTTP (Vite proxy)
                                                   ▼
┌───────────────────────────────────────────────────────────────┐
│                   Backend (Python + FastAPI v0.2.0)           │
│                                                               │
│  Phase 1 endpoints (unchanged)                                │
│  POST /api/v1/workflows          — create & orchestrate       │
│  GET  /api/v1/workflows          — list all workflows         │
│  GET  /api/v1/workflows/{id}     — get workflow + agent jobs  │
│  POST /api/v1/workflows/{id}/approve — human approval hook    │
│  GET  /api/v1/workflows/agents/config — agent roster info     │
│                                                               │
│  ┌────────────────────────────────────────────────────────┐   │
│  │                 OrchestratorAgent                      │   │
│  │  1. Receives user goal description                     │   │
│  │  2. Calls LLM → produces JSON plan (2-3 steps)         │   │
│  │  3. Falls back to rule-based plan on LLM error         │   │
│  │  4. Returns list of PlanStep(role, prompt, uses_prev)  │   │
│  └───────────────────────┬────────────────────────────────┘   │
│                          │ plan steps                         │
│                          ▼                                    │
│  ┌────────────────────────────────────────────────────────┐   │
│  │                  WorkflowRunner                        │   │
│  │  Workflow lifecycle (via BackgroundTasks):             │   │
│  │  pending → orchestrating → awaiting_approval           │   │
│  │       → approved → running → completed / failed        │   │
│  │                                                        │   │
│  │  - Polls DB for human approval (up to 5 min)           │   │
│  │  - Executes agent jobs sequentially                    │   │
│  │  - Passes previous output as context to next agent     │   │
│  │  - Marks remaining jobs "skipped" on failure           │   │
│  └────────────┬───────────────────────────────────────────┘   │
│               │ dispatches to                                  │
│               ▼                                               │
│  ┌────────────────────────────────────────────────────────┐   │
│  │  Specialized Agents (5 roles)                          │   │
│  │  🔍 researcher  🎨 designer  💻 developer               │   │
│  │  📊 analyst     ✅ reviewer                             │   │
│  │                                                        │   │
│  │  Each agent:                                           │   │
│  │  - Has a unique system prompt & personality            │   │
│  │  - Optionally receives previous agent context          │   │
│  │  - Can embed [[calculator: expr]] tool calls           │   │
│  │  - Results sanitized before passing forward            │   │
│  └────────────────────────────────────────────────────────┘   │
│                                                               │
│  ┌────────────────────────────┐  ┌──────────────────────────┐ │
│  │  Calculator Tool           │  │  SQLite DB               │ │
│  │  - AST-based safe eval     │  │  workflows table         │ │
│  │  - Whitelisted ops only    │  │  agent_jobs table        │ │
│  │  - No imports/builtins     │  │  tasks table (Phase 1)   │ │
│  └────────────────────────────┘  └──────────────────────────┘ │
└───────────────────────────────────────────────┬───────────────┘
                                                │ HTTPS
                                                ▼
                                     ┌──────────────────┐
                                     │   OpenAI API     │
                                     │  (gpt-4o-mini)   │
                                     └──────────────────┘
```

## Workflow States (Phase 2)

```
pending → orchestrating → awaiting_approval → approved → running → completed
                                                                 ↘ failed
```

Agent job states:
```
pending → running → completed
                 ↘ failed
                 ↘ skipped   (when a prior job failed)
```

## Human Approval Flow (Phase 2)

```
1. User submits goal in Orchestration Dashboard
2. Backend creates Workflow (pending) + dispatches WorkflowRunner in background
3. WorkflowRunner calls OrchestratorAgent → generates plan
4. Workflow status set to "awaiting_approval", plan stored in DB
5. Frontend polls GET /workflows/{id} every 2.5s
6. When status = "awaiting_approval", WorkflowView shows plan preview + Approve button
7. User clicks Approve → Frontend calls POST /workflows/{id}/approve
8. WorkflowRunner (polling DB every 1s) detects "approved" → resumes execution
9. Each agent job runs sequentially; frontend shows real-time status updates
10. On completion: WorkflowView shows success banner with all agent outputs
```

## Security Controls (Phase 2)

All Phase 1 controls remain active, plus:
- Calculator uses AST-based evaluation — no `eval()`, no imports, no builtins
- Agent context passing: previous output sanitized (HTML stripped, injection markers removed, truncated to 3000 chars)
- Agent inputs sanitized to prevent prompt injection
- Human approval hook prevents autonomous execution without user consent
- Agent configs stored in code (not DB) — not modifiable at runtime by users

## File Structure

---

## Phase 3 Architecture — Domain Use Cases & Deliverables Center

```
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                                 Browser (React 18 + Vite)                                │
│  Dashboard    │  Orchestration     │  Deliverables Center  │  Knowledge Hub  │ AgentOps  │
│  - Metrics    │  - Flagship Demos  │  - Artifact Browser   │  - Doc Ingest   │ - Telemetry
│  - Projects   │  - Domain Roster   │  - ZIP / PDF download │  - File Upload  │ - Tokens  │
│  - Workflows  │  - Live Polling    │  - In-line Previews   │  - RAG Tester   │ - Latency │
└───────────────────────────────────────────┬─────────────────────────────────────────────┘
                                            │ HTTP (Vite proxy → localhost:8000)
                                            ▼
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                              FastAPI Backend Service (v0.3.0)                            │
│                                                                                         │
│  /api/v1/tasks        /api/v1/workflows    /api/v1/projects                             │
│  /api/v1/knowledge    /api/v1/traces       /health                                      │
│                                                                                         │
│  ┌──────────────────────────────────────────────────────────────────────────────────┐   │
│  │                              WorkflowRunner Engine                                │   │
│  │  - OrchestratorAgent: Decomposes goal into specialized subtasks                  │   │
│  │  - Human-in-the-Loop: Awaiting approval gate before agent execution              │   │
│  │  - Sequential Agent Pipeline with shared state & context passing                 │   │
│  │  - Telemetry & Tracing: Records start, complete, token usage, latency            │   │
│  │  - Automatic Deliverable Packager at completion                                  │   │
│  └──────────┬───────────────────────────────┬─────────────────────────────┬─────────┘   │
│             │                               │                             │             │
│             ▼                               ▼                             ▼             │
│  ┌──────────────────────┐      ┌─────────────────────────┐   ┌───────────────────────┐  │
│  │ Domain Agents (15)   │      │ Knowledge Store (RAG)   │   │ Deliverables Center   │  │
│  │ 🖥️ FrontendDev       │◄────►│ - ChromaDB vector store │   │ - Generator (ZIP/PDF) │  │
│  │ ⚙️ BackendDev        │      │ - FastLocalEmbedding    │   │ - Packager by domain  │  │
│  │ 🗄️ DatabaseDev       │      │   (offline & reliable)  │   │   (dev, biz, ops)     │  │
│  │ 🧪 QA Tester         │      │ - Ingest & semantic     │   │ - Anti-traversal safe │  │
│  │ 📊 MarketResearcher  │      │   search API            │   │   file downloads      │  │
│  │ 💰 FinancialAnalyst  │      └─────────────────────────┘   └───────────┬───────────┘  │
│  │ 🗺️ StrategyPlanner   │                                                │              │
│  │ 🎤 PitchDesigner     │      ┌─────────────────────────┐               │              │
│  │ 📡 WorkflowMonitor   │      │ SQLite Database         │               ▼              │
│  │ 🔍 OutputEvaluator   │      │ - projects              │   ┌───────────────────────┐  │
│  │ + Phase 2 agents     │      │ - deliverables          │   │ Local Filesystem Disk │  │
│  └──────────────────────┘      │ - knowledge_documents   │   │ ./deliverables/       │  │
│                                │ - agent_traces          │   │ ./chroma_store/       │  │
│                                │ - workflows & tasks     │   └───────────────────────┘  │
│                                └─────────────────────────┘                              │
└───────────────────────────────────────────┬─────────────────────────────────────────────┘
                                            │ HTTPS
                                            ▼
                                 ┌────────────────────┐
                                 │    OpenAI API      │
                                 │   (gpt-4o-mini)    │
                                 └────────────────────┘
```

## Phase 3 Domain Capabilities

1. **Autonomous Development Team**:
   - Decomposes software requests into frontend, backend, database schema, and test suites.
   - Extracts individual code files from agent responses.
   - Packages deliverables into `source_code.zip`, `architecture_and_docs.md`, `architecture_report.pdf`, and `test_report.md`.

2. **Business Intelligence & Startup Launch**:
   - Generates market research with TAM/SAM/SOM sizing and competitor analysis.
   - Financial model with 3-year P&L, unit economics (CAC, LTV), and JSON structured data.
   - 90-day launch plan and 12-slide investor pitch deck.
   - Packages deliverables into `BusinessPlan.pdf`, `MarketResearch.md`, `FinancialModel.json`, and `PitchDeck.md`.

3. **Knowledge Hub & Retrieval-Augmented Generation (RAG)**:
   - Chunking (500 chars, 50 char overlap) and semantic embedding via ChromaDB with `FastLocalEmbedding`.
   - Automatic RAG context injection for research and financial agents.
   - Web UI for document upload and live semantic search testing.

4. **Deliverables Center**:
   - Central repository for all generated project files.
   - Direct download links with path traversal security protections.
   - In-app preview for Markdown, JSON, and text deliverables.

5. **AgentOps Observability**:
   - Execution trace recording for every agent step.
   - Token consumption tracking (prompt + completion) and latency measurements.
   - AgentOps dashboard with aggregated metrics and payload inspectors.

---

## Phase 4 Architecture — Production Hardening & Enterprise Features

```
                          ┌───────────────────────────────────────────┐
                          │   Load Balancer / K8s Ingress (TLS)       │
                          └─────────────────────┬─────────────────────┘
                                                │
           ┌────────────────────────────────────┴────────────────────────────────────┐
           ▼                                                                         ▼
┌─────────────────────────────┐                                       ┌─────────────────────────────┐
│ React SPA (Nginx)           │                                       │ FastAPI Backend Pods (HPA)  │
│ - Enterprise Admin Console  │                                       │ - JWT Auth & SSO Status API  │
│ - Agent Marketplace         │                                       │ - Workspace RBAC Middleware │
│ - Notifications & Workspace │                                       │ - Rate Limiter & Guardrails │
│   Switcher + i18n (EN/ES/FR)│                                       │ - Prometheus /metrics       │
└─────────────────────────────┘                                       └──────┬───────────┬──────────┘
                                                                             │           │
                         ┌───────────────────────────────────────────────────┘           │
                         ▼                                                               ▼
          ┌──────────────────────────────┐                             ┌──────────────────────────────┐
          │ PostgreSQL (Primary + Alembic│                             │ Redis Stream + Worker     │
          │ - Multi-tenant workspace_id  │                             │ - Consumer-group dispatch   │
          │ - WorkflowCheckpoints        │                             │ - Ack / stalled-job reclaim      │
          │ - SHA-256 AuditLogs          │                             └──────────────────────────────┘
          │ - Fernet EncryptedSecrets    │
          └──────────────────────────────┘
```

### Key Phase 4 Capabilities

1. **Multi-Tenancy & RBAC (`app/security/auth.py`, `app/routers/workspaces.py`)**:
   - Organizations (`OrganizationModel`) and isolated Workspaces (`WorkspaceModel`).
   - Workspace membership roles (`admin > editor > reader`) enforced across Tasks, Workflows, Projects, Knowledge Hub, Traces, Governance, and Ops endpoints via `X-Workspace-ID` + JWT Bearer tokens.
   - Parameterized `REQUIRE_AUTH` flag: seamless local demo mode (`false`) or strict enterprise authentication (`true`).
2. **Security & Compliance (`app/security/`)**:
   - **Encryption at Rest** (`encryption.py`): Fernet (AES-128-CBC + HMAC-SHA256) encrypts workspace integration secrets before database persistence.
   - **Immutable Audit Trail** (`audit.py`): Append-only `AuditLogModel` where every record hashes `prev_hash + fields` with SHA-256, verified via `GET /api/v1/governance/audit/verify`.
   - **AI Output Guardrails & Policy Enforcement** (`guardrails.py`): Blocks leaked API keys and destructive shell/SQL output patterns, redacts PII/secrets in traces, enforces workspace approved LLM lists, and applies sliding-window per-workspace rate limiting.
3. **Durable Execution & Model Versioning (`workflow_runner.py`, `routers/governance.py`)**:
   - Saves step-level `WorkflowCheckpointModel` snapshots after every completed agent step and resumes interrupted/failed workflows from the last saved step via `POST /api/v1/workflows/{id}/resume`.
   - Per-agent provider/model/version overrides (`AgentModelConfigModel`) allowing "Engineer's Choice" per role.
   - Google authorization-code login uses PKCE, provider-scoped signed short-lived state cookies, issuer/signature/nonce checks, and one-time exchange tickets. Provider identities are stored separately from Aether user accounts. The active workspace exposes Google sign-in only; Microsoft and generic OIDC hooks remain dormant, and SAML is status-only.
4. **Scalability, Monitoring & Cloud IaC**:
   - Alembic migrations (`backend/alembic/`), PostgreSQL + Redis Stream worker production stack (`docker-compose.prod.yml`), Prometheus + Grafana scrape config (`infra/monitoring/prometheus.yml`), Kubernetes templates (`infra/k8s/`), and Terraform S3/RDS/VPC IaC (`infra/terraform/`). Kubernetes templates require cluster-specific secrets, PostgreSQL, a ReadWriteMany storage class, published images, and the prerequisite → migration Job → app deployment order.

