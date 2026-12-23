# Use SpecPlane in your project

If you have not tried the kernel yet, start with [`try.md`](./try.md) (`examples/tiny-saas`, reset links 60 → 15).

This page puts the **kit** into *your* product repo. Your `specs/` is your overlay. Do **not** copy SpecPlane’s `specs/` into your app — that tree is SpecPlane specifying its CLI, not a template product.

## Setup (once)

The consumer obtain path is an isolated install (`uv tool install specplane==0.1.0a12`, `uvx specplane==0.1.0a12`, or `pip install "specplane==0.1.0a12"`).

In the **product** repo (must not be the SpecPlane kit root):

```bash
uv tool install specplane==0.1.0a12
# or run without a global install: uvx specplane==0.1.0a12 init
# or: pip install "specplane==0.1.0a12"
specplane init
# optional: --example tiny-saas  seed a runnable tiny-saas graph + src/ (no clone needed)
#           --vendor-cli         also copy tools/specplane CLI + viewer for offline/CI repos
#           --force              replace dest/specplane (keeps specs/)
#           --dest PATH          if you are not already in the product repo
```

The current PyPI release is the pre-release `0.1.0a12` (schema v9.2.2, slim default `init` with `--vendor-cli` & `--example tiny-saas`, quiet first `check_sync`, `--version`, `specplane/` Python package layout, 12-tool stdio MCP server with domain-outcome parity, honest kernel, promote-before-merge, Intent-Diff viewer with Flows & Architecture previews, `pr-summary`, risk tiers `observe`/`review`/`governed`, keyed `patch:` paths with `patch.remove`, historical `promotion_snapshot.json`, `timeline`, sanitized `view --export`, QA handshake, and self-ignored `.specplane/events.jsonl` provenance — `SPECPLANE_PROVENANCE=0` to disable, decoupled from `specplane usage disable`). Python 3.10 or newer. There is no `npx` package. Local usage logging stays on your machine in `~/.specplane/events` with zero upload; run `specplane usage disable` to turn it off. To pin a commit: `uvx --from git+https://github.com/gauravbaruah/SpecPlane.git@main specplane init`. Use `fetch-depth: 0` in CI checkouts when building timelines or exports so git archive provenance stays intact.

Fallback from a checkout (Python 3.10+):

```bash
pip install -e /path/to/SpecPlane
python3 /path/to/SpecPlane/tools/specplane/cli.py init
```

`pip install pyyaml` does not install the `specplane` command. Running `cli.py` directly still needs PyYAML importable by that `python3`.

That copies the slim kit (`specplane/` without `core_prompt/archived/`, skills, and rules); writes or appends `AGENTS.md` and `CLAUDE.md` (`@AGENTS.md`); adds `**/.specplane/{view,evidence,project_id,viewer.json,events.jsonl,events.meta.json}` to `.gitignore` (and lazily writes `.specplane/.gitignore` containing `*` on first runtime write); and creates empty `specs/` folders (`capabilities`, `foundations`, `containers`, `components`, `changes`). It does **not** vendor `tools/specplane/` by default (pass `--vendor-cli` if your CI needs a vendored copy without installing the package), does **not** copy this repo’s kernel `specs/`, does not add an example capability unless you pass `--example tiny-saas`, and does not write GitHub Actions. `specplane uninstall` removes the kit, its `AGENTS.md`/`CLAUDE.md` additions, and `.specplane/` cleanly while leaving `specs/` in place. It does not ask which coding agent you use — skills for Cursor, Claude Code, and Codex are copied together.

## What you are installing

| In this repo | In your project | Why |
|---|---|---|
| `specplane/` | `specplane/` (same path) | Schema reference, applicable sections, foundation boilerplates |
| `AGENTS.md` | `AGENTS.md` (use the consuming template below) | Tells the agent what to load |
| `CLAUDE.md` | `CLAUDE.md` | Claude Code reads this; it should include `AGENTS.md` |
| `.agents/skills/specplane-*` | `.agents/skills/specplane-*` | Portable skills (Cursor, Claude, Codex) |
| `.cursor/skills/specplane-*` | `.cursor/skills/specplane-*` | Cursor discovery |
| `tools/specplane/` | `tools/specplane/` | Optional: kernel CLI (`cli.py`, `kernel.py`, `validate.py`, `drift.py`) for the agent to run locally |
| `tools/specplane/specplane.config.json.example` | `specplane.config.json` | Spec root and schema version |

Copy the `specplane/` directory, skills, and rules — **not** the whole SpecPlane git repo, and **not** this repo’s `specs/` folder. Pin the SpecPlane commit you copied from (schema **v9.2.2**, backward-compatible with v9.2.1, v9.2.0, and v9.1.0; default branch `main`).

Prefer `specplane init`. Manual rsync is the fallback:

```bash
# Schema + foundations (required path: specplane/)
rsync -a --delete /path/to/SpecPlane/specplane/ ./specplane/

# Skills
mkdir -p .agents/skills .cursor/skills .cursor/rules
rsync -a /path/to/SpecPlane/.agents/skills/specplane-* .agents/skills/
rsync -a /path/to/SpecPlane/.cursor/skills/specplane-* .cursor/skills/
rsync -a /path/to/SpecPlane/.cursor/rules/specplane-*.mdc .cursor/rules/

# Toolkit (optional). Needed for retrieve/blast/check_sync. Init does not copy a workflow.
mkdir -p tools/specplane
rsync -a /path/to/SpecPlane/tools/specplane/cli.py \
          /path/to/SpecPlane/tools/specplane/kernel.py \
          /path/to/SpecPlane/tools/specplane/impact.py \
          /path/to/SpecPlane/tools/specplane/validate.py \
          /path/to/SpecPlane/tools/specplane/drift.py \
          /path/to/SpecPlane/tools/specplane/initkit.py \
          /path/to/SpecPlane/tools/specplane/mcp_stdio.py \
          /path/to/SpecPlane/tools/specplane/ci_gate.py \
          /path/to/SpecPlane/tools/specplane/view.py \
          /path/to/SpecPlane/tools/specplane/README.md \
          /path/to/SpecPlane/tools/specplane/requirements.txt \
          tools/specplane/
rsync -a /path/to/SpecPlane/tools/specplane/viewer/ tools/specplane/viewer/
cp /path/to/SpecPlane/tools/specplane/specplane.config.json.example specplane.config.json
# then, if you want the agent to run checks: pip install -r tools/specplane/requirements.txt

```

Add a consuming `AGENTS.md` (below) and:

```md
# CLAUDE.md
@AGENTS.md
```

Commit those files. Open the **product** repo in Cursor or Claude Code (not only the SpecPlane clone).

If you already have an `AGENTS.md`, keep your project rules and append the SpecPlane loading contract rather than replacing the file.

### Optional local MCP

Skills already call the kernel. To expose all 12 MCP tools (`retrieve`, `context`, `blast`, `impact`, `check_sync`, `validate`, `list_gaps`, `history`, `timeline`, `run`, `get_acceptance_criteria`, `record_evidence`), start the stdio server with `specplane mcp`. `reconcile`, `promote`, `accept`, `checklist`, `init`, and `view` stay CLI-only.

Configure MCP **per-project** with an explicit `--spec-root` pointing to your project’s `specs/` directory so clients do not depend on an ambiguous working directory.

**Cursor** (per-project `.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "specplane": {
      "command": "specplane",
      "args": ["mcp", "--spec-root", "/abs/path/to/your-project/specs"]
    }
  }
}
```

**Claude Code** — same JSON in the project `.mcp.json`, or:

```bash
claude mcp add specplane -- specplane mcp --spec-root /abs/path/to/your-project/specs
```

**Claude Desktop** (`claude_desktop_config.json`) — use the same `mcpServers.specplane` entry above with an explicit `--spec-root /abs/path/to/your-project/specs` for the active project.

If `specplane` is not on PATH (or if you vendored with `specplane init --vendor-cli`), point `command` at `python3` and `args` at `["/abs/path/to/your-project/tools/specplane/cli.py", "mcp", "--spec-root", "/abs/path/to/your-project/specs"]`. That `python3` must be able to import PyYAML (`pip install pyyaml` or `pip install -e /path/to/SpecPlane`).

### Optional CI

Paste [`docs/ci.md`](./ci.md) if a pull request should ask whether a change is accounted for by declared intent and bound evidence (and optionally post a sticky `pr-summary` PR comment). `specplane init --vendor-cli` copies `ci_gate.py`. Init does not write that workflow. It is not a required GitHub check unless you turn branch protection on yourself. `check_sync` still does not execute sensors. A coverage pass is declared coverage, not behavioral agreement.

### Consuming `AGENTS.md`

```markdown
# SpecPlane (this product)

This project uses SpecPlane v9.2.2. Specs live in `specs/`. Schema files live in `specplane/`.

Do not ingest `specplane/core_prompt/specplane_schema_prompt_v9.2.2.md` into a coding session.

Nouns, verbs, and the loop are in `specplane/dialect.md`.

1. For spec work, open `specplane/core_prompt/applicable/README.md` and load only the section for the task.
2. Skills: specplane-bootstrap, specplane-author, specplane-flows, specplane-implement, specplane-validate, specplane-review, specplane-infer, specplane-explain, specplane-qa.
3. Product requests in natural language use **specplane-implement**. PRE: retrieve when a promise might move (if unsure, retrieve). A new capability waits on meaning, then on reuse, before YAML or code. POST: check_sync --change <slug> --changed-ids, then run --change <slug>. If this change already has a check, bind it (`run.unittest` or `run.argv`). Do not invent a test so SpecPlane has something to run. Do not parse `test_strategy`. Unbound `must:` is `not_run` on `run`, not a pass and not a certificate. `run` invokes bound checks only; it does not create tests or certify behavior. Typos skip retrieve. Do not slurp `specs/`.
4. Orientation before search: on bug reports, regressions, UI wiring questions, or follow-ups to an open change — even when no promise moves — check recent `git diff` and run `specplane context <path-or-id> --spec-root specs` (or `retrieve` / `blast`; fall back to `python3 tools/specplane/cli.py` if `specplane` is not on PATH) first to locate mapped components and declared `realization.paths` before grepping across the repo. Do not add git hooks or CI jobs unless you choose to.
5. QA handshake: external or browser QA agents follow `specplane-qa` — read criteria via `get_acceptance_criteria`, verify against the running product, and write structured results back via `record_evidence` (never editing specs directly).

Rules:
- Filename without extension equals `meta.id`.
- Capability Phase 1 is valid without architecture.
- Bidirectional links in the same change (`implements` ↔ `realized_by`, `uses` ↔ `used_by`).
- Changelog on live 5C files when `meta.version` changes. In-flight work lives in `specs/changes/`.
- Brownfield (an existing repo): use specplane-infer. The coding agent walks one named root and writes Phase 1 YAML tagged inferred. Greenfield stays specplane-bootstrap. There is no scan CLI and no infer CLI. `accept --ids` makes named inferred ids live. Greenfield can declare `implementation.realization.paths` without infer. `reconcile` checks that join; it does not write code or parse source. It is CLI-only.
- Specs before code when behavior, contracts, events, rollout, security, or how the product is obtained change. Trivial work (typo/4px/rename): no retrieve. If unsure, retrieve.
```

## First session

After `init`, empty `specs/` folders already exist. Ask the agent:

> Use schema v9.2.2. Add a Phase 1 capability for \<name\> and a system spec.

That should trigger `specplane-bootstrap` / `specplane-author`. You should get:

```
specs/
├── capabilities/capability.<name>.yaml
├── foundations/          # copies from specplane/foundations/ as needed
├── system.<product>.yaml
├── containers/
├── components/
├── decisions/            # durable ADRs (decision.<id>.md)
└── changes/              # empty until a real evolve/fix/learn
```

Daily requests after that are product language, not more scaffolding. See [`golden-journey.md`](./golden-journey.md).

Please leave the full master prompt out of chat.

## Daily use

You speak product language. The agent should run the ritual in [`golden-journey.md`](./golden-journey.md). You should not type `retrieve` or `blast`.

| You say | Agent should |
|---|---|
| “Reminders should trigger from observations” (or any feature/bug/experiment) | PRE retrieve → classify → change folder if not trivial → blast → implement → POST `check_sync --change <slug> --changed-ids`, then `run --change <slug>` |
| Move that button 4px / typo / rename helper | No retrieve. Just do it. “No spec impact.” |
| Add a capability / foundation / component (explicit spec work) | `specplane-author` → applicable sections 03 + 04–07. If the thing already exists and behavior is changing, switch to implement. |
| Review / validate specs | `specplane-validate` → `cli.py validate` / `check_sync`, then sections 08 and 11 |
| Pre-production cross-slice seam review | `specplane-review` → audits live capabilities, containers, and foundations for delete/cascade collisions, async races, tenancy gaps, and `runtime_assumptions` drift |
| Inspect history, PR diff, or share a static view | Run `specplane timeline` (git-aware chronology), `specplane pr-summary <slug>` (risk tier + item-level Intent-Diff), `specplane view --change <slug>`, or `specplane view --export <dir>` (`--focus`, `--focus-depth <n|all>` default `1`, `--exclude-adr-bodies`; strips sibling worktree metadata) |
| Edit one item in a keyed list (`flows`, `entities`) | Use keyed `delta.yaml` patch paths (`flows[renewal_charge].stages`) or explicit `patch.remove` (`allow_drop: true` required if `patch.set` drops existing items) |
| “Ship it” | Run `specplane promote <slug>`: apply the delta into live YAML, capture `promotion_snapshot.json`, and archive the folder |

Authoring order for a **new** tree: **capability Phase 1** → foundations you actually need → system/containers → components with `implements` / `uses`. After that, in-flight work belongs in `specs/changes/`. Index of nouns, verbs, and the loop: [`specplane/dialect.md`](../specplane/dialect.md).

## Updating SpecPlane

Re-copy `specplane/`, skills, and rules from a newer SpecPlane commit. Diff your consuming `AGENTS.md` if the loading contract changed. Please leave `legacy/`, this repo’s `specs/`, and private folders out of that copy. Your project already has its own `specs/`.

## Not included yet

- An `npx` package (`pip install specplane` and `uv tool install specplane` are the obtaining commands)
- An init wizard that picks Cursor vs Claude vs Codex (all three get the same skills)
- Copying this kit into an important product until a real session matches [`golden-journey.md`](./golden-journey.md)
