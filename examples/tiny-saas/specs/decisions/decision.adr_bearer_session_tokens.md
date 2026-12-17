---
id: decision.adr_bearer_session_tokens
date: "2026-09-18"
status: decided
domain: security
summary: "Require explicit single-use reset tokens and bearer sessions rather than implicit cookies"
affected_spec_ids:
  - capability.authentication
  - foundation.security_baseline
---

## Decision

Authenticate API requests via explicit bearer session tokens (`inv_bearer_auth_only`) and burn password-reset tokens on first use (`inv_reset_token_single_use`). Both `capability.billing` and `capability.notifications` depend on `account_session` lifecycle invariants remaining intact.
