---
id: decision.adr_shared_realization_paths
date: "2026-12-16"
status: decided
domain: architecture
summary: "Represent co-realized files with implementation.realization.shared_paths so sibling coverage satisfies check_sync"
affected_spec_ids:
  - capability.specplane_reconcile
  - capability.specplane_check_sync
  - capability.specplane_validate
  - component.cli_reconcile
  - component.cli_check_sync
  - component.cli_validate
change_id: release_0_1_0a10
---

## Context

When multiple subcommand components share a dispatch file such as `tools/specplane/cli.py` or `tools/specplane/kernel.py`, listing those shared files under every component's `implementation.realization.paths` forced unrelated changes to list every sibling component ID to pass `check_sync`.

## Decision

Introduce optional `implementation.realization.shared_paths[]` (Rule 39, v9.2.2) without duplicating files between `paths` and `shared_paths`. `reconcile` and `context` match both lists, and `check_sync` treats a shared file as covered whenever at least one sibling component declaring it in `shared_paths` is covered.
