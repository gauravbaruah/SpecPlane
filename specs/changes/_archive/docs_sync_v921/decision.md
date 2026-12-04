# docs_sync_v921

No blocking product decision. Docs-only fix after Clusters A–C (PRs #74–#78).

The consuming `AGENTS.md` snippet is now pinned to `initkit.CONSUMING_AGENTS` by a sensor, so the next schema bump that updates init will fail this check until the docs follow.

Not in this change: cutting `0.1.0a4`. When it ships, update the `0.1.0a3` lines in README, try, use-in-your-project, and PYPI.
