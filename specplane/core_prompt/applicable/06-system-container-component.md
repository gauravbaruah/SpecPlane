---
section: 06-system-container-component
canonical: ../specplane_schema_prompt_v9.2.2.md
---

# Applicable: System, container, and component specs: implements, uses, planning, implementation

Load this file for the task in the [loading contract](README.md). Do not load the full master prompt unless you are changing the schema itself or the user asks for the complete reference.

Canonical source: `../specplane_schema_prompt_v9.2.2.md` (same content, one file).

---

# ============================================
# SYSTEM / CONTAINER / COMPONENT SPEC
# ============================================

# (meta + changelog — see Shared Meta Block above; add type and domain fields per the table)

# ── VALID level + type COMBINATIONS ────────────────────────────────
# level: "capability"   → no type or domain field
# level: "foundation"   → no type or domain field
# level: "system"       → type: "system"
# level: "container"    → type: "container"
# level: "component"    → type: one of:
#
#   Non-AI types (no ai_config block):
#     component     Generic logical unit. Use when the piece doesn't fit widget or service —
#                   e.g., a state manager, a route guard, a data transformer.
#     widget        A self-contained UI element rendered in the frontend.
#                   Use when domain is "frontend" and the unit has its own visual contract.
#     service       A backend unit with its own lifecycle, API surface, or data ownership.
#                   Use when the unit is independently deployable or has clear API boundaries.
#
#   AI-native types (require ai_config block):
#     agent         → requires ai_config (role, tools, memory, handoffs)
#     tool          → requires ai_config (computation_type, output_contract, call_sites)
#     workflow      → requires ai_config (pattern, nodes, edges, state_schema)
#     tool_registry → requires ai_config (provides_discovery, mcp_compatible)
#     state_store   → requires ai_config (persistence, access_pattern)
#     evaluator     → requires ai_config (eval_type, target, scoring_method, threshold; optional v9.2.1 mode, dataset_ref, seed_sources, metrics, regression_gate, sample_rate)
#     guardrail     → requires ai_config (scope, policy, enforcement, fail_mode; optional targets, circuit_breaker, privacy_foundation)
#     harness       → requires ai_config (sandbox, permissions, context_budget, hooks; optional tool_policy, mcp_servers)
#     loop          → requires ai_config (termination_criteria, max_turns; optional budget, compaction, escalation, feedback_flywheel)
# ───────────────────────────────────────────────────────────────────

# ── NEW in v9.0.0 ──────────────────────────────────────────────────
# Declare which capabilities this container or component implements.
# Added by engineering when realized_by is populated in the capability spec.
# A component may implement more than one capability.
# Bidirectional: adding a capability ID here REQUIRES adding this component's ID to realized_by.components in the capability spec.
implements:
  - ""    # e.g., "capability.authentication"
          # e.g., "capability.onboarding"

# Declare which foundations this container or component builds on.
# Used for traceability: find all components affected by a foundation change.
# Bidirectional: adding a foundation ID here REQUIRES adding this component's ID to used_by.components in the foundation spec.
uses:
  - ""    # e.g., "foundation.design_system"
          # e.g., "foundation.api_conventions"
          # e.g., "foundation.accessibility"

# ============================================
# REFS - Central Resource Registry
# ============================================
# For refs used in diagrams ({{refs.<id>.<field>}}): url or path must be non-empty
# so the reference is resolvable. External resources use url; local files use path.
refs:
  - id: ""
    type: "design|ticket|doc|image|video|dataset|api|prompt|spec|incident|postmortem|other"
    # prompt     → system prompts, BAML functions, output schemas
    # spec       → links to another SpecPlane spec file (including capability specs)
    # incident   → links to a production incident that informed or changed this spec
    # postmortem → links to a post-mortem action item that resulted in a spec change
    title: ""
    url: ""
    path: ""
    owner: ""
    version: ""
    status: "active|deprecated|archived"
    last_updated: "YYYY-MM-DD"
    access: "public|internal|restricted"
    tags: []
    notes: ""
    related_refs: []
    width: 0
    height: 0
    start_time: "0:00"
    duration: "0:00"

# ============================================
# C4 ARCHITECTURE (Level-Specific)
# ============================================

# ─────────────────────────────────────────
# When level="system"
# ─────────────────────────────────────────
system_context:
  actors: []
  # Each item may be a plain string (v9.1.0) or a rich 3P boundary contract mapping (v9.2.0).
  # Containers/components may reference external system IDs in dependencies.external / communication / integrations.
  external_systems: []
    # - id: "stripe_billing"
    #   name: "Stripe Billing"
    #   auth: "api_key_secret_manager"
    #   scopes: ["charges:write", "webhooks:read"]
    #   test_vs_live: "separate test/live keys per environment"
    #   rate_limit: "100 req/s"
    #   timeout_s: 10
    #   retry: "exponential backoff, max 3 on 429/5xx"
    #   failure_mode: "fail_closed"   # fail_open | fail_closed | degraded
    #   webhook_verification: "HMAC-SHA256 Stripe-Signature header"
    #   idempotency: "Idempotency-Key header per charge"
    #   pii_egress: ["customer_email", "billing_address"]
    #   owner_component: "component.billing_adapter"
  system_boundaries: []
  capabilities: []    # capability meta.ids this system enables
                      # e.g., ["capability.authentication", "capability.data_analytics"]

relationships:
  contains: []
  integrates_with: []

# ─────────────────────────────────────────
# When level="container"
# ─────────────────────────────────────────
container_architecture:
  # Recognized types (v9.2.0):
  #   web_app | api_service | worker | cli | mobile_app | data_model | agentic_backend | evaluations
  type: ""
  technology_stack: []
  deployment_unit: ""
  data_stores: []
  communication: []
  # Optional (v9.2.0): Runtime resources owned at container scope (also accepted under implementation.resources)
  resources: []
    # - name: "db_connection_pool"
    #   kind: "connection_pool"
    #   init: "eager"          # lazy | eager
    #   bounds: "min=2, max=20"
    #   failure_mode: "fail_closed"
    #   teardown: "drain active queries within 10s on SIGTERM"
  # Optional (v9.2.2): Infrastructure and topology assumptions the container depends on
  # (each item may be a non-empty string or a mapping with assumption and optional name/fail_mode/affects_components)
  runtime_assumptions: []
    # - "Ingress terminates behind 1 proxy hop (direct Cloud Run); rightmost X-Forwarded-For IP is client IP"
    # - name: "fail_fast_env"
    #   assumption: "Required production env vars (DATABASE_URL, MEDIA_BUCKET) must be present at boot"
    #   fail_mode: "fail_fast"   # fail_fast | fail_closed | degraded | advisory
    #   affects_components: ["component.config_loader"]

relationships:
  contains: []
  depends_on: []
  used_by: []
  integrates_with: []

# Optional (v9.2.0) on container specs (same shapes as component implementation.*):
# technical_constraints: {}
# observability: {}
# rollout: {}
# diagrams:
#   - type: "container|sequence|flowchart"
#     diagram_role: "user_interaction|info_trust_boundary|data_persistence"
#     title: ""
#     mermaid: ""

# ─────────────────────────────────────────
# When level="component"
# ─────────────────────────────────────────
# Full planning + implementation sections below

# ============================================
# PHASE 1: PLANNING (PM Focus)
# ============================================
planning:
  user_flows:
    flow_ref: ""   # optional capability flow id this realization sliver belongs to
    actions: []
    success: []
    errors: []
    # Do not copy capability journey/lifecycle tables here. Components realize pieces.

  analytics:
    # ── ANALYTICS vs OBSERVABILITY — where does an event belong? ───────
    # analytics   → business intent; answers PM questions; goes to Mixpanel, Amplitude, warehouse
    #               WHO did WHAT and did the product goal succeed?
    #               e.g., login_attempted, checkout_started, feature_adopted
    # observability → system health; answers engineering questions; goes to Datadog, Grafana, PagerDuty
    #               IS THE SYSTEM WORKING? latency, error rate, saturation
    #               e.g., auth_latency_ms, db_query_duration_ms, error_rate
    #
    # An event can be BOTH. login_attempted is an analytics event (PM tracks success rate)
    # AND can emit a trace span (engineer tracks latency). Put it in analytics if the PM
    # owns the question; put a corresponding metric/trace in observability if engineering owns it.
    # Do NOT duplicate the same event definition in both sections — reference, don't repeat.
    # ────────────────────────────────────────────────────────────────────
    #
    # When using foundation.analytics_conventions: single-source-of-truth applies — each event
    # emitted exactly once by the owning component. Events here must align with a parent
    # capability's analytics_events[] when the implemented capability declares them (v9.2.1).
    # Sink-agnostic: declare logical destinations/sinks without coupling event semantics to a vendor SDK.
    # For confidential/regulated components, declare pii_safe on each event or use foundation.privacy_consent.
    success_metric: ""      # Link to capability success_metrics.primary this component contributes to
    target: ""
    default_destinations: []
    events:
      - name: ""            # Match capability.analytics_events[].name when implementing that capability
        when: ""
        properties: {}
        destinations: []
        pii_safe: true      # Optional (v9.2.1): boolean; must not be true when pii_fields is non-empty
        pii_fields: []      # Optional (v9.2.1): list of PII/PHI field names (prohibited when pii_safe: true)

  integrations:
    - name: ""
      purpose: ""
      type: "sdk|api|service"
      version: ""
      provider: ""
      docs_url: ""

# ============================================
# PHASE 2: IMPLEMENTATION (Design + Engineering Focus)
# ============================================
implementation:
  realization:
    # Repo-relative file/directory paths owned primarily by this component (for context/reconcile/check_sync)
    paths: []
    # Optional (v9.2.2): Repo-relative paths of shared runtime files co-realized by multiple sibling components.
    # Coverage for a shared_paths entry is satisfied in check_sync when at least one owning component is covered.
    shared_paths: []

  interface:
    capabilities: []
    inputs: []
    outputs: []
    side_effects: []

  # Each item in apis / events / states may be a string (v9.1.0) or a structured mapping (v9.2.0):
  #   apis:   {name, method, path, request_schema, response_schema, auth}
  #   events: {name, payload_schema, producer, consumers}
  #   states: {name, schema, persistence, owner}
  contracts:
    apis: []
    events: []
    states: []
    data_models: {}

  # Optional (v9.2.0): Runtime resources owned by this component (or container)
  resources: []
    # - name: "oauth_jwks_cache"
    #   kind: "in_memory_cache"
    #   init: "lazy"           # lazy | eager
    #   bounds: "max 64 keys, TTL 15m"
    #   failure_mode: "serve stale up to 1h, else fail_closed"
    #   teardown: "clear on shutdown"

  dependencies:
    internal: []    # component meta.ids this component depends on
                    # Bidirectional: adding a component ID here REQUIRES adding this component's ID
                    # to depended_on_by.components in the target component's spec.
    external: []    # Named external services, SDKs, or APIs (not SpecPlane specs)

  depended_on_by:
    components: []  # component meta.ids that list this component in their dependencies.internal
    containers: []  # container meta.ids that list this component in their relationships.depends_on
    # Bidirectional: adding an ID here REQUIRES that spec to list this component in its
    # dependencies.internal (for components) or relationships.depends_on (for containers).
    # Used by CI to answer: "If this spec changes, what else breaks?"

  observability:
    # ── OBSERVABILITY scope ──────────────────────────────────────────────
    # Engineering-owned signals: latency, error rates, saturation, system events.
    # If it answers "is the system working?" it lives here.
    # If it answers "did the user achieve their goal?" it lives in planning.analytics.
    # Use correlation.join_key to link a technical trace to its analytics counterpart
    # (e.g., attach request_id to both the trace span and the analytics event).
    # ────────────────────────────────────────────────────────────────────
    metrics: []
    logs: []
    traces: []
    slis: []
    slos: []
    alerting:
      critical: []
      warning: []
    business_impact:
      primary_metric: ""    # The one PM metric this component most affects (link to analytics)
      dashboard_ref: ""     # Link to the product dashboard that surfaces this metric
      success_criteria: ""  # When is this component "healthy" in business terms?
    correlation:
      join_key: ""  # Shared key that joins traces to analytics events (e.g., "request_id")
      note: ""      # e.g., "Attach request_id to both auth_flow trace and login_attempted event"

  technical_constraints:
    performance:
      response_time: ""
      throughput: ""
      availability: ""
      scalability: ""
      concurrent_users: ""
    security:
      authentication: ""
      authorization: ""
      data_protection: ""
      data_classification: "public|internal|confidential|regulated"  # Must match or be stricter than the parent capability's data_classification
      compliance: ""        # Free-text note (e.g., "GDPR, SOC 2 Type II"). Machine-readable compliance fields live in compliance packs.
      threats: []
      mitigations: []
      data_retention: ""    # Retention period or policy name (e.g., "90 days", "per GDPR Article 5(1)(e)")
    technical:
      compatibility: ""
      accessibility: ""
      internationalization: ""

  validation:
    acceptance_criteria: []
    edge_cases: []
    assumptions: []
    readiness: "ready|blocked|unknown"
    open_questions: []
    # Items may be strings (legacy) or mappings. Do not add a second key.
    # - id: oq_invite_expiry
    #   question: "Do invitations expire?"
    #   raised_from: "flow.invite_member"
    #   status: "open|deferred|resolved|rejected"
    test_strategy:
      unit: ""          # Key behaviors to cover (e.g., ">90% on business logic, all error branches")
                        # Presence implies required — CI treats non-empty as "run unit tests"
      integration: ""   # Key integration paths (e.g., "auth flow with token_service and session_store")
                        # Presence implies required — CI treats non-empty as "run integration tests"
      e2e: ""           # Critical user journeys; link to Playwright/Cypress (web) or Maestro (Flutter/mobile) spec files
                        # Presence implies required — CI treats non-empty as "run E2E tests"
      performance: false  # Set true for latency-sensitive or high-throughput components
                          # Cannot be inferred from prose — this is the explicit load/perf test gate
      # Security test requirement is inferred from data_classification — no separate flag needed:
      # data_classification: "confidential" or "regulated" → CI requires security testing
      # Note: contract_testing, chaos_testing, accessibility_testing live in the QA Pack extension.

  rollout:
    strategy: "immediate|blue_green|canary|feature_flag|dark_launch"
    # immediate   — deploy all-at-once; fast but no blast-radius control
    # blue_green  — full traffic switches after parallel env validates; zero-downtime swap
    # canary      — incremental traffic shift; requires SLO monitoring to auto-advance/rollback
    # feature_flag — ship to prod dark; flag gates exposure; decouples deploy from release
    # dark_launch  — same as feature_flag but traffic mirrors to new path without user-visible effect
    feature_flag: ""   # Required when strategy: "feature_flag" or "dark_launch"
                       # Must be the flag key as it appears in your flag management system
                       # (LaunchDarkly, Unleash, Statsig, etc.)
    rollback_trigger: ""  # Condition that triggers automated rollback
                          # When non-empty alongside an observability block, declare at least one
                          # slos, slis, metrics, or alerting signal in observability (v9.2.1)
                          # e.g., "error_rate > 1% sustained for 5min" or "p99_latency > 2s"
    # Note: per-environment config, traffic-split percentages, and flag variants
    # belong in the DevOps Pack extension — this captures intent and strategy only.
