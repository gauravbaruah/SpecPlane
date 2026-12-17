# SpecPlane Schema v9.2.2 — README

**5C Model + Capability-First + Foundations + Analytics, Privacy, QA, Runtime Assumptions, ADRs & Shared Realization** — A systematic framework for designing software at every level of abstraction, from business intent to deployed components.

## Overview

v9.2.2 builds backward-compatibly on v9.2.1, v9.2.0, and v9.1.0 (every valid v9.1.0, v9.2.0, and v9.2.1 spec remains valid). It preserves all v9.2.1 features (Capability-first design, Foundations with `invariants`/`waivers`/`extends`, AI-native components, sink-agnostic analytics/observability/PII-PHI contracts) and freezes `v9.2.1` as shipped while formalizing the **v9.2.2** additions:

- **`container_architecture.runtime_assumptions[]`** (Rule 37) — Infrastructure/topology assumptions (`proxy_hops`, `fail_fast` env checks, drain contracts) that containers depend on.
- **Durable ADR / Decision Index (`specs/decisions/decision.<id>.md`)** (Rule 38) — Standalone decision records with bidirectional `supersedes`/`superseded_by` chains surfaced by `timeline`, `retrieve`, and `context`.
- **`implementation.realization.shared_paths[]`** (Rule 39) — Repo-relative paths of shared runtime files (for example `cli.py` or `kernel.py` shared across sibling CLI components) so `check_sync`, `reconcile`, and `context` satisfy shared coverage when any owning sibling is covered rather than forcing every sibling into unrelated changes.
- **Declarative `delta.yaml` `patch:` ops** — `set_status`, `set`, and `append` applied atomically on `specplane promote`.

## Key Characteristics

| Aspect | v9.2.2 |
|--------|--------|
| **Model** | 5C: Capability, System, Container, Component, plus Foundations. Code is realization, not a fifth C. |
| **File layout** | `capabilities/`, `foundations/`, `decisions/`, `system.*.yaml`, `containers/`, `components/<container>/`, `changes/` |
| **Capability-first** | Business value modeled before any container/component; optional `entities` and `uses_entities` |
| **Foundations** | Cross-cutting specs with optional `invariants`, `waivers`, and cycle-checked `extends` |
| **Container & 3P depth** | 8 container types, optional container constraints/observability/rollout/diagrams, `runtime_assumptions`, rich `external_systems` |
| **Analytics, Privacy & Observability** | Sink-agnostic analytics event alignment, `pii_safe`/`pii_fields` safety, `rollback_trigger` ↔ observability signal correlation, `correlation.join_key` |
| **Component realization** | `implementation.realization.paths` (component-owned) and `implementation.realization.shared_paths` (shared across siblings) |
| **AI-native** | Agents, tools, workflows, tool registries, state stores, evaluators, guardrails, harnesses, loops |
| **Two axes** | Structural (C4) + value (Capability) |
| **Versioning & review** | `version`, `review_state`, `changelog`, `introduced_in`, `deprecated_in`; v9.2.1, v9.2.0, and v9.1.0 backward-compatible |

## File Organization

```
specs/
├── capabilities/
│   └── capability.<name>.yaml
├── foundations/
│   ├── foundation.design_system.yaml
│   ├── foundation.api_conventions.yaml
│   ├── foundation.security_baseline.yaml
│   ├── foundation.analytics_conventions.yaml
│   ├── foundation.observability_standards.yaml
│   ├── foundation.privacy_consent.yaml
│   ├── foundation.ai_guidelines.yaml
│   └── ...
├── decisions/
│   └── decision.<slug>.md
├── system.<system_name>.yaml
├── containers/
│   ├── container.<container_name>.yaml
│   └── ...
└── components/
    └── <container_name>/
        ├── component.<component_name>.yaml
        ├── component.tool.<name>.yaml
        └── ...
```

## The 5C Model

- **Capability** — Cross-cutting business concern, PM-owned, spans multiple containers/components
- **System** — System boundaries and actors (C4 Level 1)
- **Container** — Deployable units (C4 Level 2)
- **Component** — Logical building blocks (C4 Level 3)
- **Code** — Implementation (outside SpecPlane)

Capabilities and C4 are **two axes**: one capability can span many containers/components; one component can implement multiple capabilities.

## Two forms of the v9.2.2 prompt

| Form | Path | Use |
|---|---|---|
| **Reference** | `specplane_schema_prompt_v9.2.2.md` | Complete prompt. Schema edits. Do not dump into a coding agent. |
| **Applicable** | `applicable/README.md` and `01`–`11` | Same content, split. Load only the section the task needs. |

If a section and the reference disagree, the reference is canonical.

## Related Files

- **Reference prompt**: `specplane_schema_prompt_v9.2.2.md`
- **Applicable split**: `applicable/README.md`
- **Foundations**: `specplane/foundations/*.yaml`
- **Repo router**: `AGENTS.md`
- **Archived v9.2.1 prompt**: `archived/specplane_schema_prompt_v9.2.1.md` (`archived/README_v9.2.1.md`)
