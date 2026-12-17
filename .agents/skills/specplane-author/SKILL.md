---
name: specplane-author
description: Create or expand SpecPlane YAML specs (capability, foundation, system, container, component, AI-native types). Use when the user explicitly asks to write, add, or update a specification file. If they described a product change in natural language, use specplane-implement instead.
---

# SpecPlane Author

## Load

1. Read `specplane/dialect.md` for the nouns, verbs, and how little YAML is enough.
2. Read `specplane/core_prompt/applicable/README.md`.
3. Read `03-shared-meta.md`.
4. Read **only** the type section:
   - capability → `04-capability.md`
   - foundation → `05-foundation.md` and copy shape from `specplane/foundations/` if starting from boilerplate
   - system / container / component → `06-system-container-component.md`
   - agent / tool / workflow / evaluator / tool_registry / state_store / guardrail / harness / loop → `06` then `07-ai-native.md`
5. Skim the matching example in `10-worked-examples.md` if the type is capability or component.
6. If the user wants journey / lifecycle / information-flow richness or “what’s missing on this flow,” also load `specplane-flows`. String `flows` remain valid; mappings are optional.

Do not load `specplane_schema_prompt_v9.2.2.md` unless a field is missing from those sections. Default schema is **v9.2.2** (backward-compatible with **v9.2.1**, **v9.2.0**, and **v9.1.0**).

### v9.2.0–v9.2.2 Authoring Affordances
When authoring or expanding specs, leverage the v9.2.0, v9.2.1, and v9.2.2 capabilities where appropriate:
- **Capabilities:** Domain object lifecycles via `entities[]` (with `states`, `terminal_states`, `transitions`, `stores`, `disposal.delete_cascade`) and cross-capability references via `uses_entities[]` or flow `entity_ref`.
- **Foundations:** Enforceable cross-cutting rules via `invariants[]`, scoped exceptions via `waivers[]`, and hierarchical composition via `extends[]`.
- **System Boundaries:** Detailed 3P external contracts in `system_context.external_systems[]` (auth, scopes, test_vs_live, rate_limit, timeout_s, retry, failure_mode, webhook_verification, idempotency, pii_egress, owner_component).
- **Containers (v9.2.0 / v9.2.2):** 8 recognized `container_architecture.type` values (`web_app`, `api_service`, `worker`, `cli`, `mobile_app`, `data_model`, `agentic_backend`, `evaluations`) plus optional container-level `resources[]`, `runtime_assumptions[]` (v9.2.2), `technical_constraints`, `observability`, `rollout`, and `diagrams`.
- **Components & Decisions (v9.2.0 / v9.2.2):** Typed mapping items in `implementation.contracts` (`apis`, `events`, `states`), runtime handles via `implementation.resources[]`, `implementation.realization.paths` / `shared_paths` (v9.2.2), and durable ADRs under `specs/decisions/decision.<id>.md` (v9.2.2).
- **Diagrams:** Typed role tagging with `diagrams[].diagram_role` (`user_interaction`, `info_trust_boundary`, `data_persistence`) and Mermaid container/3P subgraph conventions.
- **AI-Native Component Contracts (v9.2.1, all under `level: "component"`, requiring `ai_config`):**
  - `evaluator`: offline/online/both `mode`, external `dataset_ref` (never inline rows), `seed_sources[]`, open-ended `metrics[{name, threshold, scoring_method?, weight?}]`, optional `regression_gate` and `sample_rate`.
  - `guardrail`: `scope` (`input|output|tool|runtime`), `policy`, `enforcement` (`block|redact|confirm|fallback|log`), `fail_mode` (`fail_closed|fail_open`), optional `targets[]`, `circuit_breaker`, `privacy_foundation`.
  - `harness`: `sandbox`, `permissions[]`, `context_budget`, `hooks[]`, optional `tool_policy`, `mcp_servers[]`.
  - `loop`: `termination_criteria[]`, positive integer `max_turns`, optional `budget`, `compaction`, `escalation`, and `feedback_flywheel` (`signals[]`, `target_dataset_ref`, `pii_scrubbed`).

## Procedure

1. If this is a **product change** (behavior, or a new promise in natural language), stop and follow `specplane-implement`. Do not write a new capability file until that skill’s intent gate has an answer, unless the human pasted a decided spec. Do not silently patch live YAML.
2. If `specplane` is on PATH (or `tools/specplane/cli.py` exists) and you have an id, run `specplane retrieve <id> --spec-root specs` first (fallback: `python3 tools/specplane/cli.py retrieve <id> --spec-root specs` only if `specplane` is not on PATH). Do not slurp `specs/`.
3. Identify level and (for components) `meta.type` / `meta.domain`.
4. **Where to write:**
   - The human pasted a decided spec, and there is no live id: Phase 1 live file is OK (`responsibilities`, `flows`, `business_value`, `constraints`).
   - In-flight work or an open change: put ADDED/MODIFIED YAML in `specs/changes/<id>/`, not as a changelog novel on the live file.
5. Set `meta.id` to the filename without extension. Use snake_case ids.
6. If adding `implements`, `uses`, or internal dependencies, update the other side of the link in the same change.
7. Add a `changelog` row and bump `meta.version` only on **live** 5C files. Change-folder YAML (`proposal` / `delta` / `success`) is not 5C meta.
8. Run `specplane validate --spec-root specs` in this session (fallback: `python3 tools/specplane/cli.py validate --spec-root specs` only if `specplane` is not on PATH). Do not add git hooks or CI.
9. Summarize what was authored and what is still Phase-incomplete. If validate prints a line that starts with `SpecPlane ·`, quote that line in the reply the user sees, unchanged. Do not invent a SpecPlane receipt.
