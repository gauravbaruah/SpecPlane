# SpecPlane roadmap

Recorded 24 Nov 2026, Toronto. Priority only. Nothing here is in progress.

## Product

SpecPlane is the control plane that connects design intent, implementation, acceptance testing, and verified evidence. Code intelligence (Graphify) sits beside it. A specification repository alone is not the product.

**Invariant.** Every major implementation must be traceable to intent, evaluated against explicit acceptance criteria, and accompanied by a versioned report containing verifiable evidence.

Passing a test is not proof that the specification is fully satisfied.

## P0

### Mandatory implementation reports

Every major implementation or change produces a versioned report, tied to the PR, the commit, and the specification revision. A major change is not verified without that report. An emergency change can proceed with an explicit exception and a follow-up reconciliation.

| Section | What it establishes |
|---|---|
| Scope | Which specs and capabilities changed |
| Implementation | What code changed and why |
| Acceptance coverage | Which criteria have executable tests |
| Verification | Passed, failed, blocked, or unverified |
| Deviations | Differences from approved intent |
| Impact | Related specs and potentially affected components |
| Evidence | Test runs, commits, artifacts |
| Disposition | Ready, conditional, or not ready |

### Spec-to-test bindings and execution

Every testable acceptance criterion has a stable identifier and its spec, a test definition or executable binding, a runner (Playwright, pytest, Vitest, or another), an execution result and evidence, and a status: passed, failed, blocked, or unverified.

### Hierarchical exploration

Project, then capability, then feature, then spec, then acceptance criteria. A question such as CueCogito, Capture, Voice Notes, Offline Recording returns the requirements, design decisions, implementation references, acceptance tests, evidence, outstanding gaps, and change history. From one criterion you can go deeper, or back up to the parent capability. The same navigation works in the CLI, over MCP, and later in a graphical explorer. Agents navigate it the same way a person does.

## P1

### Graphify integration

Implementation intelligence across Graphify, GitHub, Cursor, and Codex.

### AI-generated acceptance tests

Coding agents generate candidate acceptance tests. A person reviews them. SpecPlane executes them and attaches the result to the right specification.

## P2

### Graphical specification explorer

The hierarchy, the four drawings of one change, and the report, in a page a teammate can open.

Added 1 Dec 2026. The viewer is interactive: notes, comments, and questions on the picture. It launches with the code, not as a separate chore. It shows the architecture and a live snapshot of what is happening in the codebase.

### Continuous reconciliation

When an agent implements something, SpecPlane detects the relevant changes, names the affected specifications, runs the bound acceptance tests, produces the report, and flags specifications that need updating. Implemented behavior can get ahead of the live specs. CueCogito already showed that.

## Proving ground

CueCogito first. SpecPlane produces reports on major pull requests, with acceptance tests and links back to individual specifications. That is the loop. Automating the rest waits until this loop is real.

## Four drawings of one change

Kept from the 18 Nov 2026 conversation. One change has four pictures, not one UML pile.

- Developer: the information flow, including the branch a coding agent is likely to skip.
- Product manager: the journey. Who starts, what appears, what we refuse.
- Technical product manager: capabilities wired to components, and which acceptance items still have no evidence.
- Engineering leader: what this change touches downstream.

The kit declares the four pictures. The skills refuse to code while one is blank. The viewer shows them as one open change. Promote is the moment that page becomes the history of the feature.
