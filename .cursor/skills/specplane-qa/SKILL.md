---
name: specplane-qa
description: Verify acceptance criteria and record QA evidence for an open or promoted change. Use when an external, browser, Playwright, or 3rd-party QA agent needs to handshake with SpecPlane, or when conducting human QA checklist verification and sign-off.
---

# SpecPlane QA

Verification and evidence recording for acceptance criteria on open or promoted SpecPlane changes.

Do not slurp `specs/`. Call the kernel CLI or MCP server.

## External / Browser / 3rd-Party QA Agent 3-Step Handshake

When an external QA agent (browser automation, Playwright, API tester, or integration test runner) verifies a change, follow this 3-step handshake:

### 1. Read Criteria First

Query merged acceptance criteria before executing tests.

- **MCP tool:** `get_acceptance_criteria(change="<slug>")`
- **CLI:** `specplane criteria --change <slug> --json --spec-root specs` (fallback: `python3 tools/specplane/cli.py criteria --change <slug> --json --spec-root specs` only if `specplane` is not on PATH)

The payload returns:
- Live capability and foundation criteria merged with open change criteria (`specs/changes/<slug>/success.yaml`)
- Declared target paths (`realization.paths`) to locate test targets
- Execution mode (`automated`, `manual`, or `mixed`) and test type (`unit`, `api`, `integration`, `ux`, `smoke`, `manual`, etc.)
- Bound check status (linked sensors or bound runners)

### 2. Execute Verification

Run real verification against the target build, running service, or deployed revision:
- Browser / Playwright end-to-end flows
- API / HTTP contract tests
- Integration and smoke test suites
- Visual regression or UX checks

Do not fabricate results or invent passes. Unbound or unexecuted criteria remain unverified until tested.

### 3. Write Structured Evidence Back

Record verification outcomes back into SpecPlane.

- **MCP tool:**
  ```json
  record_evidence({
    "change": "<slug>",
    "criterion_id": "<criterion_id>",
    "outcome": "pass",
    "test_type": "ux",
    "runner": "playwright",
    "commit_sha": "<sha>",
    "artifact_refs": ["artifacts/checkout_screenshot.png", "artifacts/trace.zip"],
    "notes": "Verified happy path checkout in headless Chromium"
  })
  ```

- **CLI:**
  ```bash
  specplane record-evidence \
    --spec-root specs \
    --change <slug> \
    --criterion-id <criterion_id> \
    --outcome <pass|fail|error|skipped|blocked> \
    --test-type <unit|module|api|integration|ux|smoke|regression|manual> \
    --runner <runner_name> \
    [--commit-sha <sha>] \
    [--artifact-ref <path_or_url>] \
    [--notes "<notes>"] \
    [--sensor-id <sensor_id>]
  ```
  Fall back to `python3 tools/specplane/cli.py record-evidence ...` only if `specplane` is not on PATH.

This writes an external evidence record into `.specplane/evidence/` tagged `source: external_agent` and updates `specs/changes/<slug>/evidence.json`.

---

## Manual Human QA Checklist Flow

For criteria with `execution_mode: manual` or `test_type: ux|manual`, or when a human tester, founder, or QA reviewer performs verification:

### 1. Generate Non-Technical Checklist

Generate a checklist without engineering diagnostics, internal stack traces, or unit test details:

```bash
specplane checklist --spec-root specs --change <slug>
```

Add `--json` for machine-readable output. Fall back to `python3 tools/specplane/cli.py checklist ...` only if `specplane` is not on PATH.

### 2. Surface in Chat

Format and display the non-technical checklist directly in the chat response for the reviewer to inspect and test.

Example surfaced checklist:
```markdown
### QA Acceptance Checklist for `<slug>`
- [ ] **criterion.checkout_flow** — User can complete checkout with a valid card
  - *Scenario:* Add item to cart, fill shipping address, enter test card, confirm payment.
- [ ] **criterion.cookie_consent_banner** — Cookie consent banner displays on first visit and respects opt-out
```

### 3. Record Human Sign-Off

Once the reviewer explicitly approves, rejects, or defers a criterion:

```bash
specplane checklist \
  --spec-root specs \
  --change <slug> \
  --sign-off <criterion_id> \
  --reviewer "<name>" \
  [--outcome passed|failed|rejected|deferred] \
  [--notes "<notes>"]
```

Fall back to `python3 tools/specplane/cli.py checklist ...` only if `specplane` is not on PATH.

This records `source: human_signoff` in `evidence.json`, updates acceptance status, and marks the item complete in subsequent checklist views.
