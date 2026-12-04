<!-- mcp-name: io.github.gauravbaruah/specplane -->

# SpecPlane

SpecPlane keeps a specification of what a system should do, and gives coding agents that specification when they change the code.

This release is the pre-release **0.1.0a5** (schema v9.2.1, hardened stdio MCP server, honest kernel, promote-before-merge, QA handshake, and live-watch viewer). It needs Python 3.10 or newer.

Isolated install is recommended:

```bash
uv tool install specplane==0.1.0a5
# or run without a global install:
uvx specplane==0.1.0a5 --help
# or with pip:
pip install "specplane==0.1.0a5"
```

Installing does not upload anything. Local usage logging stays on your machine in `~/.specplane/events` with zero upload; run `specplane usage disable` to turn it off.

The story, the pictures, and how to put SpecPlane into a product repo are on GitHub: [github.com/gauravbaruah/SpecPlane](https://github.com/gauravbaruah/SpecPlane).

Apache 2.0.
