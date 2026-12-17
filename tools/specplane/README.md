# SpecPlane toolkit

Optional local commands for v9.2.2 (and backward-compatible v9.2.1 / v9.2.0 / v9.1.0) specs. Copy `tools/specplane/` into a product repo alongside `specplane/` and `specs/` if you want the agent (or you) to run checks in a session.

Requires Python 3.10+ and PyYAML. Editable and wheel metadata tests need the dev extra (`setuptools`).

```bash
uvx --from git+https://github.com/gauravbaruah/SpecPlane.git@main specplane init --dest /path/to/product
# or from a checkout: pip install -e .   then specplane …
# or: python3 tools/specplane/cli.py …
```

Five-minute try: [`docs/try.md`](../../docs/try.md) (`examples/tiny-saas`). Intended loop: [`docs/golden-journey.md`](../../docs/golden-journey.md).

**Works with your coding agent.** Skills call this kernel today. Local MCP exposes 12 tools (`retrieve`, `context`, `blast`, `impact`, `check_sync`, `validate`, `list_gaps`, `history`, `timeline`, `run`, `get_acceptance_criteria`, `record_evidence`). Humans should not have to type those commands.

## Kernel CLI

Simple commands. Agents call them. No model in the loop.

```bash
specplane init --dest /path/to/product
specplane validate --spec-root specs
specplane context <path-or-id> --spec-root specs
specplane retrieve <id> --spec-root specs
specplane blast <id> --spec-root specs
specplane impact <id> --spec-root specs
specplane check_sync --spec-root specs --changed-ids component.foo
specplane check_sync --spec-root specs --change <slug> --changed-ids component.foo
specplane reconcile --spec-root specs
specplane list_gaps --spec-root specs
specplane history --spec-root specs
specplane timeline --spec-root specs
specplane run --spec-root specs --change <slug>
specplane checklist --change <slug> --spec-root specs
specplane promote <slug> --spec-root specs
specplane accept --ids capability.a,capability.b --spec-root specs
specplane view --spec-root specs
specplane view --export /path/to/bundle --spec-root specs
specplane uninstall --dest /path/to/product
specplane mcp
python3 tools/specplane/mcp_stdio.py
```

Optional editor wiring (Cursor `~/.cursor/mcp.json` or Claude Desktop `claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "specplane": {
      "command": "specplane",
      "args": ["mcp"]
    }
  }
}
```

`specplane mcp` starts that server. Optional `--spec-root` is the default when a tool call omits `spec_root`. `python3 tools/specplane/mcp_stdio.py` is the same server when the console script is not on PATH. `python3` must be able to import PyYAML.

`python3 tools/specplane/cli.py …` is the same CLI if you did not `pip install -e .`.

| Command | Job | Exit 1 when |
|---|---|---|
| `init` | Copy slim kit + skills + rules (`--example tiny-saas` seeds the demo, `--vendor-cli` copies `tools/specplane/`); empty `specs/` folders; append `AGENTS.md`/`CLAUDE.md`. Never copies kernel `specs/`. | Dest is kit root, or `specplane/` exists without `--force` |
| `uninstall` | Remove SpecPlane kit, skills, rules, `.specplane/`, and appended `AGENTS.md`/`CLAUDE.md` sections cleanly while keeping `specs/`. | Target directory invalid |
| `validate` | Structural YAML, names, bidirectional links, ADRs, and changelog. Skips `specs/changes/`. | Errors |
| `context <path-or-id>` | Orient on one spec id or file path: mapped components, active change, declared paths, evidence, and recent history. | Unknown id |
| `retrieve <id>` | One live slice, `replaced` leftovers, open change folders | Unknown id |
| `blast <id>` | Affects tree. Component deps recurse. **Foundations are terminal** (listed with one-line invariant advisories, not exploded via `used_by`). | Unknown id |
| `impact <id>` | One affected subgraph for a spec id or an open change folder, plus system, product, quality, governance, and ownership projections. Same join-key membership as `blast` for a spec id. Does not read a git diff. Absence of a field stays "not represented". | Unknown id |
| `check_sync` | Declared coverage vs open change `promise_ids` (pass `--change` after implement). Linked empty blast fails. Phase 1 (no join edges) is advisory. Does **not** parse app source or verify behavior. Default changed-set also includes a component id when a changed file matches `implementation.realization.paths` or `shared_paths`. | Uncovered linked id, empty blast on a linked id, unknown id, or unknown `--change`. A missing path or an unmapped app file does not fail coverage. |
| `reconcile` | Declared `implementation.realization.paths` / `shared_paths` vs the tree and git-changed files. Reports missing, unmapped_changed, mapped_changed. Optional maps. Greenfield can declare them without infer. Does **not** parse source, write paths, or pick spec vs code. | Spec root missing. Missing paths and unmapped app files stay advisory (exit 0). |
| `list_gaps` | Kernel-generic queue: Phase 1 thin, open changes, replaced leftovers, missing sensors, unpromoted inferred ids, graduation advisories, stale evidence. Advisory. | Spec root missing |
| `history [--spec-id <id>]` | Generated change ledger from open + archived packets, including touched ids, lifecycle state, and refs to proposal/delta/decision/evidence (`--timeline` gives chronological view). | Spec root missing |
| `timeline` | Read-time chronological timeline joining changes, git provenance, direct changelogs, and `specs/decisions/` ADRs. | Spec root missing |
| `run --change <slug>` | Join + invoke of a check already bound on that change (`run.argv` as a list, no shell, and/or `run.unittest` / `test:`). English `must:` / `must_not:` is not a command (`not_run`). `evaluator:` with no bind is `not_run`. | Unknown or MIXED change, any sensor `fail`, or any sensor `error`. Exit 0 when every runnable bind passed, including when every row is `not_run`. OPEN and PROMOTED both run. |
| `checklist --change <slug>` | Render plain-language QA checklist for an open/promoted change and record human sign-offs (`--sign-off <criterion_id> --reviewer <name>`). | Unknown change or invalid sign-off |
| `promote <slug>` | Apply an OPEN change (including `delta.yaml` `patch:` ops) into live YAML and archive it atomically with rollback on failure, then validate. Idempotent if already PROMOTED and the live specs match that packet. CLI only. | MIXED, PARTIAL, MISSING, patch conflict, or a delta the live graph does not yet match. `promote --ids` is an error; use `accept --ids`. |
| `accept --ids a,b` | Drop `inferred` on those ids and append a changelog row. The coding agent writes the inferred YAML via the `specplane-infer` skill. This command does not read application source. | No ids, unknown id, or an id that is not inferred. Writes nothing in those cases. |
| `view` | Interactive local viewer (`retrieve`, `impact`, `timeline`, ADRs, ER/lifecycle projections, `list_gaps`, `check_sync`) served on `127.0.0.1` (`--open`, `--out`), or self-contained static bundle via `--export <dir>` (with optional `--focus <id>`, `--focus-depth <n>`, `--exclude-adr-bodies`). Read-only. No API key. | Spec root missing |
| `mcp` | Start the stdio server. Same 12 tools as `mcp_stdio.py`. Optional `--spec-root` is the default when a tool call omits `spec_root`. | Spec root passed and missing |

`check_sync --changed-ids` is explicit. If omitted, spec YAML in git diff **plus untracked** `specs/**/*.yaml` (not `specs/changes/`) are mapped to ids, and a changed file that matches a declared `implementation.realization.paths` entry adds that component id. Unmapped changed app files print as advisory and do not fail coverage. After implement, pass `--change <slug>` so a broad open change cannot satisfy coverage. A promoted packet whose archive path is in this diff also covers. A coverage pass is declared coverage, not behavioral agreement.

`reconcile` is the named file-to-promise check. Maps are optional declared joins. SpecPlane does not write your code. A directory prefix ends with `/`; any other path is an exact file. This works for greenfield with no infer step. Infer cites are not maps.

MCP stdio (`mcp_stdio.py`) exposes **12 tools** — `retrieve`, `context`, `blast`, `impact`, `check_sync`, `validate`, `list_gaps`, `history`, `timeline`, `run`, `get_acceptance_criteria`, `record_evidence` — using the same kernel functions. `impact` takes an id or open change folder and does not require a git diff. `check_sync` accepts `change` and `changed_ids` like the CLI. `history` accepts an optional `spec_id`. `run` requires `change`. `reconcile`, `promote`, `accept`, `checklist`, `init`, and `view` stay CLI-only. There is no infer, specify, or implement tool. `run` does not replace pytest, Playwright, an eval harness, or CI. Brownfield mapping is the `specplane-infer` skill, not a kernel scan.

`python3 tools/specplane/validate.py` still works as the validate-only entry point.

## Drift

Looks at git path names in the current change set. If `specs/` exists and app code changed with no spec YAML in that set, it prints a blocker. If only specs changed, it prints a warning. It does not compare contracts to source. `reconcile` is the declared path check; this script does not replace it and does not grep file bodies.

```bash
python3 tools/specplane/drift.py --scope changed
```

Use this in an agent or local terminal as a reminder. Do not treat this as a required pre-commit hook.

## Tests (this SpecPlane repository only)

The GitHub Action in this repo runs these commands against fixture trees. That workflow is for maintaining the toolkit, not a template to copy into a product.

```bash
python3 tools/specplane/test_validate.py
python3 tools/specplane/test_kernel.py
python3 tools/specplane/test_init.py
python3 tools/specplane/test_mcp.py
python3 tools/specplane/test_view.py
python3 tools/specplane/validate.py --spec-root tools/specplane/testdata/valid/specs
python3 tools/specplane/cli.py validate --spec-root tools/specplane/testdata/golden/messy_auth/specs
```
