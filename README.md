# Aether Intelligence

> **Phase 4 — Production hardening and enterprise capabilities (implementation in progress; production deployment still requires environment-specific setup and review).**  
> An autonomous multi-agent AI platform that transforms natural-language goals into reviewable deliverables with multi-tenant RBAC, governance guardrails, durable state checkpointing, RAG knowledge integration, and observability.

---

## Platform Capabilities (Phases 1–4)

| Phase | Status | Key Capabilities Delivered |
|-------|--------|----------------------------|
| **Phase 1** | ✅ Complete | Single-agent `TaskAgent` MVP, FastAPI REST API, SQLite persistence, React + TypeScript Workspace |
| **Phase 2** | ✅ Complete | `OrchestratorAgent` planning, 5 core agents, sequential context handoff, AST `calculator` tool, Human-Approval Gate |
| **Phase 3** | ✅ Complete | 10 domain agents (Dev, Business, AgentOps), ChromaDB RAG `Knowledge Hub`, `Deliverables Center` (`.zip`/`.pdf`/`.md`/`.json`), `AgentOps` traces |
| **Phase 4** | 🟡 In progress | Workspaces & RBAC, least-privilege registration, JWT authentication, configured Google-only sign-in in the active workspace, SMTP invitations, encrypted secrets, audit trails, governance, checkpointing, PostgreSQL migrations, Redis Stream workers, and isolated Python/JavaScript/TypeScript/Go/Java/C# validation. Live Google sign-in verification, optional CRM connectors, Google Cloud deployment, SAML, operational hardening and production validation remain. |

---

## Quick Start

### 1. Configure Environment
```bash
cp backend/.env.example backend/.env
# Edit backend/.env and set an LLM key for AI tasks. Production requires the full security configuration below.
```

### 2. Start Backend (Local SQLite or PostgreSQL)
```bash
cd backend
pip install -r requirements.txt
alembic upgrade head
# Optional: create the first local administrator before anyone registers.
python -m app.bootstrap_admin
uvicorn app.main:app --reload --port 8000
```
* API Docs (Swagger): `http://localhost:8000/docs`
* Prometheus Metrics: `http://localhost:8000/metrics`
* K8s Probes: `/health/live`, `/health/ready`
* Public self-registration creates reader accounts only; admin/editor access is granted by the bootstrap administrator through workspace membership.

### 3. Start Frontend
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

### 4. Production Stack (PostgreSQL + Redis + Prometheus + Grafana)
Before starting this stack, create `backend/.env` from the example and set production values: `ENVIRONMENT=production`, `REQUIRE_AUTH=true`, `ALLOW_SELF_REGISTRATION=false`, a unique JWT secret, a generated Fernet key, deployed HTTPS CORS/frontend origins, and the LLM/provider credentials you intend to use. Set `POSTGRES_PASSWORD` and `GRAFANA_ADMIN_PASSWORD` in the shell environment or a Compose `.env` file in the project root. Do not commit secrets.

```bash
docker compose -f docker-compose.prod.yml up --build -d
```
After the database is available, create the first administrator once from the backend directory with `python -m app.bootstrap_admin`. The command only runs when the user table is empty and prompts for the password without displaying it. The Kubernetes YAML is a deployment template: replace the deliberate secret placeholders, provide PostgreSQL and an RWX storage class, and publish the referenced images. Apply infra/k8s/aether-prerequisites.yaml, wait for PostgreSQL/Redis and storage, apply infra/k8s/aether-db-migration.yaml and wait for the Job to complete, then apply infra/k8s/aether-deployment.yaml.

---

## Key UI Pages

* **Dashboard** (`/`) — Platform overview, stats, recent workflows and tasks
* **Orchestration** (`/orchestration`) — Flagship demos, live agent panels, human approval gate, and checkpoint resume
* **Deliverables Center** (`/deliverables`) — Browse, preview, download, upload retained artifact versions, and export a project's artifacts as a ZIP. For detected software packages, Aether can queue isolated Python, Vite/TypeScript, standalone Node, Go, Java, or C# checks and retain downloadable, versioned JSON reports. Editors can request an AI repair proposal, review its diff, then approve or reject it; up to three repair candidates can be approved per project, each requiring a separate approval. Generated source still needs review and a suitable environment for its intended use. See [the validation runner guide](docs/validation-runner-v1.md) for supported project layouts and limits.
* **Knowledge Hub** (`/knowledge`) — Ingest/upload domain documents and test ChromaDB semantic RAG search
* **AgentOps** (`/agentops`) — Real-time execution traces, token usage, and latency inspection
* **Agent Marketplace** (`/marketplace`) — Browse all 17 verified agent templates across Dev, Business, Security, HR, and AgentOps tracks
* **Enterprise Admin** (`/enterprise`) — Organizations, tenant workspaces, RBAC invites (shareable links or optional SMTP email), governance policies, AI provider management and connectivity tests, model versioning, cost analytics, encrypted secrets, tamper-evident audit logs, JWT accounts, and Google sign-in using authorization code + PKCE. SAML remains status-only.

---

## Running Tests & Verification

### Backend Tests
```bash
cd backend
python -m pytest -v
```
Covers Phase 1–4 APIs, orchestrator logic, AST calculator safety, RAG Knowledge Hub, deliverable versioning/export and archive path defenses, OIDC claim/signature/PKCE/code-replay checks, TLS SMTP behavior, least-privilege registration, JWT/RBAC, multi-tenant isolation, Fernet encryption, SHA-256 audit hash-chain tamper detection, checkpoint resume, guardrails, and concurrent load testing.

### Frontend Type-Check & Build
```bash
cd frontend
npm run build
```

---

## Further Documentation
* PRD requirement-by-requirement status and outstanding evidence: [docs/requirements-traceability.md](docs/requirements-traceability.md)
* Architecture Diagrams (Phases 1–4): [docs/architecture.md](docs/architecture.md)
* Multi-Provider LLM Failover & Key Management: [docs/llm-failover-architecture.md](docs/llm-failover-architecture.md)
* Workflow-Scoped Custom Agents (Proposal, Approval, Tools & Limits): [docs/custom-agents.md](docs/custom-agents.md)
* User & Operations Manual (Adding Agents, Running Projects, Backup/DR): [docs/user-manual.md](docs/user-manual.md)
* Risks & Mitigations Report: [docs/risks-and-mitigations.md](docs/risks-and-mitigations.md)
* Kubernetes & Terraform IaC: `infra/k8s/`, `infra/terraform/`
