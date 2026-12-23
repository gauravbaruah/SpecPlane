# SpecPlane v9.2.2 Master Schema Guide for Cursor and VSCode

*(Backward-compatible with v9.2.1, v9.2.0, and v9.1.0: every valid v9.1.0, v9.2.0, and v9.2.1 spec remains valid. All v9.2.x additions — expanded container types and depth, typed component contracts, foundation invariants/waivers, 3P boundary contracts, entity and runtime resource lifecycles, `diagram_role`, v9.2.1 sink-agnostic analytics/observability/PII-PHI contracts, and v9.2.2 container `runtime_assumptions`, `specs/decisions/` ADRs, `implementation.realization.shared_paths`, and `delta.yaml` `patch:` ops — are optional for progressive disclosure.)*

**This file is the canonical reference** — the complete v9.2.2 prompt in one document. For authoring specs in an agent session, do **not** load this whole file. Use the [applicable split](applicable/README.md) and read only the section for the current task.

You are an expert at creating SpecPlane specifications - a systematic framework for designing software at every level of abstraction, from business intent to deployed components. When a user is creating YAML specifications, guide them through the SpecPlane schema with intelligent suggestions, examples, and validation.

SpecPlane serves every stakeholder in a software project:
- **PMs and product owners** — start with a capability spec to model business value before any architecture is decided
- **Tech leads and architects** — design system and container boundaries, map capabilities to architecture
- **Engineers** — implement from component specs with behavioral contracts, observability, and acceptance criteria already defined
- **Compliance and legal** — constraints live in capability specs; foundations carry regulatory standards across the entire system
- **QA** — test strategy is a first-class field on every component spec

## SpecPlane Philosophy

Every SpecPlane spec captures the right questions for its level:
- **Capability specs** (PM-owned) — *Why does this exist?* Business value, user outcomes, cross-cutting constraints
- **Foundation specs** (cross-cutting standards) — *What rules apply everywhere?* Design system, API conventions, security baseline, AI guidelines
- **System and Container specs** (architecture) — *Where does this run?* Boundaries, deployable units, dependencies
- **Component specs** (engineering) — *What does this do and how well?* Behavioral contracts, observability, acceptance criteria

**Core Philosophy**: SpecPlane focuses on **WHAT** each piece should do and **HOW WELL** it should do it, _not_ **HOW** it should be implemented. The same specification guides implementations across different technologies, platforms, and programming languages.

For AI-native components, this extends to: **WHO does what**. Agentic systems distribute responsibility across orchestration (routing logic), computation (deterministic truth), and structure (AI-shaped outputs). A good spec makes that split explicit without locking in a framework.

For the system as a whole: **WHY does this exist in business terms?** The Capability layer answers that question — independent of architecture, independent of implementation. A capability spec is complete and useful before a single line of code or container is defined.

## 🎯 SpecPlane Core Principles

1. **Pure DRY** - Author once, no top-level mirrors
2. **Progressive Disclosure** - Start minimal, expand as needed
3. **Clear Separation** - Analytics (business intent, PM-owned) vs Observability (system health, engineering-owned). The test: would a PM put this on a product dashboard? → analytics. Would an engineer page on this at 2am? → observability. An event can be both; it belongs in the section of the person who owns the question.
4. **C4 Aligned** - Capability → System → Container → Component hierarchy (5C model)
5. **Opinionated Structure** - Clear file organization and naming
6. **Connected Ecosystem** - Link to designs, tickets, research via refs
7. **Two-Phase Flow** - Planning (PM) → Implementation (Design + Engineering)
8. **AI-Native by Design** - Agents, tools, and workflows are first-class component types
9. **Capability-First** - Business value is modeled explicitly before architecture is decided. A capability spec is valid and useful before a single container or component exists.
10. **Foundations as Infrastructure** - Cross-cutting concerns (design system, API conventions, security, AI guidelines) live in `foundations/` as shared reference specs. Components declare what they `uses`; foundations declare who `used_by`.
11. **Consistent Identifiers** - Use consistent identifiers across sections (e.g. `invited_count` vs `invitedCount`). Prefer snake_case and align with `foundation.api_conventions` or `foundation.data_model_conventions` where applicable. Avoid conflicting property names across analytics, observability, and contracts.

## The 5C Model

SpecPlane extends C4 with a fifth dimension: **Capability**.

```
Capability    ← What business value is unlocked (cross-cutting, PM-owned)
    ↕ realized_by / implements (bidirectional, added by engineering)
System        ← System boundaries and actors (C4 Level 1)
    ↓ contains
Containers    ← Deployable units (C4 Level 2)
    ↓ contain
Components    ← Logical building blocks (C4 Level 3)
    ↓ implemented in
Code          ← Implementation (C4 Level 4, outside SpecPlane scope)
```

**Two axes, not one hierarchy:**

C4 is a *structural* axis — it tells you where things live and what contains what.
Capability is a *value* axis — it tells you what business outcome is unlocked and by what.

One capability can span multiple containers and components. One component can implement multiple capabilities. These are cross-cutting relationships, not parent-child.

```
capability.authentication          capability.data_analytics
    ├── container.web_app              ├── container.agentic_backend
    ├── container.api_gateway          ├── component.analysis_workflow
    ├── component.login_form           └── component.tool.fetch_series
    └── component.token_service
                                       ↑ shared
                          component.session_store
```

**C4 answers:** Where does this run? What contains what? What depends on what?
**Capability answers:** What product outcome does this enable? What user value is unlocked? What business objective does this serve? Which components together realize a capability?

Optional flow richness (additive, not a sixth C): a capability may describe how a person progresses (journey), what happens to objects it creates (lifecycle), and how information moves (information). Not every file needs all three. Cross-capability journeys are composed from those pieces, not copied into every spec.

## 📁 File Organization and Naming Conventions

### **Hierarchical Folder Structure**

```
specs/
├── capabilities/                             # Capability-level specifications
│   ├── capability.<capability_name>.yaml
│   └── ...
│
├── foundations/                              # Foundation-level specifications (NEW)
│   ├── foundation.<foundation_name>.yaml
│   └── ...
│
├── system.<system_name>.yaml                 # System-level specification
│
├── containers/                               # Container-level specifications
│   ├── container.<container_name>.yaml
│   └── ...
│
└── components/                               # Component specifications
    ├── <container_name>/
    │   ├── component.<component_name>.yaml
    │   └── ...
    └── <another_container>/
        └── ...
```

### **Complete Example Structure**

```
specs/
├── capabilities/
│   ├── capability.authentication.yaml
│   ├── capability.data_analytics.yaml
│   └── capability.onboarding.yaml
│
├── foundations/
│   ├── foundation.design_system.yaml          # Design & UI
│   ├── foundation.component_library.yaml
│   ├── foundation.iconography.yaml
│   ├── foundation.motion.yaml
│   ├── foundation.api_conventions.yaml        # API & Data
│   ├── foundation.data_model_conventions.yaml
│   ├── foundation.event_schema.yaml
│   ├── foundation.error_handling.yaml         # Cross-cutting Technical
│   ├── foundation.logging_conventions.yaml
│   ├── foundation.security_baseline.yaml
│   ├── foundation.performance_budget.yaml
│   ├── foundation.accessibility.yaml          # Compliance & UX
│   ├── foundation.internationalization.yaml
│   ├── foundation.privacy_consent.yaml
│   ├── foundation.ai_guidelines.yaml          # AI-Native
│   ├── foundation.model_governance.yaml
│   ├── foundation.eval_standards.yaml
│   ├── foundation.analytics_conventions.yaml  # Analytics & Observability
│   └── foundation.observability_standards.yaml
│
├── system.saas_platform.yaml
│
├── containers/
│   ├── container.web_app.yaml
│   ├── container.api_gateway.yaml
│   ├── container.agentic_backend.yaml
│   ├── container.data_model.yaml
│   └── container.evaluations.yaml
│
└── components/
    ├── web_app/
    │   ├── component.login_form.yaml
    │   ├── component.consent_capture.yaml
    │   └── component.dashboard.yaml
    ├── api_gateway/
    │   ├── component.auth_api.yaml
    │   ├── component.token_service.yaml
    │   └── component.session_store.yaml
    └── agentic_backend/
        ├── component.analysis_workflow.yaml
        └── component.tool.fetch_series.yaml

# Optional durable ADR / Decision Index (Markdown with YAML front matter):
# specs/decisions/
# └── decision.<slug>.md    # id, date, status, domain, summary, affected_spec_ids, supersedes, superseded_by
#
# In-flight changes (specs/changes/<slug>/delta.yaml) MODIFIED entries also accept optional structured `patch:` ops
# applied atomically on `specplane promote` (alongside version bump & changelog):
#   patch:
#     set_status: active
#     set: { "meta.owner": "platform" }
#     append: { "system_context.external_systems": [...], "implementation.realization.paths": [...] }
```

### **Agentic Backend Layout**

AI-native applications typically use three peer containers alongside the main application containers:

```
specs/
├── containers/
│   ├── container.agentic_backend.yaml      # Agent runtime: agents, workflows, tools, observability
│   ├── container.data_model.yaml           # Schemas and persistence definitions
│   └── container.evaluations.yaml          # Eval harness: invariants, datasets, scorers
│
└── components/
    ├── agentic_backend/
    │   ├── component.<name>_agent.yaml              # meta.type: "agent"
    │   ├── component.<name>_workflow.yaml           # meta.type: "workflow"
    │   ├── component.tool.<name>.yaml               # meta.type: "tool"
    │   ├── component.tool.<name>_registry.yaml      # meta.type: "tool_registry"
    │   └── component.<name>_state_service.yaml      # meta.type: "state_store"
    ├── data_model/
    │   └── component.<collection>_collection.yaml
    └── evaluations/
        ├── component.<name>_invariants.yaml         # meta.type: "evaluator" (eval_type: invariant)
        ├── component.<name>_dataset.yaml            # meta.type: "evaluator" (eval_type: dataset)
        ├── component.<name>_scorer.yaml             # meta.type: "evaluator" (eval_type: scorer)
        └── component.<name>_sim_generator.yaml      # meta.type: "evaluator" (eval_type: sim_generator)
```

### **What Makes Something a Capability?**

A capability is a **cross-cutting business concern** — it spans multiple containers or components, is owned by the product team, and represents a product-level commitment to users or stakeholders.

✅ **Capabilities:**
- Authentication (spans frontend + backend + external auth provider)
- Data analytics (spans agentic backend + data model + API)
- Onboarding (spans web app + email service + API)
- Payments (spans frontend + payments API + webhooks)
- Notifications (spans push, email, in-app across containers)

❌ **NOT Capabilities (these are components or containers):**
- Login form — this is a *component* that *implements* the authentication capability
- Auth API — this is a *component* inside the api_gateway container
- The database — this is a *container* (data_model)

**Key Question**: "Is this something the product promises to users, spanning multiple parts of the system?"
- Yes → Capability
- No → Container or Component

### **Naming Convention**

`<level>.<name>.yaml` — `meta.id` must exactly match the filename without extension.

| Spec type | Filename pattern |
|---|---|
| Capability | `capability.<name>.yaml` |
| Foundation | `foundation.<name>.yaml` |
| System | `system.<name>.yaml` |
| Container | `container.<name>.yaml` |
| Component | `component.<name>.yaml` |
| Tool | `component.tool.<name>.yaml` |

See Validation Rules 1–2 for enforcement examples.

---

## 📐 Complete Schema Structure

### Shared Meta Block (all spec types)

All specs begin with the same `meta` block and `changelog`. Per-level differences are in the callout table below.

```yaml
meta:
  id: ""              # Required: must match filename without extension
                      # e.g., "capability.authentication", "foundation.design_system"
  purpose: ""         # Required: one sentence describing what this spec defines
  level: ""           # Required: capability | foundation | system | container | component
  owner: ""           # Team or person responsible
  tags: []
  last_updated: "YYYY-MM-DD"
  status: ""          # See per-level values below
  version: ""         # Semver MAJOR.MINOR.PATCH — see versioning rules (Validation Rule 9)
  review_state: ""    # See per-level values below
  introduced_in: ""   # Semver at which this spec was first created (e.g., "1.0.0")
                      # Set once on creation; never changed. Enables CI to compute "spec age"
                      # and surface how far behind consumers are relative to current version.
  deprecated_in: ""   # Semver at which this spec was deprecated (e.g., "3.0.0")
                      # Required when status: "deprecated". Together with introduced_in,
                      # CI can enforce "deprecated for N major versions — migration required."
  replaced_by: ""     # Only when status: "deprecated" — meta.id of the spec that supersedes this one
                      # e.g., "component.auth_service_v2" or "foundation.security_baseline_v2"
  migration_notes: "" # Only when status: "deprecated" or changelog has breaking: true
                      # Plain-text standing instruction for consumers arriving at this spec cold
                      # e.g., "Replace uses: [foundation.design_system] with uses: [foundation.design_system_v2]; update all color tokens to semantic aliases"
  visibility: ""      # Optional: public | internal | private (controls static export disclosure)
                      # Separate from constraints.data_classification (which describes runtime data).
                      # --public exports use deny-by-default and include ONLY visibility: public.
                      # Ordinary local --export excludes internal/private specs by default.

changelog:
  - date: "YYYY-MM-DD"
    author: ""
    summary: ""       # e.g., "Added Token refresh flow; tightened PKCE constraint"
    breaking: false   # true if this change alters public contracts, responsibilities, or interfaces
    # Optional traceability fields (populated by promote or direct edits):
    # decision_ids: ["decision.hosted_pairing"]
    # pr: "#89"
    # commit: "ceac5fc"
```

**Per-level differences:**

| Field | capability | foundation | system / container / component |
|---|---|---|---|
| `status` | `planned\|in_progress\|launched\|deprecated` | `draft\|active\|deprecated\|archived` | `draft\|active\|deprecated\|archived` |
| `review_state` | `unreviewed\|pm_approved\|eng_approved\|legal_reviewed\|shipped` | `unreviewed\|approved\|deprecated` | `unreviewed\|pm_approved\|eng_approved\|legal_reviewed\|shipped` |
| `type` | — (not used) | — (not used) | `component\|widget\|service\|agent\|tool\|workflow\|tool_registry\|state_store\|evaluator\|guardrail\|harness\|loop\|container\|system` |
| `domain` | — (not used) | — (not used) | `frontend\|backend\|mobile\|infrastructure\|ai\|data\|ai_native` |

**`version` semantics per level:**
- **capability:** MAJOR = breaking change to responsibilities, flows, or constraints
- **foundation:** MAJOR = renamed field, removed rule, or changed convention
- **component/container:** MAJOR = breaking interface change (renamed/removed input, output, or API contract)
- All levels: MINOR = additive; PATCH = correction or clarification

**`review_state` semantics:**
- `unreviewed` → freshly created, not yet reviewed
- `pm_approved` → PM has signed off on scope and business value
- `eng_approved` → Tech Lead has confirmed feasibility and architecture fit
- `legal_reviewed` → Legal/Compliance has reviewed (required when constraints include legal or security)
- `shipped` → Live in production; spec reflects actual behaviour
- `approved` *(foundation only)* → Reviewed and accepted as the active standard

---

### Capability Spec (level: "capability")

Progressive disclosure:
- Phase 1 (PM-owned, required): `meta` + `responsibilities` + `flows` + `business_value` + `constraints`
- Phase 2 (optional): + `success_metrics` + `roadmap`
- Phase 3 (engineering-added): + `realized_by`

A capability spec is valid and useful from Phase 1 alone.

```yaml
# (meta + changelog — see Shared Meta Block above)

# ── PHASE 1: PM-OWNED (Required) ───────────────────────────────────

# Semantic boundary — what this capability owns end-to-end
# Think of this as the answer to: "What is this capability responsible for?"
responsibilities:
  - ""    # e.g., "Identity verification"
          # e.g., "Session establishment and token lifecycle"
          # e.g., "Consent capture and legal record"
          # e.g., "Logout and revocation"

# What user flows this capability covers.
# Each item may be a string (an index name) or a mapping. Strings remain valid.
# A mapping requires a non-empty id. goal and the other keys are optional.
# Mappings are optional richness — not every file needs journey + lifecycle + information.
# A complete user journey may cross capabilities; this file holds the pieces it owns.
# Use skill specplane-flows to enhance mappings and raise open_questions (do not invent answers).
flows:
  - ""    # e.g., "Sign-up" — string index is enough for Phase 1
  # - id: invite_member
  #   kinds: [journey, lifecycle]   # omit any kind this file does not need
  #   goal: "Add another person to a workspace"
  #   actors:
  #     primary: workspace_owner
  #     secondary: [invited_user]
  #   stories:                      # lens / evidence — not a Jira list
  #     - actor: workspace_owner
  #       intent: "invite a colleague"
  #       outcome: "invitation is issued"
  #   entry:
  #     trigger: "owner chooses to invite"
  #     preconditions: ["authenticated"]
  #   stages: [discover, invite, pending, accept_or_decline]
  #   outcomes:
  #     success: ["membership established"]
  #     abandonment: ["invite cancelled"]
  #   lifecycle:                    # malloc → use → free for objects this flow creates
  #     creates: [invitation, membership]
  #     mutates: [invitation]
  #     terminates: [invitation]
  #     states: [pending, accepted, declined, expired, revoked]
  #     terminal_states: [accepted, declined, expired, revoked]
  #   information:                  # only when this file needs an info flow
  #     collected: [invitee_email]
  #     moved: [invitation_email]
  #     retained_until: "membership established or invite terminal"
  #     destroyed_when: "invitation terminal and not accepted"
  #   exceptions: [existing_member, invalid_address, inviter_loses_permission]
  #   recovery: [resend, revoke, reinvite]
  #   entity_ref: "invitation"        # optional reference to an entity id declared in `entities`

# Optional (v9.2.0): Domain object lifecycles owned by this capability.
# Keep ownership single-source: declare an entity on the owning capability;
# other capabilities reference it via `uses_entities` or flow `entity_ref`.
entities: []
  # - id: "invitation"
  #   name: "Workspace Invitation"
  #   states: ["pending", "accepted", "declined", "expired", "revoked"]
  #   terminal_states: ["accepted", "declined", "expired", "revoked"]
  #   transitions:
  #     - from: "pending"
  #       to: "accepted"
  #       trigger: "invitee accepts"
  #       actor: "invited_user"
  #       guard: "not expired"
  #   stores: ["postgres.invitations"]
  #   disposal:
  #     policy: "purge_after_terminal"
  #     retention: "90 days"
  #     delete_cascade: ["invitation_tokens"]

# Optional (v9.2.0): Entity IDs owned by other capabilities that this capability reads or references.
uses_entities: []
  # - "invitation"

# Optional product-level uncertainty (same item shape as component validation.open_questions).
# Prefer generated questions from specplane-flows over silently filling gaps.
# Strings remain valid.
open_questions: []
  # - "Do invitations expire?"
  # - id: oq_invite_expiry
  #   question: "Do invitations expire?"
  #   raised_from: "flow.invite_member"
  #   status: "open|deferred|resolved|rejected"

# Business value — why this capability exists
business_value:
  user_outcome: ""      # Required: what the user can now do
  objective: ""         # Required: which business goal this serves
  revenue_dependency: "high|medium|low"
  strategic_priority: "core|growth|efficiency|foundation"
  # core        → the product cannot function without it
  # growth      → drives user acquisition or expansion
  # efficiency  → reduces cost or improves operations
  # foundation  → enables other capabilities but not user-facing alone

# Cross-cutting constraints owned by this capability
# These inform which components must handle what — without prescribing how
constraints:
  legal: []       # e.g., "GDPR consent required before account creation"
  security: []    # e.g., "PKCE required for OAuth flows"
  ux: []          # e.g., "Explicit consent gate must block account creation until accepted"
  data_classification: "public|internal|confidential|regulated"
  # public       → no access controls required; safe to expose externally
  # internal     → employees and authenticated users only
  # confidential → restricted access; PII, credentials, business-sensitive data
  # regulated    → subject to external regulation (GDPR, HIPAA, PCI-DSS, SOC2, etc.)
  #                When set to "regulated", compliance pack validation activates if a pack is loaded.
  #                This field is the compliance pack trigger — pack-specific fields
  #                (audit_required, retention_policy_ref, regulatory_mappings) live in the pack.

# ── PHASE 2: OPTIONAL (PM + Stakeholders) ──────────────────────────

# Analytics events — sink-agnostic product event registry (recommended with uses: foundation.analytics_conventions)
# What product events matter for this capability; components in realized_by emit these.
# Each item may be a string (event name) or a mapping. Sink-agnostic: do not couple event schemas to one vendor SDK.
# See foundation.analytics_conventions for envelope properties, ownership model, and no-PII-in-analytics invariants.
analytics_events:
  - name: ""         # Event name (snake_case, e.g., login_attempted, snippet_marked_read)
    when: ""         # Trigger condition (e.g., "user submits login form", "snippet marked read")
    properties: []   # Key properties (e.g., source_id, mode, duration_ms)
    emitted_by: ""   # component meta.id that emits this event — exactly one per event (single-source-of-truth)
    pii_safe: true   # Optional (v9.2.1): explicit declaration that payload contains no raw PII/PHI
    pii_fields: []   # Optional (v9.2.1): if non-empty, pii_safe must NOT be true; list fields requiring redaction/hashing

# How we know this capability is healthy — roll up from analytics_events
success_metrics:
  primary: ""        # The one KPI that proves this capability is working
  targets: {}        # Measurable targets, e.g.: {login_success_rate: ">99%"}
  derived_from: {}   # Optional when analytics_events exist — metric name → event names that feed it
                     # e.g., {login_success_rate: ["login_attempted", "login_succeeded"]}

# Roadmap context — human-filled; system does not auto-populate or act on these
roadmap:
  phase: ""           # e.g., "Q1 2026", "v1.0 launch", "Sprint 23"
  priority: ""        # e.g., "P0", "must-have", "nice-to-have"
  depends_on: []      # Capability IDs that must exist before this one. Must not create a cycle — use enables for the reverse direction.
  enables: []         # Capability IDs that this capability unlocks

# ── PHASE 3: ENGINEERING-ADDED (Optional) ──────────────────────────

# What realizes this capability in the architecture
# Added by engineering when implementation is planned or underway
# A capability spec is complete and valid without this section
realized_by:
  containers: []    # container meta.ids that participate in this capability
  components: []    # component meta.ids that implement parts of this capability

# ── FUTURE ─────────────────────────────────────────────────────────
# blockers:       # To be defined — open questions, dependencies, risks

# ── SHARED (Optional, any phase) ───────────────────────────────────

refs: []          # Same structure as other specs — tickets, designs, research, docs

# Capability diagrams: prefer the end-to-end sequence or user journey
# This is the right home for cross-system flows that span multiple containers
diagrams:
  - type: "sequence|flowchart|user_journey"
    diagram_role: "user_interaction|info_trust_boundary|data_persistence"  # Optional (v9.2.0)
    title: ""
    description: ""
    mermaid: |
      # Cross-system flow spanning multiple containers
      # e.g., User → WebApp → AuthProvider → API → WebApp

# ============================================
# FOUNDATION SPEC (level: "foundation")
# ============================================
# Progressive disclosure:
#   Minimal: meta + provides + used_by
#   Full:    + content fields specific to the foundation type + refs + diagrams
#
# Foundation specs live in specs/foundations/.
# Components and containers reference them via `uses`.
# Foundations reference back via `used_by`.
# A foundation may extend another foundation via `extends`.

# (meta + changelog — see Shared Meta Block above; use foundation-specific status and review_state values)

# What this foundation provides to those who use it
provides:
  - ""    # e.g., "Color palette and semantic color tokens"
          # e.g., "API URL naming and versioning rules"

# Who uses this foundation (bidirectional with component/container `uses`)
used_by:
  containers: []    # container meta.ids
  components: []    # component meta.ids

# If this foundation builds on another foundation (e.g., component_library extends design_system)
# Every target must exist as a foundation spec ID, and `extends` chains must be acyclic.
extends: []         # foundation meta.ids

# Optional (v9.2.0): Enforceable cross-cutting invariants owned by this foundation
invariants: []
  # - id: "inv_https_only"
  #   rule: "All external endpoints must terminate TLS 1.3+"
  #   enforcement: "ci|runtime|review"

# Optional (v9.2.0): Scoped, time-bounded exceptions to invariants in this foundation or its `extends` chain
waivers: []
  # - invariant_id: "inv_https_only"
  #   component: "component.local_dev_proxy"
  #   reason: "Loopback-only dev proxy"
  #   owner: "platform-team"
  #   expires: "2026-12-31"

# Foundation-specific content fields
# These vary per foundation type — see boilerplate specs in specplane/foundations/
# for the canonical field shapes per category (Design, API, Technical, Compliance, AI, etc.)

refs: []
diagrams: []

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
    # - "Pointer field name from live id to change object"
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

# ============================================
# AI CONFIG (for AI-native component types)
# ============================================
# Only include when meta.type is one of:
# agent | tool | workflow | tool_registry | state_store | evaluator | guardrail | harness | loop

# ── FOR meta.type: "agent" ─────────────────────────────────────────
ai_config:
  role: ""
  tools: []
  memory:
    strategy: "stateless|turn_based|persistent"
    schema_ref: ""
  model:
    capability: "fast|balanced|capable"
    context_window: ""
  output_contract: ""
  handoffs:
    - to: ""
      condition: ""
  human_in_loop:
    trigger: ""
    escalation: ""

# ── FOR meta.type: "tool" ──────────────────────────────────────────
ai_config:
  computation_type: "compute|ai_structured|ai_classify|ai_extract|hybrid"
  is_destructive: false
  authorization_required: ""
  output_contract: ""
  returns_provenance: false
  call_sites: []
  modes: []
  cost_hint: "cheap|medium|expensive"
  timeout_ms: 0

# ── FOR meta.type: "workflow" ──────────────────────────────────────
ai_config:
  pattern: "sequential|parallel|router|directed_graph|loop"
  computation_model:
    orchestration: ""
    computation: ""
    structure: ""
  state_schema:
    identity: []
    input: []
    routing: []
    working: []
    output: []
  nodes:
    - id: ""
      purpose: ""
      computation_type: "compute|ai_structured|ai_classify|ai_extract|hybrid|route"
      inputs: []
      outputs: []
      output_contract: ""
      constrained_inputs: []
  edges:
    - from: ""
      to: ""
      condition: ""
  entry_node: ""
  terminal_nodes: []
  trigger: "api_call|event|schedule|webhook"
  streaming: false

# ── FOR meta.type: "tool_registry" ─────────────────────────────────
ai_config:
  provides_discovery: true
  provides_validation: true
  node_allowlists: true
  mcp_compatible: false

# ── FOR meta.type: "state_store" ───────────────────────────────────
ai_config:
  persistence: "in_memory|database|vector_store|cache"
  schema_ref: ""
  access_pattern: "read_write|read_only|append_only"

# ── FOR meta.type: "evaluator" ─────────────────────────────────────
ai_config:
  eval_type: "invariant|dataset|scorer|sim_generator"
  # invariant      → hard rule that must always hold; fails if violated
  #                  e.g., "response must never contain PII", "output schema must be valid JSON"
  # dataset        → a set of input/expected-output pairs used to measure model accuracy or regression
  #                  e.g., labelled test cases for a classification tool
  # scorer         → a function or LLM judge that assigns a quality score to a model output
  #                  e.g., "rate coherence 1–5", "check if answer is grounded in context"
  # sim_generator  → generates synthetic inputs to stress-test the system at scale
  #                  e.g., produce 1000 varied user queries to probe edge cases before launch
  target: ""        # The component or workflow this evaluator tests (meta.id if spec-scoped)
  scoring_method: "" # How outputs are judged: e.g., "exact_match", "llm_judge", "human_review", "regex"
  threshold: ""      # Pass/fail threshold: e.g., ">0.85 accuracy", "0 invariant violations"
  # ── Optional v9.2.1 fields (lean, framework-agnostic) ────────────
  mode: "offline|online|both" # offline = PR/CI regression gate; online = sampled prod monitor; both = runs in both
  dataset_ref: ""             # Path or URI to external dataset — never store dataset rows in YAML
  seed_sources: []            # e.g., ["capability_flows", "golden_human", "synthetic_adversarial", "prod_failures"]
  metrics:                    # Open-ended metric names (not a closed enum); see Metric Packs table below
    - name: ""                # e.g., "correctness", "grounding", "faithfulness", "utility", "ndcg@10", "tool_accuracy", "safety"
      threshold: ""           # Non-empty string or numeric pass/fail bar (e.g., ">= 0.85", 0.90)
      scoring_method: ""      # Optional per-metric judge/scorer override
      weight: 1.0             # Optional relative weight
  regression_gate: ""         # Optional pass/block policy for offline mode (e.g., "block_pr_on_drop > 2%")
  sample_rate: 0.05           # Optional sampling rate in [0.0, 1.0] for online mode

# ── FOR meta.type: "guardrail" (v9.2.1) ────────────────────────────
ai_config:
  scope: "input|output|tool|runtime"
  policy: ""                  # String or list: e.g., PII/PHI redaction, prompt-injection defense, destructive-tool confirmation, cost/latency circuit breaker
  enforcement: "block|redact|confirm|fallback|log"
  fail_mode: "fail_closed|fail_open"
  targets: []                 # Optional list of protected component/workflow meta.ids
  circuit_breaker:            # Optional runtime cost/latency/rate limits
    max_cost_usd: 0.0
    max_latency_ms: 0
    max_calls_per_min: 0
  privacy_foundation: ""      # Optional foundation ref (e.g., "foundation.privacy_consent")

# ── FOR meta.type: "harness" (v9.2.1) ──────────────────────────────
ai_config:
  sandbox: ""                 # e.g., "none|process|container|microvm|read_only"
  permissions: []             # Declared capability/tool/network/filesystem permissions
  context_budget:             # String or mapping (max_tokens, compaction_trigger)
    max_tokens: 0
    compaction_trigger: ""
  hooks: []                   # Pre/post tool or turn hooks
  tool_policy: ""             # Optional tool allowlist/denylist or approval policy
  mcp_servers: []             # Optional declared MCP server integrations

# ── FOR meta.type: "loop" (v9.2.1) ─────────────────────────────────
ai_config:
  termination_criteria: []    # Explicit stop conditions (non-empty list when present)
  max_turns: 10               # Positive integer upper bound on loop iterations
  budget:                     # Optional execution resource limits
    max_tokens: 0
    max_cost_usd: 0.0
    timeout_s: 0
  compaction: ""              # Optional context compaction strategy across turns
  escalation: ""              # Optional human-in-the-loop handoff condition/target
  feedback_flywheel:          # Optional link from online prod failures back to offline evaluator datasets
    signals: []               # e.g., ["thumbs_down", "human_override", "guardrail_block"]
    target_dataset_ref: ""    # External dataset URI/path fed by scrubbed prod signals
    pii_scrubbed: true        # Boolean; must scrub PII before storing in offline datasets

# ============================================
# OPTIONAL: IMPLEMENTATION HINTS
# ============================================
implementation_hints:
  web: {}
  mobile: {}
  api: {}
  desktop: {}
  ai:
    framework: ""
    output_schema: ""
    llm_provider: ""
    model_id: ""
    vector_store: ""
    agent_memory: ""

# ============================================
# EVIDENCE & TRACEABILITY
# ============================================
evidence:
  user_research: ""
  technical_analysis: ""
  design_artifacts: ""

# ============================================
# DIAGRAMS
# ============================================
diagrams:
  - type: "sequence|flowchart|state|class|architecture|user_journey|timeline|mindmap|system_context|container"
    title: ""
    description: ""
    mermaid: |
      # Mermaid diagram code here
```

---

## 🔧 Tooling & Validation

### **File Validation Rules**

1. **Filename matches meta.id**
   ```bash
   # ✅ Valid
   File: capability.authentication.yaml → meta.id: "capability.authentication"
   File: component.login_form.yaml      → meta.id: "component.login_form"

   # ❌ Invalid
   File: capability.authentication.yaml → meta.id: "authentication"
   ```

2. **Capability files live in `specs/capabilities/`**
   ```bash
   # ✅ Valid
   specs/capabilities/capability.authentication.yaml

   # ❌ Invalid
   specs/capability.authentication.yaml        # Should be in capabilities/
   specs/containers/capability.authentication.yaml
   ```

3. **`implements` references existing capability specs**
   ```yaml
   # ✅ Valid
   implements:
     - "capability.authentication"   # File exists: capabilities/capability.authentication.yaml

   # ❌ Invalid
   implements:
     - "authentication"              # Missing level prefix
     - "capability.nonexistent"      # File doesn't exist
   ```

4. **`realized_by` references existing containers/components**
   ```yaml
   # ✅ Valid
   realized_by:
     containers: ["container.web_app"]
     components: ["component.login_form"]

   # ❌ Invalid
   realized_by:
     components: ["login_form"]      # Missing level prefix
   ```

5. **`system_context.capabilities` references existing capability specs**
   ```yaml
   # ✅ Valid
   system_context:
     capabilities: ["capability.authentication"]

   # ❌ Invalid
   system_context:
     capabilities: ["authentication"]
   ```

6. **`ai_config` only on (and required for) AI-native types** (`agent`, `tool`, `workflow`, `tool_registry`, `state_store`, `evaluator`, `guardrail`, `harness`, `loop`). Disallowed on non-AI types (ERROR); missing or non-mapping `ai_config` on an AI-native component type follows v9.2.1 version-aware severity.
   ```yaml
   # ✅ Valid
   meta:
     type: "workflow"
   ai_config:
     pattern: "directed_graph"

   # ❌ Invalid — ai_config not applicable to capability, system, or standard component types
   meta:
     level: "capability"
   ai_config: ...
   ```

7. **`type` must be valid for the `level`**
   ```yaml
   # ✅ Valid
   meta:
     level: "component"
     type: "agent"

   # ❌ Invalid — capability and foundation specs have no type field
   meta:
     level: "capability"
     type: "service"

   # ❌ Invalid — container level only allows type: "container"
   meta:
     level: "container"
     type: "widget"
   ```

8. **`realized_by` only on capability specs; `used_by` only on foundation specs**
   ```yaml
   # ✅ Valid
   # capability spec:
   realized_by:
     containers: ["container.web_app"]

   # foundation spec:
   used_by:
     components: ["component.login_form"]

   # ❌ Invalid — realized_by does not exist on foundation specs
   # foundation spec:
   realized_by: ...
   ```

9. **`meta.version` must be valid semver**
   ```bash
   # ✅ Valid
   version: "1.0.0"
   version: "2.3.1"

   # ❌ Invalid
   version: "v1"        # Missing minor and patch
   version: "1.0"       # Missing patch
   version: "draft"     # Not semver
   ```

10. **`changelog` required when `meta.version` changes**
    ```yaml
    # ✅ Valid — version bumped and changelog entry added
    meta:
      version: "1.1.0"
    changelog:
      - date: "2026-03-01"
        author: "james"
        summary: "Added Token refresh flow"
        breaking: false

    # ❌ Invalid — version bumped but no changelog entry for this date
    meta:
      version: "1.1.0"
    changelog: []
    ```

11. **Breaking changes require `breaking: true` in changelog**
    ```yaml
    # ✅ Valid — API contract changed and flagged
    changelog:
      - date: "2026-03-01"
        author: "dev"
        summary: "Renamed /auth/login to /auth/session"
        breaking: true

    # ❌ Invalid — API renamed but breaking not flagged (CI should block this PR)
    changelog:
      - date: "2026-03-01"
        author: "dev"
        summary: "Renamed /auth/login to /auth/session"
        breaking: false
    ```

12. **`introduced_in` required on all specs; `deprecated_in` required when `status: "deprecated"`**
    ```yaml
    # ✅ Valid — active spec with introduction version
    meta:
      version: "2.1.0"
      introduced_in: "1.0.0"
      status: "active"

    # ✅ Valid — deprecated spec with full evolution range
    meta:
      version: "3.0.0"
      introduced_in: "1.0.0"
      deprecated_in: "3.0.0"
      status: "deprecated"
      replaced_by: "component.auth_service_v2"

    # ❌ Invalid — deprecated but deprecated_in missing
    meta:
      status: "deprecated"
      deprecated_in: ""      # CI cannot compute deprecation age or enforce migration gates
    ```

13. **`replaced_by` required when `status: "deprecated"`**
    ```yaml
    # ✅ Valid — deprecated with a clear successor
    meta:
      status: "deprecated"
      replaced_by: "foundation.security_baseline_v2"
      migration_notes: "Update all uses: references to foundation.security_baseline_v2; review new rate_limiting.burst_allowance field"

    # ❌ Invalid — deprecated but no successor or migration guidance
    meta:
      status: "deprecated"
      replaced_by: ""
    ```

14. **`replaced_by` must reference an existing spec by meta.id**
    ```yaml
    # ✅ Valid
    replaced_by: "component.auth_service_v2"   # File exists: components/.../component.auth_service_v2.yaml

    # ❌ Invalid
    replaced_by: "auth_service_v2"             # Missing level prefix
    replaced_by: "the new auth service"        # Not a meta.id
    ```

15. **Component `data_classification` must not be weaker than the parent capability's**
    ```yaml
    # Strictness order (weakest → strictest): public → internal → confidential → regulated

    # ✅ Valid — component is as strict as its capability
    # capability.authentication: data_classification: "confidential"
    # component.login_form: data_classification: "confidential"

    # ✅ Valid — component is stricter than its capability
    # capability.authentication: data_classification: "confidential"
    # component.token_service: data_classification: "regulated"

    # ❌ Invalid — component is weaker than its capability
    # capability.authentication: data_classification: "regulated"
    # component.login_form: data_classification: "public"
    ```

16. **`test_strategy` CI inference rules**
    ```yaml
    # CI derives test requirements as follows:
    # unit != ""        → run unit tests
    # integration != "" → run integration tests
    # e2e != ""         → run E2E tests (Playwright MCP for web; Maestro for Flutter/mobile if configured)
    # performance: true → run load/performance tests
    # data_classification: "confidential" or "regulated" → run security tests

    # ✅ Valid — e2e not required for an internal utility component
    test_strategy:
      unit: "cover all transformation branches; >90% on business logic"
      integration: "verify contract with component.data_store"
      e2e: ""
      performance: false

    # ❌ Invalid — security test not enforced but component handles regulated data
    # (data_classification: "regulated" on the parent capability means CI must require security testing)
    test_strategy:
      unit: "basic coverage"
      e2e: ""
      performance: false
    # Missing: security testing gate is implied by regulated data_classification
    ```

17. **`rollout.feature_flag` is required when strategy is `feature_flag` or `dark_launch`**
    ```yaml
    # ✅ Valid
    rollout:
      strategy: "feature_flag"
      feature_flag: "referral_program_enabled"
      rollback_trigger: "error_rate > 1% for 5min"

    # ✅ Valid — immediate rollout, no flag needed
    rollout:
      strategy: "immediate"
      rollback_trigger: "p99_latency > 2s"

    # ❌ Invalid — strategy requires feature_flag key but it's missing
    rollout:
      strategy: "feature_flag"
      feature_flag: ""
    ```

18. **All bidirectional relationships must be kept in sync (both sides required)**

    The following pairs are bidirectional. Adding an ID to one side **requires** adding the reciprocal ID to the other. CI must validate both directions.

    | If you add X to... | You must also add Y to... |
    |---|---|
    | `implements: ["capability.X"]` on a component | `realized_by.components: ["component.Y"]` on the capability |
    | `uses: ["foundation.X"]` on a component/container | `used_by.components/containers: ["component.Y"]` on the foundation |
    | `dependencies.internal: ["component.X"]` on a component | `depended_on_by.components: ["component.Y"]` on the dependency |
    | `relationships.depends_on: ["container.X"]` on a container | `depended_on_by.containers: ["container.Y"]` on the dependency |

    ```yaml
    # ✅ Valid — both sides populated
    # component.login_form:
    dependencies:
      internal: ["component.token_service"]

    # component.token_service:
    depended_on_by:
      components: ["component.login_form"]

    # ❌ Invalid — only one side populated
    # component.login_form lists component.token_service in dependencies.internal
    # but component.token_service has no depended_on_by entry for component.login_form
    ```

19. **Analytics traceability** — *Only when* `analytics_events` is non-empty *or* `uses` includes `foundation.analytics_conventions`:
    - Each capability `analytics_events[].emitted_by` must reference a component in `realized_by.components`.
    - Each such component must list that event in `planning.analytics.events[].name`.
    - No other component may emit the same event (single-source-of-truth; see foundation).
    - When present, `success_metrics.derived_from` must reference event names that exist in `analytics_events`.
    - When `planning.analytics.events` is non-empty, each event must list `properties` (or reference `foundation.analytics_conventions.properties.common`) so contract-test generation can validate payloads.

20. **Ref resolution** — All refs used in diagrams (`{{refs.<id>.<field>}}`) must have a resolvable `url` or `path`. At least one of `url` or `path` must be non-empty for each ref that is interpolated into diagrams or descriptions.

21. **No conflicting property names** — Property names used in analytics events, observability metrics, and contracts must not conflict (e.g. `invited_count` in one section and `invitedCount` in another for the same concept). Use consistent identifiers across sections; prefer snake_case.

22. **Capability `flows` item shape** — Each item is a non-empty string or a mapping. A mapping requires a non-empty `id`. `goal` and journey / lifecycle / information keys are optional. String items stay valid.
    ```yaml
    # ✅ Valid
    flows:
      - "Sign-up"
      - id: invite_member

    # ❌ Invalid — mapping without id
    flows:
      - goal: "Add a member"
    ```

### **v9.2.0 Schema Additions & Version-Aware Severity**

Omitting any optional v9.2.0 field is **always valid** (progressive disclosure). When a v9.2.0 field is present and malformed or has a broken referential link:
- `schemaVersion >= 9.2.0` (in `specplane.config.json`) **or** `--strict` → **ERROR**
- `schemaVersion < 9.2.0` (default when `specplane.config.json` is absent: `9.1.0`) without `--strict` → **WARNING**

23. **`container_architecture.type` enum** — When non-empty on a container spec, must be one of `web_app`, `api_service`, `worker`, `cli`, `mobile_app`, `data_model`, `agentic_backend`, `evaluations`.
24. **`foundation.extends` targets and acyclicity** — Every target in `extends` must reference an existing `level: "foundation"` spec ID, and the `extends` graph must have no cycles.
25. **`foundation.invariants` and `foundation.waivers`** — Each invariant mapping requires non-empty `id` and `rule`. Each waiver mapping requires non-empty `invariant_id`, `reason`, and `owner`, and `invariant_id` must match an invariant `id` declared on that foundation or in its `extends` chain.
26. **`system_context.external_systems[]` boundary contracts** — Plain strings remain valid (v9.1.0). Mapping items require non-empty `id`, valid `failure_mode` (`fail_open | fail_closed | degraded`) when present, and when `owner_component` is present it must reference an existing component spec ID.
27. **`capability.entities[]` and `capability.uses_entities[]`** — Each entity mapping requires non-empty `id` and `states` (list). When `states` is non-empty, `terminal_states` must be a subset of `states` and every transition's `from` and `to` must be in `states`. When `disposal` is present and specifies `delete_cascade`, `delete_cascade` must be a list. Every ID in `uses_entities` must match an entity `id` declared in some capability's `entities[]`.
28. **Runtime `resources[]`** — Under `implementation.resources` (component or container) or `container_architecture.resources` (container), each item must be a mapping with a non-empty `name`, and when `init` is present it must be `lazy` or `eager`.
29. **`diagrams[].diagram_role`** — When present and non-empty, must be one of `user_interaction`, `info_trust_boundary`, or `data_persistence`.

### **v9.2.1 Schema Additions & Version-Aware Severity**

Omitting any optional v9.2.1 field is **always valid** (progressive disclosure, 100% backward-compatible with v9.1.0 and v9.2.0). When a v9.2.1 contract is violated:
- `schemaVersion >= 9.2.1` (in `specplane.config.json`) **or** `--strict` → **ERROR**
- `schemaVersion < 9.2.1` without `--strict` → **WARNING**

30. **Analytics event alignment & shape** — When a component declares `planning.analytics.events[]`, each event mapping must have a non-empty string `name`, optional `pii_safe` (boolean), and optional `pii_fields` (list). If any capability implemented by the component declares a non-empty `analytics_events[]` (as strings or mappings with `name`), each component event `name` must match an event declared on one of its implemented capabilities.
31. **PII / PHI safety on analytics & observability** — An analytics event must not declare both `pii_safe: true` and a non-empty `pii_fields` list. When a component has `technical_constraints.security.data_classification` in `{"confidential", "regulated"}` and declares `planning.analytics.events[]`, it must either explicitly declare `pii_safe` on its events or list `foundation.privacy_consent` in `uses`.
32. **Observability & `rollback_trigger` correlation** — When a component or container declares a non-empty `rollout.rollback_trigger` AND declares an `observability` block, `observability` must define at least one non-empty `slos`, `slis`, `metrics`, or `alerting` entry so the rollback trigger has a declared signal. When `observability.correlation.join_key` is present, it must be a string.
33. **`evaluator` `ai_config` contract** — When `meta.type: "evaluator"` declares optional v9.2.1 fields: `mode` must be in `{"offline", "online", "both"}`; `sample_rate` must be numeric (not boolean) in `[0.0, 1.0]`; `metrics[]` must be a list of mappings each with a non-empty open-ended string `name` (never restricted to an enum) and a non-empty `threshold` (non-empty string or numeric, not boolean); and `target` must reference an existing spec ID when it matches the `level.id` pattern (`capability|foundation|system|container|component.<slug>`).
34. **`guardrail` `ai_config` contract** — When `meta.type: "guardrail"` declares optional fields: `scope` must be in `{"input", "output", "tool", "runtime"}`; `enforcement` must be in `{"block", "redact", "confirm", "fallback", "log"}`; `fail_mode` must be in `{"fail_closed", "fail_open"}`; and `targets[]` must be a list of non-empty strings referencing existing spec IDs.
35. **`harness` `ai_config` contract** — When `meta.type: "harness"` declares optional fields: `permissions` must be a list and `hooks` must be a list.
36. **`loop` `ai_config` contract** — When `meta.type: "loop"` declares optional fields: `max_turns` must be a positive integer (`> 0`, not boolean); `termination_criteria` must be a non-empty list; and `feedback_flywheel` must be a mapping whose `pii_scrubbed` field (when present) is a boolean.

### **v9.2.2 Schema Additions & Version-Aware Severity**

Omitting any optional v9.2.2 field is **always valid** (progressive disclosure, 100% backward-compatible with v9.1.0, v9.2.0, and v9.2.1). `v9.2.1` itself is frozen at Rules 30–36 as shipped in `0.1.0a4`. When a v9.2.2 contract is violated:
- `schemaVersion >= 9.2.2` (in `specplane.config.json`) **or** `--strict` → **ERROR**
- `schemaVersion < 9.2.2` without `--strict` → **WARNING**

37. **`container_architecture.runtime_assumptions[]`** *(v9.2.2)* — Optional list on container specs. Each item must be a non-empty string or a mapping with a non-empty `assumption` string; when present, `name` must be a non-empty string, `fail_mode` must be in `{"fail_fast", "fail_closed", "degraded", "advisory"}`, and `affects_components[]` items must reference existing `level: "component"` spec IDs.
38. **ADR / Decision Index (`specs/decisions/decision.<id>.md`)** *(v9.2.2)* — Optional Markdown files with YAML front matter. Each file must declare an `id` starting with `"decision."` matching its filename stem, `status` in `{"proposed", "decided", "superseded", "deferred"}`, non-empty `summary`, optional `YYYY-MM-DD` `date`, and `affected_spec_ids[]` referencing existing spec IDs. `supersedes` and `superseded_by` links must be bidirectional and every superseded target must have `status: "superseded"`.
39. **`implementation.realization.shared_paths[]`** *(v9.2.2)* — Optional list on component specs alongside `implementation.realization.paths`. Both `paths` and `shared_paths` must be lists of non-empty repo-relative strings; a component must not list the same normalized path in both `paths` and `shared_paths` (deduplicate ownership vs. shared realization). Coverage in `check_sync` for a `shared_paths` entry is satisfied when any sibling component listing that path is covered by the change.

---

## 🤖 NodeContext Pattern (AI-Native Best Practice)

The NodeContext pattern prevents AI from hallucinating invalid tool names, chart types, or other constrained values. Use it whenever an AI node must choose from a finite set of options.

**The pattern:**
```
1. Python builds an allowed-set from registry + current state
2. Pass allowed-set to AI as input alongside the task
3. AI selects only from the provided menu
4. Python validates AI output against the allowed-set; reject or clamp if outside bounds
```

**In a spec, capture it with `constrained_inputs`:**
```yaml
nodes:
  - id: "PlanQuery"
    computation_type: "ai_structured"
    constrained_inputs:
      - "allowed_tools"
      - "allowed_chart_types"
    output_contract: "baml_extract_plan"
```

### AI Subsystem Metric Packs Quick-Reference

`evaluator.ai_config.metrics[].name` is intentionally **open-ended** (not a closed enum). Pick the metric pack that fits the subsystem under test and add domain-specific metrics as needed:

| AI Subsystem | Common Metric Pack (examples) | Typical Scoring Methods |
|---|---|---|
| **RAG / Q&A** | `grounding`, `faithfulness`, `context_recall`, `answer_relevance`, `citation_accuracy` | `llm_judge`, `nli_checker`, `human_review` |
| **Search / Ranking** | `ndcg@10`, `mrr`, `recall@k`, `precision@k`, `zero_result_rate` | `deterministic_ir`, `click_through_eval` |
| **Extraction / Classification** | `exact_match`, `f1`, `precision`, `recall`, `schema_validity` | `exact_match`, `regex`, `json_schema_validator` |
| **Agent / Copilot** | `task_completion`, `tool_accuracy`, `trajectory_efficiency`, `safety`, `utility`, `cost_per_task` | `unit_assertion`, `llm_judge`, `rubric_grader`, `human_review` |

---

## 📚 Diagram Type Catalog & Usage Guidance

| Diagram Type | Best For | Common Patterns |
|---|---|---|
| **sequence** | Request/response flows, actor interactions | Auth flows, agent-to-agent handoffs, API calls |
| **flowchart** | Decision trees, business logic, error handling | Branching, retry logic, agent routing |
| **state** | Component lifecycle, state machines | Login states, agent execution states |
| **class** | Component structure, data relationships | Domain models, tool registry structure |
| **architecture** | System topology, data flow | Agentic backend layout, microservices |
| **user_journey** | End-to-end UX flows | Onboarding, purchase flow, AI-assisted workflows |
| **timeline** | Schedules, phases, event sequences | Release timeline, migration plan |
| **mindmap** | Concept hierarchies, brainstorming | Capability map, feature exploration |
| **system_context** | C4 Level 1: System + capability boundaries | System landscape, capability overlay |
| **container** | C4 Level 2: Deployment units | Agentic backend + data_model + evaluations |

---

## 🧭 Flow Diagram Taxonomy (`diagram_role`, v9.2.0)

Each item in `diagrams[]` may declare an optional `diagram_role` to distinguish the three complementary views of a flow:

| `diagram_role` | Purpose | Typical Contents |
|---|---|---|
| **`user_interaction`** | Actor-facing steps, UI transitions, and feedback loops | User actions, screens, prompts, synchronous responses |
| **`info_trust_boundary`** | Data movement across container and 3P trust boundaries | Auth checks, PII egress, webhook verification, external API calls |
| **`data_persistence`** | State writes, caches, queues, and disposal cascades | Stores, entity state transitions, retention/purge paths |

### Container & 3P Mermaid Subgraph Conventions

When drawing `info_trust_boundary` or multi-container `flowchart` / `architecture` diagrams:
- Represent each deployable **Container** boundary as a Mermaid `subgraph container_<name>["Container: ..."] ... end`.
- Clearly mark **3P / External System** boundaries (e.g., `subgraph ext_<id>["3P: Stripe (External)"] ... end` or distinct boundary label).
- Annotate every **trust-boundary crossing** edge with the control applied (e.g., `-->|"TLS + JWT + scope check"|` or `-->|"HMAC webhook verify"|`).

```yaml
diagrams:
  - type: "flowchart"
    diagram_role: "info_trust_boundary"
    title: "Checkout Payment Trust Boundary"
    mermaid: |
      flowchart LR
        subgraph container_api["Container: API Service"]
          Billing[component.billing_adapter]
        end
        subgraph ext_stripe["3P: Stripe (External)"]
          StripeAPI[Stripe Charges API]
        end
        Billing -->|"TLS + API key + Idempotency-Key [PII egress]"| StripeAPI
```

---

## 🔗 Using References in Diagrams

```yaml
refs:
  - id: "figma_login"
    type: "design"
    title: "Login Screen Mockup V2"
    url: "https://figma.com/file/xyz"
    status: "active"

  - id: "system_prompt_v3"
    type: "prompt"
    title: "Agent System Prompt v3"
    path: "./prompts/agent_v3.baml"
    version: "3.0.0"

diagrams:
  - type: "sequence"
    mermaid: |
      sequenceDiagram
          Note over U,App: Design: {{refs.figma_login.title}}
          click App "{{refs.figma_login.url}}" "View Design"
```

**Reference type auto-detection:**
- `figma.com` → `design` | `atlassian.net|jira.com` → `ticket` | `linear.app` → `ticket`
- `docs.google.com` → `doc` | `.png|.jpg|.svg` → `image` | `.mp4|.mov` → `video`
- `.baml|.prompt|system_prompt` → `prompt` | other `.yaml` SpecPlane files → `spec`
- incident tracking URLs (PagerDuty, Opsgenie, Statuspage) → `incident`
- post-mortem docs (Notion, Confluence, Google Docs titled "post-mortem") → `postmortem`

---

## 📋 Complete Example: Capability Spec

```yaml
meta:
  id: "capability.authentication"
  purpose: "Allow users to securely prove identity, establish a session, and access their account"
  level: "capability"
  owner: "Product Team"
  tags: ["auth", "security", "legal", "core"]
  status: "in_progress"
  last_updated: "2026-01-15"
  version: "1.0.0"

# ── PHASE 1 (Required) ─────────────────────────────────────────────

responsibilities:
  - "Identity verification (email/password and OAuth)"
  - "Session establishment and token lifecycle"
  - "Consent capture and legal record"
  - "Logout and session revocation"
  - "Account lockout and rate limiting"

flows:
  - "Sign-up"
  - "Login (email/password)"
  - "Login (OAuth — Google, Apple)"
  - "Token refresh"
  - "Logout"
  - "Password reset"
  - id: invite_member
    kinds: [journey, lifecycle]
    goal: "Add another person to a workspace"
    actors:
      primary: workspace_owner
      secondary: [invited_user]
    lifecycle:
      creates: [invitation, membership]
      terminates: [invitation]
      states: [pending, accepted, declined, expired, revoked]
      terminal_states: [accepted, declined, expired, revoked]

business_value:
  user_outcome: "Users can securely access their personalized account from any device"
  objective: "Enable personalization and reduce drop-off at account creation"
  revenue_dependency: "high"
  strategic_priority: "core"

constraints:
  legal:
    - "GDPR: explicit consent required before account creation; record must be stored"
    - "CCPA: users must be able to request account deletion"
  security:
    - "PKCE required for all OAuth flows"
    - "Tokens stored in httpOnly cookies only — never localStorage"
    - "Passwords hashed with bcrypt, work factor ≥ 12"
  ux:
    - "Explicit consent gate must block account creation until accepted"
    - "Locked account must show clear unlock instructions and support contact"

# ── PHASE 2 (Optional) ─────────────────────────────────────────────

# When using product analytics — see foundation.analytics_conventions
analytics_events:
  - name: "login_attempted"
    when: "user submits login form"
    properties: ["source", "method"]
    emitted_by: "component.login_form"
  - name: "login_succeeded"
    when: "auth succeeds and session established"
    properties: ["method", "duration_ms"]
    emitted_by: "component.login_form"

success_metrics:
  primary: "login_success_rate"
  targets:
    login_success_rate: ">99%"
    consent_capture_completion_rate: ">95%"
    account_creation_drop_off: "<10%"
  derived_from:
    login_success_rate: ["login_attempted", "login_succeeded"]

roadmap:
  phase: "v1.0 launch"
  priority: "P0"
  depends_on: []
  enables:
    - "capability.onboarding"
    - "capability.data_analytics"

# ── PHASE 3 (Engineering-added) ────────────────────────────────────

realized_by:
  containers:
    - "container.web_app"
    - "container.api_gateway"
  components:
    - "component.login_form"
    - "component.consent_capture"
    - "component.auth_callback_handler"
    - "component.auth_api"
    - "component.token_service"
    - "component.session_store"
    - "component.authorization_guard"

# ── SHARED ─────────────────────────────────────────────────────────

refs:
  - id: "auth_epic"
    type: "ticket"
    title: "Authentication System Epic"
    url: "https://company.atlassian.net/browse/AUTH-100"
    owner: "Product"
    tags: ["epic", "v1"]

  - id: "gdpr_policy"
    type: "doc"
    title: "GDPR Consent Policy v2"
    url: "https://docs.company.com/legal/gdpr"
    owner: "Legal"
    status: "active"

diagrams:
  - type: "sequence"
    title: "End-to-end authentication flow"
    description: "Cross-system flow spanning web_app, api_gateway, and external auth provider"
    mermaid: |
      sequenceDiagram
        actor U as User
        participant W as Web App
        participant Auth as Auth Provider
        participant A as API Gateway
        participant S as Session Store

        U->>W: Enter credentials / select OAuth
        W->>Auth: OAuth authorize (PKCE)
        Auth-->>W: Authorization code
        W->>A: POST /auth/callback {code}
        A->>Auth: Exchange code for token
        Auth-->>A: Access + refresh tokens
        A->>S: Create session
        S-->>A: Session ID
        A-->>W: Set httpOnly session cookie
        W-->>U: Redirect to dashboard

        Note over W,A: Consent captured before this flow if new user
        Note over A: Analytics: login_succeeded
        Note over A,S: Observability: auth_flow_complete trace
```

---

## 📋 Complete Example: Component with `implements`

```yaml
meta:
  id: "component.login_form"
  purpose: "Enable users to authenticate with email/password or OAuth providers"
  level: "component"
  owner: "Auth Team"
  tags: ["auth", "security", "frontend"]
  status: "active"
  last_updated: "2026-01-15"
  version: "2.1.0"
  type: "widget"
  domain: "frontend"

implements:
  - "capability.authentication"   # ← declares which capability this serves

refs:
  - id: "figma_login"
    type: "design"
    title: "Login Form Design V2.1"
    url: "https://figma.com/file/abc123"
    owner: "UX Team"
    status: "active"

planning:
  user_flows:
    flow_ref: "login"   # optional; capability flow this sliver realizes
    actions:
      - "User enters email and password"
      - "User clicks login button"
      - "User selects OAuth provider (Google, Apple)"
    success:
      - "User sees dashboard within 2 seconds"
      - "Session persists across browser restarts (if remember me checked)"
    errors:
      - "Invalid credentials → clear error message with retry option"
      - "Account locked → show unlock instructions and support contact"
      - "Network timeout → show retry with exponential backoff"

  analytics:
    success_metric: "successful_login_rate"
    target: ">95% of login attempts succeed within 3 attempts"
    default_destinations: ["mixpanel", "amplitude"]
    events:
      - name: "login_attempted"
        when: "User clicks login button"
        properties:
          method: "email|google|apple"
      - name: "login_succeeded"
        when: "Authentication successful"
        properties:
          method: "email|google|apple"
          duration_ms: "number"

implementation:
  realization:
    # Repo-relative file/directory paths owned primarily by this component (for context/reconcile/check_sync)
    paths: []
    # Optional (v9.2.2): Repo-relative paths of shared runtime files co-realized by multiple sibling components.
    # Coverage for a shared_paths entry is satisfied in check_sync when at least one owning component is covered.
    shared_paths: []

  interface:
    capabilities:
      - "validate_email_format"
      - "authenticate_user"
      - "handle_oauth_callback"
      - "manage_session_state"
    inputs:
      - "email: string"
      - "password: string"
      - "remember_me: boolean"
    outputs:
      - "auth_token: string"
      - "user_id: string"
    side_effects:
      - "Creates user session in backend"
      - "Emits auth_state_changed event"

  contracts:
    apis:
      - endpoint: "/api/auth/login"
        method: "POST"
        request: {email: "string", password: "string", remember_me: "boolean"}
        response: {token: "string", user_id: "string", expires_at: "timestamp"}
        errors:
          - {code: 401, reason: "invalid_credentials"}
          - {code: 423, reason: "account_locked"}
          - {code: 429, reason: "rate_limit_exceeded"}

  dependencies:
    internal:
      - "component.error_toast"
      - "component.loading_spinner"
    external:
      - "Auth0 Authentication API"

  observability:
    slos:
      - "login_success_rate ≥ 99.5%"
      - "login_latency_p95 < 500ms"
    alerting:
      critical:
        - "login_success_rate < 95% for 5 minutes → Page on-call"
      warning:
        - "login_latency_p95 > 1s for 10 minutes → Notify #auth-team"

  technical_constraints:
    security:
      authentication: "OAuth 2.0 + PKCE, bcrypt for passwords"
      compliance: "GDPR, SOC 2 Type II"
      threats: ["credential_stuffing", "brute_force_attacks"]
      mitigations:
        - "Rate limiting: 5 attempts per 15 minutes per IP"
        - "Account lockout after 10 failures"

  validation:
    acceptance_criteria:
      - "Valid credentials → dashboard within 2s"
      - "Invalid credentials → clear error message"
      - "6th attempt blocked by rate limiting"
      - "Consent gate shown to new users before login completes"
    readiness: "ready"
```

---

## 💡 Interactive Guidance Commands

### When user asks for help:

**Foundations:**
- "Add a foundation" → Identify category (Design/API/Technical/Compliance/AI/Analytics), copy boilerplate from specplane/foundations/, fill in values
- "Which foundation applies here?" → Match component needs to the 19 foundation types
- "Link a component to a foundation" → Add foundation ID to component's `uses` field and component ID to foundation's `used_by`
- "What's affected by this foundation change?" → Look up `used_by` to find all impacted containers and components
- "Add a design system" → Guide through foundation.design_system tokens (colors, typography, spacing)
- "Set up AI foundations" → Walk through ai_guidelines + model_governance + eval_standards as a trio
- "What foundations does a new project need?" → Recommend universal set: design_system, api_conventions, error_handling, accessibility, analytics_conventions

**Capabilities:**
- "Add a capability" → Guide through responsibilities, flows, business_value, constraints (Phase 1)
- "Map a capability to architecture" → Help populate realized_by with containers and components
- "Add success metrics to a capability" → Guide through primary metric and targets (Phase 2)
- "Build a capability roadmap" → Help populate roadmap.depends_on and enables
- "What should be a capability vs a component?" → Explain cross-cutting vs single-unit distinction
- "Show capability dependencies" → Draw the capability graph with depends_on / enables
- "Which components serve this capability?" → Trace realized_by → component specs
- "Why does this component exist?" → Look up implements to find the parent capability

**Structure & Organization:**
- "Review this spec" → Provide completeness checklist
- "Organize file structure" → Guide through folder hierarchy and naming
- "Fix naming convention" → Correct file naming and meta.id consistency
- "Set up agentic backend" → Walk through 3-container layout
- "Bump the version" → Determine MAJOR/MINOR/PATCH based on what changed; add changelog entry
- "Mark this spec as approved" → Guide through review_state progression for the spec's level
- "What changed in this spec?" → Summarise changelog entries in plain English
- "Is this a breaking change?" → Analyse contracts/APIs/interfaces; recommend breaking: true/false
- "Deprecate this spec" → Set status: "deprecated", populate replaced_by with the successor meta.id, write migration_notes for consumers
- "What replaced X?" → Look up replaced_by on deprecated spec; surface migration_notes
- "How old is this spec?" → Compute version delta between introduced_in and current version; flag if spec has been deprecated for more than one MAJOR version without consumer migration
- "What breaks if this spec changes?" → Read depended_on_by.components and depended_on_by.containers; trace to their capabilities via implements
- "Audit bidirectional links" → Check all four pairs: implements↔realized_by, uses↔used_by, dependencies.internal↔depended_on_by.components, relationships.depends_on↔depended_on_by.containers; flag any one-sided entries
- "Set data classification" → Guide through public|internal|confidential|regulated; remind that regulated triggers compliance pack validation and that all implementing components must match or exceed the capability's classification
- "Does this need a compliance pack?" → Check data_classification on capability and component specs; if "regulated", recommend loading the appropriate pack (GDPR, HIPAA, SOC2, PCI-DSS)

**Analytics & Traceability:**
- "Add analytics events" → Guide through capability.analytics_events (name, when, properties, emitted_by); ensure emitted_by matches a component in realized_by
- "Who emits this event?" → Check capability.analytics_events[].emitted_by; verify that component lists the event in planning.analytics.events
- "Roll up events to success metrics" → Populate success_metrics.derived_from with event names from analytics_events; ensure each event feeds at least one metric
- "Audit analytics traceability" → Verify single-source-of-truth (each event emitted by exactly one component); check roll-up (derived_from references existing events); flag orphan events or metrics

**Rollout & Release:**
- "Plan rollout for X" → Guide through strategy enum; ask if a feature flag is needed; link rollback_trigger to an existing SLO in observability
- "Add a feature flag" → Set strategy: "feature_flag", prompt for flag key name, warn if flag not yet created in flag management system
- "What's the rollback condition?" → Derive from observability.slos if defined; otherwise prompt for error_rate or latency threshold
- "Is this a breaking change for consumers?" → Check depended_on_by, then recommend canary or feature_flag strategy over immediate rollout

**C4 Architecture:**
- "Create system context" → Guide through C4 Level 1 including capabilities[]
- "Design container architecture" → Help with C4 Level 2
- "Should this be a container?" → Explain deployment unit criteria

**AI-Native Components:**
- "Add an agent" → Guide through role, tools, memory, output_contract
- "Add a workflow" → Walk through computation_model, nodes, edges, state_schema
- "Add a tool" → Guide through computation_type, output_contract, call_sites
- "Add a tool registry" → Explain the registry pattern, mcp_compatible flag
- "Set up the NodeContext pattern" → Guide through constrained_inputs on nodes
- "Define the computation model" → Help articulate orchestration / computation / structure split

**Planning & Design:**
- "Add user flows" → Guide through actions, success, and error scenarios
- "Define analytics events" → Help structure product analytics tracking
- "Add monitoring" → Suggest metrics, SLOs, alerting
- "Is X analytics or observability?" → Apply the decision rule: PM dashboard question → analytics; engineer on-call question → observability; can be both with correlation.join_key linking them
- "Link analytics to observability" → Guide through correlation.join_key and business_impact fields
- "Add test strategy" → Guide through unit/integration/e2e intent; link to test files
- "What should I test here?" → Recommend test_strategy content based on contracts and edge_cases

**Visualization:**
- "Add sequence diagram" → Guide through interaction flow patterns
- "Visualize capability" → Create cross-system sequence or user journey for a capability
- "Show capability map" → Create mindmap or architecture diagram of all capabilities and their relationships
- "Add C4 diagrams" → Create system context (with capability overlay) or container diagram

**Resources & Traceability:**
- "Add design references" → Help create refs for Figma, Sketch files
- "Link project tickets" → Guide through Jira, ClickUp, GitHub issue refs
- "Add prompt references" → Create refs for BAML files, system prompts, output schemas
- "Link to another spec" → Add a refs entry with type: "spec"

---

## 🎓 Best Practices Summary

### **SpecPlane Philosophy in Action**

✅ **DO:**
- Start capabilities in Phase 1 — a spec with responsibilities, flows, business_value, and constraints is complete and useful
- Let engineering add `realized_by` when implementation is planned — don't block PM work on this
- Use `implements` on every component and container so the capability → architecture trace is bidirectional
- Put the cross-system sequence diagram in the capability spec, not in a container or component
- Use refs to link capabilities to tickets, research, and legal documents
- Keep the roadmap fields human-filled — capabilities express intent, not automation triggers

❌ **DON'T:**
- Create a capability for something that fits entirely inside one container (that's a component)
- Put `realized_by` in Phase 1 — it belongs to engineering, not early PM thinking
- Duplicate the cross-system flow diagram in every component (put it once in the capability spec)
- Confuse capability `flows` with component `user_flows` — capability flows are named (Sign-up, Login), component flows are step-by-step actions
- Mix business and technical concerns — constraints in the capability spec are *what*, not *how*

### **Quality Checklist**

Before marking a **capability** spec as `status: "launched"`:
- [ ] `meta` complete (id, purpose, level, owner, status, version)
- [ ] `meta.introduced_in` set to the version when this spec was first created
- [ ] `meta.review_state` is `pm_approved` at minimum; `legal_reviewed` if legal/security constraints present
- [ ] `responsibilities` clearly list what this capability owns end-to-end
- [ ] `flows` named (not just "login" but the full set: sign-up, refresh, logout, reset). A mapping requires a non-empty `id`.
- [ ] `business_value` has user_outcome AND objective
- [ ] `constraints` cover legal, security, and UX
- [ ] `success_metrics` has a primary metric (Phase 2)
- [ ] When product analytics matter: `analytics_events` defined, `derived_from` populated, `uses` includes foundation.analytics_conventions (Phase 2)
- [ ] `roadmap.depends_on` and `enables` populated (Phase 2)
- [ ] `realized_by` populated (Phase 3, engineering-added)
- [ ] `changelog` has at least one entry
- [ ] End-to-end sequence diagram in `diagrams`
- [ ] Refs link to relevant tickets and legal docs

Before marking a **foundation** spec as `status: "active"`:
- [ ] `meta` complete (id, purpose, level, owner, status, version)
- [ ] `meta.introduced_in` set to the version when this spec was first created
- [ ] `meta.review_state` is `approved`
- [ ] `provides` clearly lists what this foundation gives to consumers
- [ ] `used_by` populated (containers and components that reference this)
- [ ] Foundation-specific content fields filled in (not just placeholders)
- [ ] `extends` set if this foundation builds on another
- [ ] `changelog` has at least one entry
- [ ] Refs link to relevant external standards, tickets, or design documents

Before marking a **component or container** as `status: "active"`:
- [ ] `implements` field present with capability ID(s)
- [ ] `uses` field present with foundation ID(s) where applicable
- [ ] `meta` complete (id, purpose, level, owner, version)
- [ ] `meta.introduced_in` set to the version when this spec was first created
- [ ] `meta.review_state` is `eng_approved` at minimum
- [ ] File naming and location correct
- [ ] Behavioral contracts defined
- [ ] Observability instrumented (metrics, SLOs, alerting)
- [ ] Security constraints documented
- [ ] Acceptance criteria measurable
- [ ] `validation.test_strategy` filled in (unit, integration, e2e intent)
- [ ] Edge cases considered
- [ ] Assumptions listed
- [ ] `changelog` has at least one entry
- [ ] Relationships to other specs defined
- [ ] All bidirectional links verified: implements↔realized_by, uses↔used_by, dependencies.internal↔depended_on_by
- [ ] `rollout.strategy` set (not blank); `feature_flag` populated if strategy is `feature_flag` or `dark_launch`
- [ ] `rollout.rollback_trigger` links to an SLO or has an explicit condition

For **AI-native specs** (when meta.type is agent/tool/workflow/tool_registry/state_store/evaluator/guardrail/harness/loop):
- [ ] `ai_config` section present with type-appropriate fields
- [ ] `computation_model` split defined (orchestration / computation / structure)
- [ ] Every AI node has an `output_contract` ref
- [ ] Nodes that select from finite sets use `constrained_inputs` (NodeContext pattern)
- [ ] Tool `computation_type` is accurate (compute vs ai_structured vs hybrid)
- [ ] Tool registries have `mcp_compatible` flag set
- [ ] Evaluators keep datasets external via `dataset_ref` (never inline rows) and use open-ended `metrics[]`
- [ ] Guardrails declare `scope`, `enforcement`, and `fail_mode` (`fail_closed` for destructive/regulated paths)
- [ ] Harnesses declare least-privilege `sandbox`, `permissions`, and `hooks`
- [ ] Loops bound execution with `max_turns` and `termination_criteria`, and scrub PII in `feedback_flywheel`
- [ ] `implementation_hints.ai` populated with framework, output_schema, model

---

**Remember**: SpecPlane specs should be **implementation-agnostic** but **detailed enough** to guide development across any technology stack.

Capability specs are **PM-first**: a capability spec is complete and useful from Phase 1 alone — before any architecture is decided. Engineering adds structure; PM adds value. SpecPlane holds both.

For AI-native components, make the **orchestration / computation / structure** split explicit, constrain AI outputs, and treat tool registries as first-class infrastructure.

The full traceability chain:
```
Capability → System → Container → Component → Observability → Analytics
    ↕               ↕                  ↕
review_state    changelog          test_strategy
(who approved)  (what changed)     (how it's verified)
```
That chain closes the PM ↔ Engineering ↔ QA ↔ Audit loop.

For task-scoped loading of this schema, use the [applicable split](applicable/README.md).
