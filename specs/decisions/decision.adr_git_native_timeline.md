---
id: decision.adr_git_native_timeline
date: "2026-12-16"
status: decided
domain: architecture
summary: "Resolve change timeline provenance at read time from git history and changelogs with shallow-clone guard"
affected_spec_ids:
  - capability.specplane_change_ledger
  - component.cli_promote
  - component.cli_list_gaps
change_id: v922_hardening_and_mcp
---

## Context

Stamping `promoted_commit` inside `promote` captured pre-merge feature-branch HEAD SHAs that vanish after squash/rebase merges, and falling back to filesystem `mtime` on undated legacy packets collapsed dates on fresh clones.

## Decision

Resolve `promoted_commit` at read time from archived `proposal.yaml` creation commits in git (`git log --diff-filter=A` verified with ancestor checks), resolve undated `opened:` dates from changelogs or git history, and suppress fabricated git provenance on shallow clones while flagging `shallow_clone_warning` (`fetch-depth: 0` guidance).
