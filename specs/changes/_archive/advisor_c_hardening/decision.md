---
id: decision.advisor_c_hardening
change_id: advisor_c_hardening
date: 2026-12-22
status: decided
summary: "Adopt Advisor C pre-0.1.0a11 hardening: direct-touch governed escalation, keyed patch paths and item diffs, self-ignoring .specplane/.gitignore, default --focus-depth 1, decoupled local provenance, and full CI suite."
affected_spec_ids:
  - capability.specplane_blast
  - capability.specplane_change_ledger
  - capability.specplane_viewer
  - capability.specplane_retrieve
  - component.cli_blast
  - component.cli_view
  - component.cli_retrieve
  - component.cli_init
---

# Advisor C Hardening Decisions (2026-12-22)

1. **Direct-touch `governed` trigger scoping:** Blasted invariants, entity seams, runtime assumptions, settled decisions, and indirect overlaps remain visible in `risks` and advisory notes, but only escalate `risk_tier` to `governed` when the change actually touches them (or is a `new_capability` / `retired_spec` / `direct` overlap / `open` or `proposed` decision). Prevents alert fatigue where a footer-typo fix triggers `governed`.
2. **Keyed list-item diffs, drop warnings, and `field[key].sub` patch paths:** Support keyed path targeting (`flows[renewal_charge].stages`) across validation, apply, verify, and overlap detection; emit human-readable `item_diffs` in `pr-summary` and Viewer `Before / After`; warn when `patch.set` omits existing keyed item IDs.
3. **Self-ignoring `.specplane/.gitignore` (`*`):** Lazily write `.specplane/.gitignore` containing `*` the first time any runtime file is written into a repo-local `.specplane/` directory so existing repos upgrading without re-running `init` stay safe from `git add -A`.
4. **Scoped `--focus` default depth, decoupled local provenance, help text & CI:** Default `--export --focus` to depth `1` (`--focus-depth all` for unbounded blast), decouple `SPECPLANE_PROVENANCE` from `SPECPLANE_TELEMETRY=0` (`usage disable`), add `pr-summary` to `--help`, and run all 4 previously skipped suites (`test_telemetry`, `test_activity`, `test_receipts`, `test_effective_context`) plus `test_advisor_c_hardening` in CI.
5. **ADR & ephemeral provenance skill guidance (no 10th skill):** Extend `specplane-explain`, `specplane-implement`, and `specplane-review` (kept byte-identical across `.agents/skills` and `.cursor/skills`) to use `timeline --decisions-only` / linked `decision.*` ADRs and treat `.specplane/events.jsonl` strictly as ephemeral local diagnostic evidence.
