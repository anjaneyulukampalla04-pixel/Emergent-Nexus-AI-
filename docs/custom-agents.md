# Workflow-Scoped Custom Agents — Architecture, Safety & Limits

## What Is a Custom Agent in Aether Intelligence?

A **workflow-scoped custom agent** is a validated role configuration (`WorkflowCustomAgentModel`) executed by Aether Intelligence's existing LLM integration when the `OrchestratorAgent` identifies a genuine specialty gap that the built-in roster does not cover.

- It is **not** a newly trained, fine-tuned, or downloaded ML model.
- It is **strictly scoped** to the single workflow that proposed it — never added permanently to the global `AGENT_CONFIGS` / Agent Marketplace roster.

## How Custom Agents Are Proposed & Validated

1. **Planning**: `OrchestratorAgent.plan_workflow()` inspects the user's request and assigns built-in roles wherever suitable (`researcher`, `frontend_dev`, `backend_dev`, `database_dev`, `tester`, etc.).
2. **Gap Detection**: Only when a clear specialty gap exists, the planner returns structured JSON proposing up to `MAX_CUSTOM_AGENTS_PER_WORKFLOW` (`2`) custom specialists alongside existing roles (up to `5` total steps).
3. **Backend Validation (`backend/app/agents/custom_agents.py`)**: All planner output is treated as untrusted input and validated with `validate_custom_agent_proposal()`:
   - Unique workflow-scoped `role_key` (`custom_[a-z0-9_]{3,42}`) with no collision against built-in roles.
   - Bounded text lengths (`display_name` <= 80 chars, `purpose` <= 300 chars, `system_instructions` <= 2000 chars, `task_description` <= 1500 chars).
   - Non-overridable safety header (`CUSTOM_AGENT_SAFETY_PREFIX`) prepended to instructions, blocking prompt overrides or code/shell/SQL directives.

## Allowlisted Tools

Custom agents may ONLY request tools from `CUSTOM_AGENT_ALLOWED_TOOLS`:
- `calculator` (safe AST math evaluator in `app/agents/tools/calculator.py`) or `[]` (no tools).

Requests for `shell`, `python_repl`, `sql`, `http_request`, credentials, or external network tools are rejected immediately with `ValueError`. RAG access (`rag_enabled`) obeys the workflow's workspace/project isolation rules.

## Mandatory Human Approval & Rejection Gate

- Whenever a workflow contains proposed custom agents, `WorkflowRunner` **always** enters `awaiting_approval` and pauses before running any agent — even if workspace policy normally skips approval.
- Custom-agent plans are **never auto-approved** on timeout (on timeout, status becomes `approval_expired` and all jobs are skipped).
- In the Orchestration UI (`WorkflowView.tsx`), users inspect each proposed agent's **Name**, **Purpose**, **Instructions**, **Allowlisted Tools**, and **Assigned Step**, and must click **Approve & Run Agents** or **Reject Plan** (`POST /api/v1/workflows/{id}/reject`).

## Current Limits & Known Risks

- **MVP Tool Scope**: Custom agents can only use the `calculator` AST tool (or text reasoning without tools); they cannot run live tests or code sandboxes.
- **No Global Promotion**: Custom roles exist only inside their owning workflow's `workflow_custom_agents` table records.
- **Prompt Injection Risk**: Although HTML tags, common override phrases, and system prompt boundaries are enforced, LLM responses remain subject to model compliance and workspace output guardrails.
