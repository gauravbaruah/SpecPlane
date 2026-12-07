<!-- mcp-name: dev.specplane/specplane -->

# SpecPlane

SpecPlane keeps a specification of what a system should do, and gives coding agents that specification when they change the code.

This release is the pre-release **0.1.0a9** (schema v9.2.1, slim default `specplane init` with `--vendor-cli` & `--example tiny-saas`, quiet first `check_sync`, `--version`, `specplane/` Python package layout, 10-tool stdio MCP server, and live-watch viewer). It needs Python 3.10 or newer.

Isolated install is recommended:

```bash
uv tool install specplane==0.1.0a9
# or run without a global install:
uvx specplane==0.1.0a9 --help
# or with pip:
pip install "specplane==0.1.0a9"
```

Installing does not upload anything. Local usage logging stays on your machine in `~/.specplane/events` with zero upload; run `specplane usage disable` to turn it off.

The story, the interactive demo, and how to put SpecPlane into a product repo live at [specplane.dev](https://specplane.dev) ([demo](https://specplane.dev/demo)) and on GitHub: [github.com/gauravbaruah/SpecPlane](https://github.com/gauravbaruah/SpecPlane).

Apache 2.0.
