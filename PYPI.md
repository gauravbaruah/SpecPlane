<!-- mcp-name: dev.specplane/specplane -->

# SpecPlane

SpecPlane keeps a specification of what a system should do, and gives coding agents that specification when they change the code.

This release is the pre-release **0.1.0a11** (schema v9.2.2 with Intent-Diff viewer & conditional Flows & Architecture previews, `pr-summary` & sticky PR comments, risk tiers `observe`/`review`/`governed`, keyed `patch:` paths with `patch.remove` & `promotion_snapshot.json`, repo-local `.specplane/events.jsonl` Quiet Companion & cross-worktree overlaps, and 12-tool stdio MCP server with domain-outcome parity). It needs Python 3.10 or newer.

Isolated install is recommended:

```bash
uv tool install specplane==0.1.0a11
# or run without a global install:
uvx specplane==0.1.0a11 --help
# or with pip:
pip install "specplane==0.1.0a11"
```

Installing does not upload anything. Local usage logging stays on your machine in `~/.specplane/events` with zero upload; run `specplane usage disable` to turn it off.

The story, the interactive demo, and how to put SpecPlane into a product repo live at [specplane.dev](https://specplane.dev) ([demo](https://specplane.dev/demo)) and on GitHub: [github.com/gauravbaruah/SpecPlane](https://github.com/gauravbaruah/SpecPlane).

Apache 2.0.
