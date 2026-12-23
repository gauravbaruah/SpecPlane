# Optional CI

SpecPlane brings declared intent into the CI loop. The check asks whether a change is accounted for by declared intent and bound evidence. A coverage pass is declared coverage, not behavioral agreement.

`specplane init --vendor-cli` copies `ci_gate.py` with the CLI and does not write this file. Paste it into a product repo if a pull request should run the kernel when no agent does. It is available, not automatically installed, and not a required GitHub check.

The job calls the existing commands. It does not add a verb, and it does not turn the check into a required GitHub check. That stays a branch-protection choice.

On each pull request the script:

1. `validate` on `specs/`.
2. `check_sync` with its default changed-set: changed spec YAML, plus a component whose `implementation.realization.paths` or `implementation.realization.shared_paths` match a changed file. It does not parse application source. An unmapped app file stays advisory. No covering open change fails the job. This runs even when the diff has no `specs/changes/<slug>/` folder.
3. When the diff does contain `specs/changes/<slug>/` or `specs/changes/_archive/<slug>/`, also `check_sync --change <slug>` and `run --change <slug>`. OPEN and PROMOTED both run. MIXED (open and archive) fails. PARTIAL (an archive whose live specs do not match that packet) fails. `run` invokes binds on that packet. `check_sync` still does not execute sensors.

`--apply-diff` soft-resets that CI checkout to the merge base so the default changed-set sees the pull-request diff. Do not run it in a checkout you want to keep.

```yaml
name: specplane-gate
on:
  pull_request:
permissions:
  contents: read
jobs:
  gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - run: pip install -r tools/specplane/requirements.txt
      - name: validate, check_sync, run
        run: >-
          python3 tools/specplane/ci_gate.py
          --base "origin/${{ github.base_ref }}"
          --spec-root specs
          --apply-diff
```

`specplane init --vendor-cli` copies `tools/specplane/ci_gate.py`. Init does not write this workflow. Note `fetch-depth: 0` also preserves git archive provenance for `specplane timeline` and `specplane view --export`. This repository’s own workflows install this checkout as a package, because this repository is a Python package. A product repo should not. `pip install pyyaml` is enough when you do not copy `requirements.txt`.

## Sticky `pr-summary` PR comments

`specplane pr-summary <slug>` prints a compact Markdown summary of a change's Intent-Diff, risk tier (`observe`, `review`, or `governed`), affected subgraph, item-level list diffs, and bound sensor outcomes.

In [`.github/workflows/specplane-gate.yml`](../.github/workflows/specplane-gate.yml), a fork-safe step generates `/tmp/specplane-pr-summary.md` before `--apply-diff` runs and updates a single sticky PR comment (marker `<!-- specplane-pr-summary -->`) via `actions/github-script@v7` when `pull-requests: write` is granted.

## Scoped `SpecPlane-No-Spec-Impact` exemptions

For genuinely non-spec edits (docs, comments, formatting), commits can include:

```text
SpecPlane-No-Spec-Impact: <non-empty reason>
```

The gate checks this trailer **per commit**: if a PR is mixed-impact (only some commits carry the trailer), the trailer is ignored and full `validate` + `check_sync` + `run` verification executes. Any exemption accompanying live spec YAML or change-packet edits fails closed.

## Platform note (Windows file locking)

Repo-local provenance logging (`.specplane/events.jsonl` and `.specplane/events.meta.json`) uses `fcntl.flock` on POSIX platforms to serialize concurrent appends and counter updates. On Windows, interprocess locking is best-effort; atomic metadata replacement (`os.replace`) and authoritative count recovery from `.specplane/events.jsonl` still apply.

## Publish static views with GitHub Pages

> **Privacy warning:** On GitHub Free, Pro, and Team plans, a GitHub Pages site built from a **private repository is published publicly to the internet**. Restricting Pages visibility to repository members requires **GitHub Enterprise Cloud**. By default, a full export includes ADR bodies, security invariants, entities, and external systems.

To avoid accidental disclosure:

- `--public` fails closed unless `specplane.config.json` explicitly opts in with `{"export": {"public": true}}`, fails closed on malformed `meta.visibility` or YAML parse errors, and uses **deny-by-default**: **only specs explicitly marked `meta.visibility: public`** are exported under `--public` (unmarked specs are excluded).
- Mark sensitive specs with `meta.visibility: internal` (or `private`) so ordinary local static exports exclude them by default too. (`meta.visibility` is separate from `constraints.data_classification`, which describes the runtime data a capability handles.) Excluded spec IDs, orphan child components, and mixed-visibility changes/ADRs are excluded before projection and never listed in `export_manifest.json` (count only).
- Running `specplane view --export` inside CI (`CI` or `GITHUB_ACTIONS` set) without `--public` emits a warning on `stderr`.
- Combine `--public` with `--exclude-adr-bodies` (and optionally `--focus <id>`, which defaults to depth `1` and rejects excluded IDs) for public portals.
- `--public` cannot be combined with `--include-internal`. Use `--include-internal` only for authorized internal single-file `.html` snapshots.

Only add this workflow for repositories whose exported spec graph is intentionally public (or on GitHub Enterprise Cloud with private Pages enabled):

```yaml
name: specplane-pages
on:
  push:
    branches: [main]
permissions:
  contents: read
  pages: write
  id-token: write
concurrency:
  group: pages
  cancel-in-progress: false
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - run: pip install specplane==0.1.0a12
      - name: Export static viewer
        run: specplane view --spec-root specs --export site --public --exclude-adr-bodies
      - uses: actions/upload-pages-artifact@v3
        with:
          path: site
  deploy:
    environment:
      name: github-pages
      url: ${{ steps.deployment.outputs.page_url }}
    runs-on: ubuntu-latest
    needs: build
    steps:
      - id: deployment
        uses: actions/deploy-pages@v4
```

Static exports automatically omit repo-local provenance events and sibling worktree details, hide the Activity tab, and emit native SVG text labels on SVG downloads for compatibility with design tools. For drag-and-drop offline sharing in Slack, Jira, Linear, or email, pass a `.html` path instead of a directory (for example, `specplane view --spec-root specs --export review.html`).
