---
name: specplane-implement
description: Run the SpecPlane change ritual when the user describes a product change, bug, experiment, feature, install/docs that state a promise, or asks to implement. Orient first with context/retrieve on bugs, regressions, and open-change follow-ups before broad repo search. PRE: retrieve when a promise might move (if unsure, retrieve). On a miss, wait on interpretations before YAML, then on reuse before code. POST: check_sync --change, then run --change. Typos/renames skip retrieve. Do not use for bootstrap or YAML-only authoring.
---

# SpecPlane Implement

The user talks about the product. You run SpecPlane. They should not type `retrieve` or `blast`. Intended chat shape: [`docs/golden-journey.md`](../../../docs/golden-journey.md).

Do not slurp `specs/`. Call the kernel CLI. No SpecPlane API key. Do not add git hooks or CI. Do not slurp the tree. Do not parse source in the kernel.

## Orientation first (bug triage, regressions, and open-change follow-ups)

Decouple **orientation** (fast, zero ceremony) from **change ceremony** (`specs/changes/<slug>/`).

- On any bug report, regression, UI review follow-up, or wiring question — even when you suspect no spec promise moves — check `git diff` on recent commits / working tree and run `SPECPLANE_CALLER=agent_skill specplane context <path-or-id> --spec-root specs` (adding `--change <slug>` when an open change folder exists) **first** as your codebase map before grepping across the repo.
- Read declared `realization.paths` first; expand outside declared paths only if the cause is not there, and stop investigating once you can explain the observed state.
- When an open `specs/changes/<slug>/` already covers the work under review, stay anchored to that folder (`context <target> --change <slug>`). If the follow-up adjusts UX, flow, or contract behavior, update that open change's `delta.yaml` / `success.yaml` rather than skipping SpecPlane or opening a second folder; if it is purely a wiring regression against the already-declared spec, fix the code and re-run `check_sync --change <slug>` and `run --change <slug>`.

## Hard gates (not optional)

Developers paste a prompt and expect codegen. You still run SpecPlane **when a product promise might move**. Do not skip because it looks like docs, packaging, README, “just implement,” or “no new capabilities.”

**PRE — if the request could reasonably move a promise** (behavior, contracts, events, security, rollout, how the product is obtained: init/install/README CLI claims):

1. Guess the capability (or component) id. Call `retrieve`. If none exists, say so. Classify **only after** that retrieve.

**Hit** — a live id matches (fix or evolve of that promise). One wait at most. A known-id fix does not get a second gate. A typo is not a wait.

- Open `specs/changes/<id>/` and `blast`. Draft the **delta on the existing promise** unless the human said this is new value.
- Do not recommend a parallel capability or component for the same job. Prefer reuse, extend, or compose of the ids `blast` named. Build last, and only when nothing already owns the job.
- Ask at most one unresolved consequential question. **Wait**, then implement.

**Miss** — no live capability matches. Do not open a change yet.

- **Intent gate — before any YAML.** Offer two or three interpretations and the likely flows. **Wait.** A narrower reading (“I only meant a PDF”) may mean no new capability. Do not author a new capability file until this gate has an answer, unless the human pasted a decided spec.
- Open the change folder. Draft Phase 1 / `delta.yaml` **from the chosen interpretation**, linking existing `implements` / `realized_by` / `uses` where the graph already has them. Use declared `realization.paths` already in hand. Do not invent a stack. Do not mint a component from a class name.
- `blast` and `impact`.
- **Realization gate — before code.** Classify reuse, extend, compose, or build (build last). Even **build** (a new component) lists connections, constraints, what blast named, and what not to duplicate. **Wait.** Then implement spec and code.

**PRE — skip retrieve** only when it cannot reasonably move a promise: typo, 4px, rename helper, same-behavior refactor. Say “no spec impact.” If unsure, retrieve — do not guess trivial.

Guide the spec so the reply can name, in substance:

- **Reuse** — mechanisms the graph already has.
- **Extend** — a flow or responsibility on an existing capability.
- **Compose** — existing ids joined, with no second stack.
- **Build** — only the piece nothing owns. Still list connections, constraints, and avoid.

A new noun can still be a hit. “Add team invitations” is extend/compose when retrieve already has membership, auth, or notifications — not a parallel capability plus a new mailer. “Users should be able to share a journey” is a miss until the human picks a reading (read-only link, grant a registered user, or collaboration). Infer stays the brownfield walk. If this is a product change, do not switch to authoring a new capability until the intent gate has an answer.

**POST — after a non-trivial implement, before claiming done:**

1. `validate`.
2. `check_sync --change <slug> --changed-ids` with every id you retrieved, blasted, or whose realization files you edited. `<slug>` is this request’s `specs/changes/<slug>/` folder. The default changed-set is spec YAML in git, plus component ids whose declared `implementation.realization.paths` match a changed file. `--changed-ids` is an explicit override. An empty default is not a pass if you touched app code or `tools/specplane/`. If a map exists, run `reconcile` or report missing and unmapped paths. Maps are optional: do not require one to implement, and do not copy inferred cites into `realization.paths`. A coverage pass is declared coverage, not behavioral agreement.
3. `run --change <slug>`. This invokes binds already on that change (`run.argv` or `run.unittest` / `test:`). It does not create tests, exec English `must:` lines, or certify that the implementation satisfies the spec. If this change already has a check, bind it (`run.unittest` or `run.argv`). Do not invent a test so SpecPlane has something to run. Do not parse `test_strategy`. Unbound `must:` is `not_run` on `run`, not a pass and not a certificate. Exit 0 when nothing failed or errored.
4. If any criterion has `execution_mode: manual` or `test_type: ux|manual`, run `specplane checklist --change <slug>` and surface the non-technical checklist directly in the chat response for human sign-off (`--sign-off <criterion_id> --reviewer <name>`).
5. Do not silently pick spec vs code. Do not edit live 5C YAML until the user accepts (promote).

The kernel does not watch the chat. If you do not call retrieve/check_sync, SpecPlane is silent. Clarifying questions are the coding agent following this skill, not a SpecPlane daemon.

If neither `specplane` (on PATH) nor `tools/specplane/cli.py` is available, say so and stop implementing product behavior.

## Load

Read `specplane/core_prompt/applicable/README.md`. Nouns, verbs, and the loop: [`specplane/dialect.md`](../../../specplane/dialect.md). When writing code, load `06-system-container-component.md` for contracts. Load `08-validation-rules.md` only if live links/versions will change **at promote**.

Do not load the full master prompt.

## Kernel

Prefer `specplane` on PATH; fall back to `python3 tools/specplane/cli.py <cmd> ...` only if `specplane` is not on PATH.

```bash
specplane context <id-or-path> --spec-root specs
specplane retrieve <id> --spec-root specs
specplane blast <id> --spec-root specs
specplane impact <id> --spec-root specs
specplane validate --spec-root specs
specplane check_sync --spec-root specs --change <slug> --changed-ids id1,id2
specplane reconcile --spec-root specs
specplane run --spec-root specs --change <slug>
specplane criteria --spec-root specs --change <slug> --json
specplane checklist --spec-root specs --change <slug>
specplane checklist --spec-root specs --change <slug> --sign-off <criterion_id> --reviewer <name>
specplane history --spec-root specs --timeline --format md
specplane timeline --spec-root specs --format md
specplane promote --dry-run <slug> --spec-root specs
specplane promote <slug> --spec-root specs [--pr #<num>]
```

When you run the CLI, set `SPECPLANE_CALLER=agent_skill`. That is the only signal that a skill invoked it. A local event is recorded unless the human has run `usage disable`. Nothing is uploaded. Do not put a path, a spec id, or a secret in `SPECPLANE_CALLER`, `SPECPLANE_RUN_ID`, or `SPECPLANE_SESSION_ID`.

If a command prints a line that starts with `SpecPlane ·`, quote that line in the reply the user sees, unchanged. If it does not, do not invent a SpecPlane receipt. Do not say SpecPlane caught a bug or revised the code unless that printed line says so.

During an open change, the implementation context is that change. Live text and the change stay labeled. Canonical synchronization stays pending until the user accepts. For the file you are editing, run `context <path>` (pass `--history all` if you need full archived history beyond the recent top-3 digest). If it says the file is unmapped, leave it unmapped. Do not invent a component.

Do not invent a graph by reading the whole tree. You may open files the CLI already named.

## Procedure

1. **PRE.** If this could move a promise, guess the capability id and `retrieve` it (or say none exists). Paraphrase as a short human projection. Do not slurp the tree. Do not parse source in the kernel. If it cannot (typo / 4px / rename / same-behavior refactor), say “no spec impact” and do it — no retrieve. If unsure, retrieve.

2. **Propose a class** (do not quiz the user on taxonomy):
   - **trivial** — cannot reasonably move a promise (typo, 4px, rename helper, behavior-free refactor). Just do it. State “no spec impact.” Stop here.
   - **fix** — live spec already promises this; it is broken or incomplete.
   - **evolve** — the promise itself changes (including how the product is obtained: install, init, “what the README says the CLI does”).
   - **learn** — experiment; may not become live law.

   Ceremony follows **semantic consequence**, not diff size. One-line `danger` token change can be evolve. A large internal refactor can be trivial.

   If the class is obvious, state it and continue. Ask “proceed?” only when it could reasonably be another class. **Wait** for that answer before writing code.

3. **Intent gate when retrieve missed.** If no live capability matches, do not open a change yet. Offer two or three interpretations and the likely flows. **Wait.** A narrower reading may mean no new capability.

4. **Open a change** unless trivial, and unless that intent gate is still open. Create `specs/changes/<slug>/`:
   - `proposal.yaml` — `kind`, `opened` (`YYYY-MM-DD`), `promise_ids`, `why`
   - `delta.yaml` — ADDED / MODIFIED / REMOVED (when populating structured live fields like `meta.status`, `system_context.external_systems`, `implementation.realization.paths`, or `entities`, declare an optional `patch:` block `{set_status, set, append}` on the `MODIFIED` entry so `promote` applies it atomically instead of leaving live arrays empty)
   - `success.yaml` — named sensors (`must:` lines are enough; or `must_not:` for negative invariants), plus acceptance `criteria` for behavior-changing work. Link criteria to checks (`checks:` and/or sensor `criteria:`). Whenever a change touches **billing, tenancy/auth, deletion, or webhooks/async workers**, include 1–2 negative invariants (`must_not:`) in `success.yaml` (e.g., an older subscription cancellation MUST NOT overwrite a newer plan; a business-rule 403 MUST NOT wipe local auth/workspace state). If this change already has a check, bind it (`run.unittest` or `run.argv`). Do not invent a test so SpecPlane has something to run. Do not parse `test_strategy`. Unbound `must:` / `must_not:` is `not_run` on `run`, not a pass and not a certificate.
   - `proposal.yaml` may set `evidence_contract: exempt` with a reason for typo/cosmetic/no-behavior edits. Otherwise set `evidence_contract: required` for behavior-changing work.
   - `decision.md` — only if a human must choose (include YAML front matter with `status`, `summary`, `decision_ids`, `affected_spec_ids`, and `supersedes` when replacing an earlier decision; promote durable cross-cutting decisions into `specs/decisions/decision.<id>.md`)

   On a miss, draft from the chosen interpretation and from ids the graph already has (`implements` / `realized_by` / `uses`, declared `realization.paths`). Do not invent a stack. On a hit, draft the delta on the existing promise. Do not add a parallel capability or component for the same job. Do **not** edit live `capability.*.yaml` / `foundation.*.yaml` until promote. New capabilities with no live id: Phase 1 live file **or** ADDED in this folder; prefer a change folder if this request is an evolve of something that exists. Do not mint a component from a class name.

5. **Blast** the promise id and components you will touch. On a miss, also run `impact`. Tell the user “likely affected,” not hop-rule homework. Foundations are terminal — inspect any advisory `foundation_invariants`, `entity_seams`, and `runtime_assumptions` printed by `blast` before deciding. When `blast` lists linked `decisions:` (`decision.*` ADRs), read those named `specs/decisions/decision.<id>.md` files before proposing architecture options so already-rejected alternatives are not re-proposed (and declare `supersedes:` if intentionally revisiting one). If `blast` prints a `blast_overlaps:` section (direct or indirect non-foundation overlap with another open change or sibling git worktree), surface the overlapping change/worktree and shared IDs to the user before coding. If `blast` or `context --change <slug>` prints a `visual_review:` block (a Moment #1 invitation or `⚠ Visual review recommended` warning with a live localhost deep link or `specplane view --open --change <slug>`), quote that line verbatim in your pre-code reply before waiting for approval.

6. **Realization, Risk Tier, and Architecture Checkpoint, then wait.**
   - **Risk-tiered operating modes (`observe` / `review` / `governed`):**
     - `observe` (`evidence_contract: exempt` or trivial no-behavior edits only) — no pre-code pause; silent Moment #1; quiet repo-local provenance in `.specplane/events.jsonl`.
     - `review` (standard behavioral `fix`/`evolve` with no elevated direct-touch triggers; indirect overlaps and settled decisions remain visible context notes) — quote the 1-line Moment #1 invite and pause briefly for pre-code confirmation.
     - `governed` (directly touches `new_capability`, `foundation_invariants`, entity field patches or owned `entity_seams`, direct `runtime_assumptions`, `open`/`proposed` `decision.md`, `retired_spec`, or `direct` `blast_overlap`) — quote the escalated `⚠ Visual review recommended` warning, run the Architecture/Seam checkpoint below, and wait for explicit human approval before writing code.
   - Miss: classify reuse, extend, compose, or build (build last). Even a new component lists connections, constraints, what blast named, and what not to duplicate.
   - Hit: prefer reuse, extend, or compose of the ids blast named. Ask only one unresolved consequential question. A known-id fix does not get a second gate.
   - **Agent-Proposed Architecture Checkpoint (architectural consequence only):**
     - Trigger **ONLY on architectural consequence**: `build` (new component), new container or data store, new third-party system boundary (`system_context.external_systems`), or major `extend`/`compose` across containers/domains.
     - **Skip** on minor bugfixes, small `reuse`, cosmetic updates, or typos.
     - Propose **2–3 concrete architecture options** with runtime, resource, and failure-mode tradeoffs and a clear recommendation.
     - **Wait for the human to choose** before writing code.
     - Record the chosen option **and** rejected options (with rationale) in `specs/changes/<slug>/decision.md`.
     - Propagate winning constraints, 3P boundary contracts (e.g., auth, rate limits, timeouts, retry, failure mode, webhook verification, idempotency, PII egress), and `implementation.resources` into the YAML delta.
   - **Lifecycle Seam Trigger (stateful / shared-contract changes only):**
     - Trigger **only** when an `evolve` or `fix` adds or alters a state transition, external webhook or async worker/job, DB delete/cascade, or shared HTTP/error/auth code. Skip on stateless, copy, or isolated UI edits.
     - Check three questions before coding:
       1. *Follow-up events:* What async event, webhook, retry, or out-of-order delivery fires *after* this step — and what happens if it arrives late, twice, or out of order?
       2. *Cleanup (`free`):* Does this create a row, FK/CHECK constraint, queued job, or client state that an existing `delete` / `leave` / `cancel` flow must handle?
       3. *Shared semantics:* Does this reuse an HTTP status, error code, or global hook given special meaning by a foundation or sibling capability?
     - If any question reveals an unmodeled seam, bridge to `specplane-flows` for just that flow/entity (or record an `open_questions` item and add a `must_not:` sensor in `success.yaml`) before writing code.
   - Isolated UI nits are not interruptions; a global foundation/token used by many ids is. If no architecture checkpoint was triggered, record any consequential answer in `decision.md`. **Wait** before code.

7. **Implement** from the projection: live promise + delta + blast + decisions. Match capabilities, errors, events, and `success.yaml`. If the work needs a check, add **the product’s** check and bind it (`run.unittest` or `run.argv`). If this change already has a check, bind it (`run.unittest` or `run.argv`). English `must:` is enough when there is no check yet. Do not invent a test so SpecPlane has something to run. Do not parse `test_strategy`. Keep bidirectional links if you touch `implements` / `uses` (on files in the change, or at promote).
   - **Sink-Agnostic Analytics & Observability:** When a capability or component declares `analytics_events` / `planning.analytics.events` or `implementation.observability`, implement a **sink-agnostic typed internal event registry / emitter** with a local/no-op/test-capture default adapter. Events must be produced and unit-testable regardless of downstream destination sink (GA4, Firebase, PostHog, Mixpanel, OTel, etc.) and must strictly respect `foundation.privacy_consent` PII/PHI invariants (never emit unhashed or unconsented personal identifiers).
   - **AI-Native Evaluators & Dataset Seeding:** When implementing an `evaluator` component, seed initial offline datasets (stored externally via `dataset_ref`, never inline YAML) from capability flows/edge cases (`capability_flows`) and golden human examples (`golden_human`), and route PII-scrubbed production failures back into offline regression suites via `loop.feedback_flywheel` (`pii_scrubbed: true`).

8. **POST reconcile.** Run `validate`, `check_sync --change <slug> --changed-ids` for ids you touched (including realization files), then `run --change <slug>`. If this change already has a check, bind it (`run.unittest` or `run.argv`). Do not invent a test so SpecPlane has something to run. Do not parse `test_strategy`. Unbound `must:` is `not_run` on `run`, not a pass and not a certificate. When `evidence_contract: required`, scoped `check_sync` must pass criteria linkage and evidence-contract checks (or fail visibly). Right after `run --change <slug>`, if any criterion has `execution_mode: manual` or `test_type: ux|manual`, run `specplane checklist --change <slug>` and surface the non-technical checklist directly in the chat response for human sign-off (`--sign-off <criterion_id> --reviewer <name>`). When a component already declares `realization.paths`, also run `reconcile` or report missing / unmapped_changed. Maps are optional. Do not invent one by copying inferred cites. Coverage pass is declared coverage, not behavioral agreement. A `run` pass means bound checks exited 0, not that the implementation satisfies the spec. Optionally `python3 tools/specplane/drift.py --scope changed` as a coarse reminder; `reconcile` is the declared-path check. Do not pick spec vs code when they disagree — report it.

9. **Promote-before-merge only after human approval.** During PR prep on the PR branch, run `specplane promote --dry-run <slug>` to preview exact live-YAML diffs without writing files (including any `MODIFIED[].patch:` field updates) and to detect semantic overlap with other open changes, stale `evidence.json`, or structural-drift warnings. Right before merge, after the human approves, run `specplane promote <slug>`: apply the delta to live YAML, bump `meta.version` + changelog on those live files, and move the folder to `specs/changes/_archive/<slug>/`. Retrieve should then show one live graph. Do not `git mv` by hand unless the command is missing. After baseline sprints or multi-slice milestones, run `specplane list_gaps` to check for capabilities still marked `planned` with unmapped `realization.paths` or overgrown hotspots (>30 changelog rows or >8 components).

If this repo has no `specs/`, say so and point at bootstrap. Do not copy SpecPlane’s own `specs/` into another app.

## Impact perspectives

`impact <id>` is one affected subgraph plus projections (system, product, quality, governance, ownership). `blast` stays the bucket tree that `check_sync` uses. Do not invent stakeholder views (`qa_view`, `security_view`, and the like) or ask a model to re-decide blast. Agents may propose missing spec relationships as inferred; they are not the impact engine. Absence of a governed concern or owner is "not represented", never "no security impact" or "no QA required". See [`docs/impact-perspectives.md`](../../../docs/impact-perspectives.md).
