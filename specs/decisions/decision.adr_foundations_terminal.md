---
id: decision.adr_foundations_terminal
date: "2026-12-16"
status: decided
domain: architecture
summary: "Keep foundations terminal in blast() while surfacing their invariants and waivers"
affected_spec_ids:
  - capability.specplane_blast
  - foundation.error_handling
  - component.cli_blast
change_id: field_seam_hardening
---

## Context

`blast()` intentionally treats foundations as terminal (`used_by` is not expanded recursively across all siblings) to avoid whole-repo graph explosion. During `wheretheheck-v3` field testing, global HTTP error-handling collisions (`403` triggering local cache wipes) slipped past slice blasts because foundation invariants were not visible.

## Decision

Keep foundations terminal in the graph walk, and surface declared `invariants[]` and matching `waivers[]` directly inside `blast()` and `impact()` output alongside cross-capability `entity_seams` and container `runtime_assumptions[]`.
