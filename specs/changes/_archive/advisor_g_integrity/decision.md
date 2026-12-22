---
id: decision.advisor_g_integrity
change_id: advisor_g_integrity
status: decided
date: "2026-12-22"
domain: kernel
summary: "Close Advisor G's 5 P1 integrity gaps and 2 P2 provenance reliability/performance fixes without altering schema v9.2.2 or the 12 MCP tool signatures."
affected_spec_ids:
  - component.cli_promote
  - component.cli_blast
  - component.cli_check_sync
  - component.mcp_stdio
  - component.cli_view
---

## Decisions

1. **Historical Intent-Diff fidelity (hybrid snapshot + git parent + unavailable):** Capture `promotion_snapshot.json` at `promote` time (removed on rollback). When reading an archived change, prefer the snapshot, then on-demand `git show <promoted_commit>^:<path>`, and otherwise explicitly mark `before_unavailable: true` — never substituting today's live spec.
2. **CLI/MCP domain outcome parity:** Extract `summarize_operation_outcome` in `kernel.py` and keep `dispatch()` returning text while `_dispatch_with_outcome()` passes `domain_ok`, `summary`, and `risk_tier` to `append_provenance_event()`. Record `execution_status` and `domain_outcome` separately.
3. **Per-worktree graph + proposed-edge overlaps:** Lazily load each sibling worktree's own `Kernel` only when it has open changes, and incorporate proposed structural edges from `delta.yaml` before intersecting blast closures by spec ID.
4. **Static export privacy sanitizer:** Unconditionally strip `source == "worktree"` overlaps, `worktree`/`branch` keys, and local server details inside `_filter_payload_for_export()` with a recursive key-stripping pass covering both full and `--focus` exports.
5. **Scoped CI `SpecPlane-No-Spec-Impact`:** Inspect every commit in `merge_base..HEAD`; ignore commit-level trailers on mixed-impact PRs and fail closed when live spec files or change packets are modified alongside an exemption.
6. **JSONL locking & reverse-block tail:** Stay on append-only JSONL; protect append + atomic `events.meta.json` replacement with `fcntl.flock`, recover count on truncation/corruption, and seek backwards in blocks for `_tail_nonempty_lines()`.
