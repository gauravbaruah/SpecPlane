# Changelog

All notable changes to SpecPlane are documented in this file.

## [0.1.0a10] — 2026-12-16
- **Schema `v9.2.2` (with `v9.2.1` frozen as shipped in `0.1.0a4`):** Archived the pre-`0.1.0a10` `v9.2.1` reference into `specplane/core_prompt/archived/` and promoted **v9.2.2** as the default schema (100% backward-compatible with `v9.2.1`, `v9.2.0`, and `v9.1.0`), gating Rules 37 (`runtime_assumptions`), 38 (`specs/decisions/` ADRs), and 39 (`implementation.realization.shared_paths`) on `schemaVersion >= 9.2.2` (or `--strict`).
- **Field-seam hardening:** Kept foundations terminal in `blast()` while surfacing declared `invariants[]` (with `must_not`) and `waivers[]`, cross-capability `entities` / `uses_entities` seams, and container `container_architecture.runtime_assumptions[]` (Rule 37) in `blast` and `impact`; added first-class negative invariant sensors (`must_not:`) in `success.yaml`; added the 3-question Lifecycle Seam Trigger to `specplane-implement`; and shipped the milestone `specplane-review` skill.
- **Durable ADRs & Git-Native Product Timeline:** Added validated Markdown ADRs (`specs/decisions/decision.<id>.md`, Rule 38) surfaced by `blast`, `impact`, `retrieve`, `context`, and `timeline`; added optional `promote --pr <#ref>` stamping and automatic `opened:` backfill on promote; resolved read-time `promoted_commit` from git archive history (with shallow-clone `fetch-depth: 0` warning and `shallow_clone_warning` flag); and added `specplane timeline` / `specplane history --timeline` (Markdown, JSON, and Mermaid output).
- **Promote fidelity, `delta.yaml` `patch:`, and `shared_paths`:** Added atomic `delta.yaml` `MODIFIED[].patch:` ops (`set_status`, `set`, `append`), post-promote verification, `implementation.realization.shared_paths` (Rule 39) with sibling-satisfied `check_sync` coverage, bound-check-gated `planned_after_promotion` advisories + proactive `set_status: active` graduation hints on `promote`, and clean `list_gaps` buckets (`planned_after_promotion`, `unmapped_realization`, `capability_hotspots`).
- **Viewer v2 (`specplane view --export`) & 12-tool MCP:** Rendered non-open (`deferred` / `superseded` / `failed`) changes, linked ADRs, and an interactive Milestone/Timeline view; added offline static `specplane view --export` with deep-link URL params and `?embed=1`; exposed read-only `validate` and `timeline` over stdio MCP (**12 tools total**); and self-dogfooded SpecPlane's own specs, ADRs, and `examples/tiny-saas/`.

## [0.1.0a9] — 2026-12-07
- **Slim default `specplane init` (`--vendor-cli` & no `archived/`):** `specplane init` no longer vendors `tools/specplane/` (~3.5 MB viewer + scripts) or `specplane/core_prompt/archived/` (484 KB) by default, shrinking initial repo additions from ~5.6 MB / 113 files to ~410 KB / ~58 files. Pass `--vendor-cli` to opt in for offline/CI repos (`--kit-only` kept as a hidden alias).
- **One-step example (`specplane init --example tiny-saas`):** Bundled `examples/tiny-saas/{specs,src,README.md}` so users can explore a populated spec graph locally in 30 seconds without cloning the repo.
- **Quiet first `check_sync` & plain-English empty state:** `reconcile`/`check_sync` ignore `specplane/`, `tools/specplane/` (when unmapped), and `specplane.config.json`; `evidence_contract: legacy` is omitted when no `--change` slug is scoped; and `init`, `validate`, `check_sync`, and `list_gaps` emit plain-English get-started prompts on empty projects.
- **CLI & MCP polish:** Added `-V`/`--version` and `prog="specplane"` (avoiding logging `--help`/`--version`/parse errors as `"usage"` events); defaulted bare `specplane usage` to `status` and hid the `telemetry` alias; disclosed `CLAUDE.md` writes and local usage logging during `init`; stripped appended `@AGENTS.md` and `.specplane/` cleanly on `uninstall` (plus ignoring `**/.specplane/project_id` in `.gitignore`); and added closest-ID suggestions on `not found` errors across `blast`, `retrieve`, `impact`, and `context`.
- **Standing black-box first-run smoke suite (`test_first_run_smoke.py`):** Added clean-wheel subprocess smoke tests covering `--version`, `--help`, bare `usage`, slim `init`, quiet first `check_sync`, `--example tiny-saas`, closest-ID `blast`, and clean `uninstall` into CI and `release_0_1_0a9`.

## [0.1.0a8] — 2026-12-06
- **`specplane/` Python package layout (`specplane.cli:main`):** Moved all installed modules and the bundled `_specplane_kit` into the `specplane/` package (`site-packages/specplane/...`) instead of top-level `cli.py`, `view.py`, `validate.py`, `kernel.py`, and `telemetry.py` modules, preventing `site-packages` module name collisions when installing with `pip install specplane`.
- **PyPI Trove classifiers:** Added `classifiers` starting with `Development Status :: 3 - Alpha` in `pyproject.toml`.
- **MCP tool disambiguation:** Sharpened `retrieve` vs `context` and `blast` vs `impact` tool descriptions in `mcp_stdio.py` so agents and directories see plainly when to use each tool.

## [0.1.0a7] — 2026-12-06
- **Bounded `context` and `retrieve` history (`--history {recent,all,none}`):** Default both `specplane context` and `specplane retrieve` to a compact top-3 recent history digest (omitting `touched_ids` fan-out and truncating long summaries) with a pointer to `--history all` or `specplane history` when older archived changes are omitted.
- **`context` layout and deduplication:** Emit `specification`, active `change`, declared `implementation` paths, and `evidence` **before** a single deduplicated `history` section at the bottom when a file maps to multiple components.
- **MCP `context` tool (10 tools total):** Expose read-only `context(target, change?, history?, spec_root?)` over `specplane mcp` alongside optional `history` mode on `retrieve`.
- **Orientation-first skills & consuming `AGENTS.md`:** Tighten `specplane-implement`, `CONSUMING_AGENTS`, `dialect.md`, and `.cursor/rules/specplane-core.mdc` so agents run `git diff` and `specplane context` / `retrieve` first on bug reports, regressions, and open-change follow-ups before grepping across the repo.

## [0.1.0a6] — 2026-12-04
- **MCP `run` default repo:** Default `repo` to `spec_root.parent` instead of process `cwd` so global MCP configs passing `--spec-root` execute bound checks in the right project root.
- **MCP `run` safety annotations:** Declare `destructiveHint: true` and `openWorldHint: true` on `run`.
- **MCP `check_sync` clarity:** Clarify tool description that a coverage pass establishes declared coverage, not behavioral verification.
- **Registry identity:** Switch `server.json` and `PYPI.md` (`mcp-name:`) to `dev.specplane/specplane`.

## [0.1.0a5] — 2026-12-04
- **Dual-framing stdio MCP (`mcp_stdio.py`):** Support standard MCP newline-delimited JSON (`{...}\n`) alongside legacy UTF-8 byte-accurate `Content-Length:` LSP framing, replying in kind; add `ping`, `-32700` parse-error recovery, and `initialize` protocol version negotiation (`2024-11-05`–`2025-11-25`).
- **MCP `check_sync` Git parity:** Share CLI Git change discovery (`default_changed_ids` + `unmapped_changed`) so omitting `changed_ids` never yields a vacuous pass.
- **MCP metadata & error semantics:** Semantic descriptions, parameter descriptions, and MCP `annotations` on all 9 tools; `isError: true` on tool execution failures; `serverInfo.version` sourced from `telemetry.VERSION`; `invoked_via: "mcp"` telemetry.
- **Skills install-path fix:** All 8 skills (`.agents/skills/` and `.cursor/skills/`) call `specplane <cmd>` first, falling back to `python3 tools/specplane/cli.py`.
- **Marketplace & CI:** Added `server.json`, `glama.json`, per-project `--spec-root` MCP setup docs, and a clean-venv `wheel-smoke` CI job.

## [0.1.0a4] — 2026-12-03
- **Schema `v9.2.1`** (backward-compatible with `v9.2.0` and `v9.1.0`): expanded `container_architecture.type`, typed component contracts, foundation `invariants[]`/`waivers[]`/`extends` validation, rich `system_context.external_systems[]` 3P boundary contracts, owning-capability `entities[]` and Container/Component `implementation.resources[]`, `diagrams[].diagram_role`, sink-agnostic analytics & observability rules, PII/PHI privacy foundation boilerplates, and full AI-native component types (`evaluator`, `guardrail`, `harness`, `loop`).
- **Honest kernel & promote-before-merge:** `validate` on live specs + open changes, explicit `reconcile` coverage (`12/12` on SpecPlane itself), `list_gaps` sensor breakdown, `history` terminal outcomes, immutable local run records + committed `evidence.json` staleness detection, `promote --dry-run` + `replace`/`retire` ops, 3-dimension lifecycle (`bit`, `acceptance`, `activation`), and QA checklist / MCP handoff (`specplane-qa`).
- **Live-watch local viewer (`specplane view`):** `--port`, `--watch` SSE auto-reload with non-crashing YAML error banner, global search (`/`), 5C level filter pills, newest-first sortable/filterable Changes & History tables, and `Auto-projected` Mermaid diagrams.

## [0.1.0a3] — 2026-11-03
- Initial pre-release kernel CLI, local viewer, and kit installer (`specplane init`).
