---
name: specplane-flows
description: >-
  Enhance SpecPlane capability flows with optional journey, object-lifecycle,
  and information-flow richness. Use when the user asks to review, complete,
  or improve user journeys, UX/info flows, object lifecycles, malloc-use-free
  completeness, or what is missing on a flow. Do not invent unanswered behavior.
---

# SpecPlane Flows

Review and enrich `capability.flows`. Do not add a sixth C. Do not require every file to have journey + lifecycle + information.

## Load

1. `specplane/core_prompt/applicable/README.md`
2. `specplane/core_prompt/applicable/04-capability.md` (flow mapping + `open_questions`)
3. If a component realization is in scope: `06-system-container-component.md` (`planning.user_flows` stays a sliver)

Do not load the full master prompt.

## PRE

When you have a capability id:

```bash
SPECPLANE_CALLER=cursor_skill specplane retrieve <id> --spec-root specs
```

Fall back to `python3 tools/specplane/cli.py retrieve <id> --spec-root specs` only if `specplane` is not on PATH.

Do not slurp `specs/`. Open only files the CLI named.

If a command prints a line that starts with `SpecPlane ·`, quote that line in the reply the user sees, unchanged. If it does not, do not invent a SpecPlane receipt. Do not say SpecPlane caught a bug or revised the code unless that printed line says so.

## What to do

1. **Keep the string index.** Existing `flows: ["Sign-up", "Login"]` stays valid. Promote a string to a mapping only when this file needs the richness.
2. **Ask which kinds this file needs** (not all three by default):
   - **journey** — where the person starts, paths, how it ends
   - **lifecycle** — `malloc → use → free` for objects this flow creates
   - **information** — collected, moved, retained, destroyed
3. **Walk the implied envelope and lifecycle completeness.**
   - **Domain Object Lifecycle (on owning capability):** Check `entities[]` (`id`, `states`, `terminal_states`, `transitions` with triggers/guards/actors, `stores`, and `disposal.delete_cascade`). Ensure single-source ownership: cross-capability reads use `uses_entities[]` or flow mapping `entity_ref`.
   - **Runtime Resources (on container / component):** Check `implementation.resources[]` (or `container_architecture.resources[]`) for runtime handles (`name`, `kind`, `init: lazy|eager`, `bounds`, `failure_mode`, `teardown`). Ensure creation, bounds, failure behavior, and teardown/drain on shutdown are explicit.
   - For each journey: entry, stages, success, abandonment, exceptions, recovery.
4. **Flow Diagrams and Taxonomy (`diagram_role`):**
   - When drawing flow diagrams, declare explicit `diagram_role` values:
     - `user_interaction`: Actor-facing steps, UI transitions, screens, prompts, synchronous feedback.
     - `info_trust_boundary`: Data movement across container and 3P trust boundaries, auth checks, PII egress, webhook verification, external API calls.
     - `data_persistence`: State writes, caches, queues, stores, entity state transitions, retention/purge cascades.
   - **Container and 3P Subgraph Conventions:**
     - Wrap deployable containers in Mermaid `subgraph container_<name>["Container: ..."] ... end`.
     - Clearly mark external 3P boundaries (e.g., `subgraph ext_<id>["3P: Stripe (External)"] ... end`).
     - Annotate boundary-crossing edges with the control applied (e.g., `-->|"TLS + JWT + scope check"|` or `-->|"HMAC webhook verify"|`).
5. **Do not invent answers.** If terminate/recover/ownership/retention is unspecified, write an `open_questions` item (`question`, optional `id` / `raised_from` / `status: open`). Capability-level `open_questions` or component `validation.open_questions` — same slot family; do not add a second key.
6. **Stories are a lens.** One or two `stories:` rows as evidence is fine. Do not generate a Jira-sized `user_stories` list.
7. **Cross-capability journeys are composed.** Do not copy a Discover→Cancel saga into every capability. Record the piece this file owns; note other capability ids in `open_questions` or `raised_from` if a hop is missing.
8. **External guidance is optional.** Web/UX research may be labeled `External guidance` and become questions or suggested spec edits. It is not law. Do not stuff best-practice essays into YAML.
9. **Components realize pieces.** You may set `planning.user_flows.flow_ref`. Do not copy lifecycle tables onto the component.

## Write rules

- In-flight work goes in `specs/changes/<slug>/` when this is an evolve of a live capability. New Phase 1 capabilities may take mappings on the live file.
- Prefer inference → questions → (after a human answers) spec mutation. Resolved questions graduate into the mapping (`lifecycle`, `recovery`, …) and get `status: resolved`.
- After edits: `specplane validate --spec-root specs` (fallback: `python3 tools/specplane/cli.py validate --spec-root specs` only if `specplane` is not on PATH).

## Done when

The file is more digestible (named pieces + only the kinds it needs), gaps are **questions** not invented requirements, and a string-only neighbor file was left string-only.
