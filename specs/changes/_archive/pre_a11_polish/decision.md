---
id: decision.pre_a11_polish
change_id: pre_a11_polish
status: decided
date: "2026-12-22"
domain: kernel
summary: "Close Advisor C's final pre-a11 findings: clean incremental build/lib kit caches, enforce unique keyed list IDs, fail closed on implicit list drops with explicit patch.remove/allow_drop, and wire sticky pr-summary into the optional CI gate template."
affected_spec_ids:
  - component.cli_init
  - component.cli_validate
  - component.cli_promote
  - component.cli_check_sync
---

## Decisions

1. **Stale `build/lib/` cleanup:** Clean `build/lib/specplane/_specplane_kit` in `packaging/build_backend.py` during `build_wheel`/`build_sdist` so incremental builds never pack deleted kit files.
2. **Unique keyed list IDs & protected `id`:** Reject duplicate `id` values in `flows`, `entities`, `invariants`, `diagrams`, `guardrails`, and `evaluators` during validation; forbid `patch.set` mutating a keyed item's own `id` or introducing duplicate `id`s.
3. **Fail-closed list drops:** Require explicit `patch.remove` or `allow_drop: true` whenever `patch.set` replaces a keyed list without preserving existing item IDs.
4. **Sticky `pr-summary` CI comment:** Add a fork-safe, CodeQL-safe sticky PR comment step to `.github/workflows/specplane-gate.yml` using `fs.readFileSync('/tmp/specplane-pr-summary.md')`, and document it alongside `SpecPlane-No-Spec-Impact` and best-effort Windows locking in `docs/ci.md`.
