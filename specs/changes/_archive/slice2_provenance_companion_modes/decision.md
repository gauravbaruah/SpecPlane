---
id: decision.slice2_provenance_companion_modes
change_id: slice2_provenance_companion_modes
date: 2026-12-22
status: decided
summary: "Per-worktree append-only .specplane/events.jsonl merged read-only in viewer, non-blocking direct/indirect blast overlaps escalating to governed, and observe/review/governed boundaries."
affected_spec_ids:
  - capability.specplane_viewer
  - capability.specplane_blast
  - capability.specplane_check_sync
  - capability.specplane_run
  - capability.specplane_change_ledger
  - component.cli_view
  - component.cli_blast
  - component.cli_check_sync
  - component.cli_run
  - component.cli_init
  - component.mcp_stdio
---

# Slice 2 Design Decisions (Locked 2026-12-22)

1. **Multi-worktree provenance storage:** Each worktree appends only to its own gitignored `<worktree>/.specplane/events.jsonl` (no cross-worktree lock races). `specplane view` merges events read-only across active git worktrees via `git worktree list --porcelain`, tagging each row with `worktree` and `branch`.
   - *Rejected:* Single shared log inside `.git/specplane/events.jsonl` (write contention across parallel agents) or current-worktree-only view (blind to parallel worktrees).
2. **Quiet Companion UI placement:** Keep the top navbar unchanged (`Live · Changes · Timeline · Decisions · Gaps · Activity`). Add a compact 1-line live status strip under the navbar in `--watch` mode when provenance events exist (hidden in embed/export), a full filterable **Repo Provenance** feed in **Activity** (leaving `Copy summary` counts-only), and a per-change **Provenance** drawer inside Intent-Diff **Criteria & Evidence**.
   - *Rejected:* Adding a 7th top-level navbar tab or hiding live feedback exclusively inside Activity.
3. **Cross-change & cross-worktree blast overlap:** Distinguish **direct** overlap (shared direct target ID) from **indirect** blast overlap (intersecting non-foundation blast closures; terminal foundations excluded from indirect overlap). Surface non-blocking warnings in `blast`, `build_change_projection`, Viewer Risk/Seam banner, and `pr-summary`, and auto-escalate `risk_tier` to `governed`.
   - *Rejected:* Failing `check_sync` on overlap (breaks parallel exploration) or advisory-only without risk-tier escalation.
4. **Log lifecycle & 10K-event milestone:** `.specplane/events.jsonl` is append-only forever on disk (zero data loss). Track exact event count in a gitignored sibling `.specplane/events.meta.json` in O(1), emit one non-blocking `stderr` notice at every 10,000-event milestone (never `stdout`, keeping `--json`/MCP clean), and display live event count + file size (with an amber archival note at ≥10,000) in the Activity Repo Provenance header. The viewer tail-reads the latest 200 events across worktrees and filters by worktree and change slug.
   - *Rejected:* Auto-rotating/truncating at 5,000 lines.
5. **No install-time DB prompt; local vs. team/CI scope:** Do not prompt for an event sink database during `specplane init`; instead disclose `.specplane/events.jsonl` growth and `SPECPLANE_PROVENANCE=0` opt-out alongside the local usage notice. Stamp every event with `schema_version: 1` and `scope: "local" | "ci"` (`"ci"` when `SPECPLANE_CALLER=github_action` or `CI=true`) so local agent chatter stays cleanly separable from future team/CI ingestion.
6. **Risk-tiered operating modes (`observe` / `review` / `governed`):**
   - `observe`: `evidence_contract: exempt` or trivial no-behavior edits only (no pre-code pause; silent Moment #1).
   - `review`: standard behavioral `fix`/`evolve` with no elevated triggers (1-line Moment #1 invite + brief confirmation).
   - `governed`: `new_capability`, `foundation_invariants`, `entity_seams`, `runtime_assumptions`, `decision_checkpoint`, `retired_spec`, or `blast_overlap` (escalated warning + mandatory Architecture/Seam checkpoint before code).
   - *Rejected:* Blanket `observe` default or expanding `observe` to unreviewed behavioral fixes.
7. **Universal `agent_skill` caller label (no per-tool skill forks):** Portable `SKILL.md` files under `.agents/skills/` and `.cursor/skills/` set `SPECPLANE_CALLER=agent_skill` instead of hardcoding `cursor_skill`, avoiding N×9 tool-specific skill copies. Both `_CALLERS` (`telemetry.py`) and `_PROV_CALLERS` (`kernel.py`) add `agent_skill` and `antigravity_skill` while continuing to accept existing tool-specific labels (`cursor_skill`, `claude_skill`, `codex_skill`, `mcp`, `human_cli`, `github_action`, `pre_commit_hook`).
   - *Rejected:* Forking skills per IDE/agent tool or sniffing IDE environment variables.
