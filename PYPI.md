<!-- mcp-name: dev.specplane/specplane -->

# SpecPlane

SpecPlane keeps a specification of what a system should do, and gives coding agents that specification when they change the code.

This release is the pre-release **0.1.0a12** (schema v9.2.2 with Slice 2.5 zero-ops export distribution — single-file offline `.html` exports, native SVG & 2× Retina PNG downloads with default SpecPlane logo footer across Mermaid and Blast/Map/Layers graphs, strict deny-by-default `--public` & `meta.visibility` filtering — plus Intent-Diff viewer & conditional Flows & Architecture previews, `pr-summary`, risk tiers `observe`/`review`/`governed`, keyed `patch:` paths, repo-local `.specplane/events.jsonl` provenance, and 12-tool stdio MCP server). It needs Python 3.10 or newer.

Isolated install is recommended:

```bash
uv tool install specplane==0.1.0a12
# or run without a global install:
uvx specplane==0.1.0a12 --help
# or with pip:
pip install "specplane==0.1.0a12"
```

Installing does not upload anything. Local usage logging stays on your machine in `~/.specplane/events` with zero upload; run `specplane usage disable` to turn it off.

The story, the interactive demo, and how to put SpecPlane into a product repo live at [specplane.dev](https://specplane.dev) ([demo](https://specplane.dev/demo)) and on GitHub: [github.com/gauravbaruah/SpecPlane](https://github.com/gauravbaruah/SpecPlane).

Apache 2.0.
