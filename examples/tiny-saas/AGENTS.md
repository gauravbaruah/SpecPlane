# SpecPlane (this product)

This project uses SpecPlane v9.2.2. Specs live in `specs/`. Schema files live in `specplane/`.

Please leave `specplane/core_prompt/specplane_schema_prompt_v9.2.2.md` out of a coding session.

1. For spec work, open `specplane/core_prompt/applicable/README.md` and load only the section for the task.
2. Skills: specplane-bootstrap, specplane-author, specplane-flows, specplane-implement, specplane-validate, specplane-review, specplane-infer, specplane-explain, specplane-qa.
3. Product requests in natural language use **specplane-implement** (retrieve → change folder → blast → decide → code → check_sync). Please do not slurp `specs/`.
4. Orientation before search: on bug reports, regressions, UI wiring questions, or follow-ups to an open change — even when no promise moves — check recent `git diff` and run `specplane context <path-or-id> --spec-root specs` (or `retrieve` / `blast`; fall back to `python3 tools/specplane/cli.py` if `specplane` is not on PATH) first to locate mapped components and declared `realization.paths` before grepping across the repo. Please do not add git hooks or CI jobs unless you choose to.

Rules:
- Filename without extension equals `meta.id`.
- Capability Phase 1 is valid without architecture.
- Bidirectional links in the same change (`implements` ↔ `realized_by`, `uses` ↔ `used_by`).
- Changelog on live 5C files when `meta.version` changes. In-flight work lives in `specs/changes/`.
- Specs before code when behavior, contracts, events, rollout, or security change. Trivial work: say “no spec impact” and skip the change folder.
