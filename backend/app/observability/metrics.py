"""
Prometheus Metrics Exporter — Phase 4.

Defines Prometheus counters, gauges, and histograms exposed at `GET /metrics`.
"""

from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST

REQUEST_COUNT = Counter(
    "aether_http_requests_total",
    "Total HTTP requests handled by Aether Intelligence",
    ["method", "path"],
)

WORKFLOW_RUNS_TOTAL = Counter(
    "aether_workflow_runs_total",
    "Total multi-agent workflow executions by terminal status",
    ["status", "workspace_id"],
)

AGENT_EXECUTIONS_TOTAL = Counter(
    "aether_agent_executions_total",
    "Total individual agent step executions",
    ["agent_role", "status"],
)

AGENT_TOKENS_TOTAL = Counter(
    "aether_agent_tokens_total",
    "Total LLM tokens consumed by agent steps",
    ["token_type", "model"],
)

AGENT_LATENCY_SECONDS = Histogram(
    "aether_agent_latency_seconds",
    "LLM execution latency per agent step in seconds",
    ["agent_role"],
)

ACTIVE_WORKFLOWS_GAUGE = Gauge(
    "aether_active_workflows",
    "Currently running workflows",
)

LLM_PROVIDER_REQUESTS_TOTAL = Counter(
    "aether_llm_provider_requests_total",
    "Total LLM requests routed per provider and outcome",
    ["provider", "model", "status"],
)

LLM_FAILOVER_EVENTS_TOTAL = Counter(
    "aether_llm_failover_events_total",
    "Total LLM automatic failover events by failure category and outcome",
    ["from_provider", "to_provider", "failure_category", "outcome"],
)


def render_prometheus_metrics() -> tuple[bytes, str]:
    """Return (metrics_payload_bytes, content_type)."""
    return generate_latest(), CONTENT_TYPE_LATEST
