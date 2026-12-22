---
name: specplane-review
description: Milestone and pre-production cross-slice seam review across live capabilities, containers, and foundations. Use before staging-to-production cutover or major releases to surface cross-capability delete/cleanup collisions, async webhook or worker races, tenancy and foundation invariant gaps, and container runtime_assumptions drift. Do not use for daily slice implementation (use specplane-implement) or structural YAML linting (use specplane-validate).
---

# SpecPlane Review

Run a lean, milestone-level **cross-slice seam review** before staging-to-production cutover or major releases. Keep daily slice work in `specplane-implement` and structural YAML checks in `specplane-validate`.

## Load

1. `specplane/core_prompt/applicable/README.md`
2. `specplane/core_prompt/applicable/04-capability.md` (flows, `entities`, `uses_entities`)
3. `specplane/core_prompt/applicable/05-foundation.md` (`invariants`, `waivers`)
4. `specplane/core_prompt/applicable/06-system-container-component.md` (`container_architecture.runtime_assumptions`, `resources`, `external_systems`)

Do not load the full master prompt. Do not slurp raw source across the repo; use the SpecPlane CLI and read only declared `realization.paths` where a seam needs verification.

## Kernel

Prefer `specplane` on PATH; fall back to `python3 tools/specplane/cli.py <cmd> ...` only if `specplane` is not on PATH.

Set `SPECPLANE_CALLER=agent_skill`. If a command prints a line starting with `SpecPlane ·`, quote that line unchanged.

```bash
SPECPLANE_CALLER=agent_skill specplane validate --spec-root specs --strict
SPECPLANE_CALLER=agent_skill specplane list_gaps --spec-root specs
SPECPLANE_CALLER=agent_skill specplane blast <id> --spec-root specs
SPECPLANE_CALLER=agent_skill specplane impact <id> --spec-root specs
SPECPLANE_CALLER=agent_skill specplane retrieve <id> --spec-root specs
SPECPLANE_CALLER=agent_skill specplane context <id-or-path> --spec-root specs
SPECPLANE_CALLER=agent_skill specplane timeline --decisions-only --spec-root specs
```

## Four Seam-Review Lenses

Walk the live graph (`capabilities/`, `containers/`, `foundations/`) and open `changes/` across these four lenses:

1. **Cross-capability `malloc -> free` & delete cascades:**
   - Inspect `entity_seams` from `blast` / `impact` and capability `entities[]` / `uses_entities[]` / `disposal.delete_cascade`.
   - Check whether rows, foreign keys, `CHECK` constraints, or client/local-storage states created in one capability break or leak during `delete`, `leave`, `revoke`, or `cancel` flows in another capability.

2. **Async follow-ups, webhooks, retries & stuck states:**
   - Inspect capabilities and 3P `external_systems` boundaries for multi-step or delayed events (e.g., an older subscription cancellation webhook arriving after an upgrade, deduplication rows committed before processing completes, queued worker jobs orphaned when a user/tenant leaves, or client/PWA states stuck in `"sending"` across restarts/updates).

3. **Tenancy boundaries & foundation invariants:**
   - Inspect `foundation_invariants` and `waivers` surfaced by `blast` / `impact` (`governance` perspective).
   - Check for shared HTTP status or global error-code semantic collisions (e.g., global `403` handler vs business-rule denial), missing tenant scoping on reads/writes/deletion tombstones, and gaps in negative invariant (`must_not:`) coverage on billing, tenancy/auth, deletion, and webhooks.

4. **Container `runtime_assumptions` & boot contracts:**
   - Inspect `container_architecture.runtime_assumptions`, `resources[]` teardown/drain bounds, and `system_context.external_systems`.
   - Verify whether ingress proxy hop counts, load balancer topology, or required production environment variables (`fail_fast` boot vs silent localhost/disk fallback) match current deployment assumptions.

## Decision Lineage & Local Loop Friction (optional diagnostic)

- Check `specplane timeline --decisions-only --spec-root specs` for open/proposed ADRs or superseded decisions whose constraints may still be drifting in live specs.
- Optionally read gitignored `.specplane/events.jsonl` read-only to spot recurring local `check_sync`/`run` failure hotspots or cross-worktree overlap churn. Treat it strictly as **ephemeral local diagnostic evidence** — never promote retry history into live spec truth.

## Out of Scope

Do **not** turn `specplane-review` into a language-level static analyzer. Implementation slips such as `??` vs `||`, unguarded `decodeURIComponent`, missing React `ErrorBoundary`, `MediaStream` unmount cleanup, or unread `fetch` response bodies belong to linters, typechecks, and code-level pre-launch audits — not SpecPlane YAML.

## Output & Write Rules

- Report prioritized seam findings anchored to exact spec IDs (and declared `realization.paths` where inspected).
- Record unanswered behavior as `open_questions` or propose candidate `fix` / `evolve` change folders (`specs/changes/<slug>/`) with `must_not:` sensors in `success.yaml`.
- Never invent behavior and never edit live 5C YAML directly.
