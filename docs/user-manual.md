# Aether Intelligence — User & Operations Manual

## 1. How to Run a Project (End-to-End)

### Local Development Mode
1. Copy `backend/.env.example` to `backend/.env` and set a valid LLM provider key. Public self-registration creates reader accounts only; elevated access is assigned by an administrator.
2. Migrate the local database and optionally create its first administrator:
   ```bash
   cd backend
   alembic upgrade head
   python -m app.bootstrap_admin
   ```
   Bootstrap only succeeds while the user table is empty. Start the backend API:
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```
3. Start the frontend app:
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
4. Open `http://localhost:5173`:
   - **(Optional) Sign In / Create Workspace**: Sign in with the bootstrapped administrator, create isolated workspaces under **Teams & Workspaces**, and invite teammates with an assigned workspace role. Self-registration creates reader accounts only. Production disables public registration; create its first administrator from the backend with `python -m app.bootstrap_admin`.
   - **Ground Agents in Domain Docs**: Open **Knowledge Hub**, upload or paste specs, and test retrieval with Semantic Search.
   - **Run a Workflow**: Open **Orchestration**, submit a goal (or click a Flagship Demo), review the generated plan, and click **Approve & Run Agents**.
     Full application requests are planned as database/schema → backend/API → frontend → tester/package steps. Later engineering agents receive short earlier contracts and the latest implementation output so the generated parts can fit together.
   - **Configure AI Providers**: Open **Enterprise → AI Providers**. Workspace admins can add a provider, rotate its key, choose priority, enable/disable it, and run a connection test. Keys are masked after saving. A connection test sends one small live request and may use provider quota. Entries marked **Backend environment** are managed in `backend/.env`; workspace providers take precedence over them when priorities match.
   - **Resume After Interruption**: If a step fails (e.g., transient API outage), click **Resume from Checkpoint** in the workflow panel to pick up from the last completed step.
   - **Collect Outputs**: Visit **Deliverables** to preview Markdown/JSON reports, download individual files, upload a retained new version, or export all project files in one ZIP. Generated source packages include a tester handoff and are marked as needing review until you build and run them; AI-created code is not executed automatically by this service.

### Production Docker Compose Mode
```bash
docker compose -f docker-compose.prod.yml up --build -d
```
Includes PostgreSQL 16 (with Alembic `upgrade head`), Redis 7 Streams, FastAPI API and a separate Redis Stream workflow worker, Nginx frontend, Prometheus (`:9090`), and Grafana (`:3000`). The worker uses consumer groups, acknowledges processed messages, reclaims stalled messages, and refreshes leases during long-running workflows.

### Optional OIDC single sign-on
Google is the active company sign-in provider. Set `SSO_GOOGLE_CLIENT_ID`, `SSO_GOOGLE_CLIENT_SECRET`, and `SSO_GOOGLE_REDIRECT_URI` in the backend environment and register this callback with Google: `https://<api-host>/api/v1/auth/sso/google/callback`. Only pre-provisioned Aether accounts can authenticate, and the Google email must be verified before it can match an existing account. Store the client secret in a secure backend environment or secret manager, never in the browser or chat. Microsoft and generic OIDC hooks are not exposed in the active sign-in panel. SAML is shown as status-only and is not implemented.

### Optional email for workspace invitations
Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM_EMAIL`, and either implicit TLS (`SMTP_USE_SSL=true`) or STARTTLS (`SMTP_STARTTLS=true`) in the backend environment. Add the SMTP username/password if the relay requires authentication. Production refuses plaintext SMTP. When mail is unavailable, the UI still provides the one-time invite link and reports that delivery did not happen.

---

## 2. How to Add a New Agent

1. **Register Role Configuration**:
   Open `backend/app/agents/agent_configs.py` and add a new entry to `AGENT_CONFIGS`:
   ```python
   "legal_reviewer": {
       "role": "legal_reviewer",
       "display_name": "Legal & Compliance Reviewer",
       "emoji": "⚖️",
       "track": "security",
       "rag_enabled": True,
       "description": "Reviews contracts and policies against compliance standards.",
       "system_prompt": "You are a Legal Compliance Reviewer...",
       "tools": [],
       "can_use_context": True,
   }
   ```
2. **Automatic Discovery**:
   - `VALID_ROLES` automatically includes the new role.
   - `GET /api/v1/workflows/agents/config` and `GET /api/v1/governance/marketplace` immediately expose it in the UI **Agent Marketplace** and **Enterprise Admin → Governance & Models**.
3. **Configure Model Version (Optional)**:
   In **Enterprise → Governance & Models**, select the new role and assign a workspace-approved LLM provider, model ID, and version tag.

---

## 3. Backup & Disaster Recovery Plan

### Automated Database Backups
- **PostgreSQL**: For the existing AWS reference Terraform only, daily `pg_dump` snapshots can be uploaded to its encrypted, versioned S3 bucket. The planned Google Cloud deployment has no bucket or automated backup job provisioned yet; do not treat the AWS instructions as an active GCP backup.
  ```bash
  pg_dump -Fc "$DATABASE_URL" | gzip > backup_$(date +%Y%m%d_%H%M).dump.gz
  ```
- **Deliverables & Vector Store**: Periodically sync `./deliverables` and `./chroma_store` volumes to versioned object storage.

### Recovery Procedure (RTO / RPO)
1. Provision replacement PostgreSQL & Redis instances via `infra/terraform/` or `infra/k8s/`.
2. Restore latest `pg_dump` archive (`pg_restore`) and run `alembic upgrade head`.
3. Verify audit trail integrity via `GET /api/v1/governance/audit/verify`.
4. For any workflows left in `running` or `failed` during an outage, trigger `POST /api/v1/workflows/{id}/resume` to continue from the last persisted `WorkflowCheckpointModel`.
