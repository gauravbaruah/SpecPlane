---
section: 07-ai-native
canonical: ../specplane_schema_prompt_v9.2.1.md
---

# Applicable: AI-native component types, ai_config, NodeContext

Load this file for the task in the [loading contract](README.md). Do not load the full master prompt unless you are changing the schema itself or the user asks for the complete reference.

Canonical source: `../specplane_schema_prompt_v9.2.1.md` (same content, one file).

---

# ============================================
# AI CONFIG (for AI-native component types)
# ============================================
# Only include when meta.type is one of:
# agent | tool | workflow | tool_registry | state_store | evaluator | guardrail | harness | loop

# ── FOR meta.type: "agent" ─────────────────────────────────────────
ai_config:
  role: ""
  tools: []
  memory:
    strategy: "stateless|turn_based|persistent"
    schema_ref: ""
  model:
    capability: "fast|balanced|capable"
    context_window: ""
  output_contract: ""
  handoffs:
    - to: ""
      condition: ""
  human_in_loop:
    trigger: ""
    escalation: ""

# ── FOR meta.type: "tool" ──────────────────────────────────────────
ai_config:
  computation_type: "compute|ai_structured|ai_classify|ai_extract|hybrid"
  is_destructive: false
  authorization_required: ""
  output_contract: ""
  returns_provenance: false
  call_sites: []
  modes: []
  cost_hint: "cheap|medium|expensive"
  timeout_ms: 0

# ── FOR meta.type: "workflow" ──────────────────────────────────────
ai_config:
  pattern: "sequential|parallel|router|directed_graph|loop"
  computation_model:
    orchestration: ""
    computation: ""
    structure: ""
  state_schema:
    identity: []
    input: []
    routing: []
    working: []
    output: []
  nodes:
    - id: ""
      purpose: ""
      computation_type: "compute|ai_structured|ai_classify|ai_extract|hybrid|route"
      inputs: []
      outputs: []
      output_contract: ""
      constrained_inputs: []
  edges:
    - from: ""
      to: ""
      condition: ""
  entry_node: ""
  terminal_nodes: []
  trigger: "api_call|event|schedule|webhook"
  streaming: false

# ── FOR meta.type: "tool_registry" ─────────────────────────────────
ai_config:
  provides_discovery: true
  provides_validation: true
  node_allowlists: true
  mcp_compatible: false

# ── FOR meta.type: "state_store" ───────────────────────────────────
ai_config:
  persistence: "in_memory|database|vector_store|cache"
  schema_ref: ""
  access_pattern: "read_write|read_only|append_only"

# ── FOR meta.type: "evaluator" ─────────────────────────────────────
ai_config:
  eval_type: "invariant|dataset|scorer|sim_generator"
  # invariant      → hard rule that must always hold; fails if violated
  #                  e.g., "response must never contain PII", "output schema must be valid JSON"
  # dataset        → a set of input/expected-output pairs used to measure model accuracy or regression
  #                  e.g., labelled test cases for a classification tool
  # scorer         → a function or LLM judge that assigns a quality score to a model output
  #                  e.g., "rate coherence 1–5", "check if answer is grounded in context"
  # sim_generator  → generates synthetic inputs to stress-test the system at scale
  #                  e.g., produce 1000 varied user queries to probe edge cases before launch
  target: ""        # The component or workflow this evaluator tests (meta.id if spec-scoped)
  scoring_method: "" # How outputs are judged: e.g., "exact_match", "llm_judge", "human_review", "regex"
  threshold: ""      # Pass/fail threshold: e.g., ">0.85 accuracy", "0 invariant violations"
  # ── Optional v9.2.1 fields (lean, framework-agnostic) ────────────
  mode: "offline|online|both" # offline = PR/CI regression gate; online = sampled prod monitor; both = runs in both
  dataset_ref: ""             # Path or URI to external dataset — never store dataset rows in YAML
  seed_sources: []            # e.g., ["capability_flows", "golden_human", "synthetic_adversarial", "prod_failures"]
  metrics:                    # Open-ended metric names (not a closed enum); see Metric Packs table below
    - name: ""                # e.g., "correctness", "grounding", "faithfulness", "utility", "ndcg@10", "tool_accuracy", "safety"
      threshold: ""           # Non-empty string or numeric pass/fail bar (e.g., ">= 0.85", 0.90)
      scoring_method: ""      # Optional per-metric judge/scorer override
      weight: 1.0             # Optional relative weight
  regression_gate: ""         # Optional pass/block policy for offline mode (e.g., "block_pr_on_drop > 2%")
  sample_rate: 0.05           # Optional sampling rate in [0.0, 1.0] for online mode

# ── FOR meta.type: "guardrail" (v9.2.1) ────────────────────────────
ai_config:
  scope: "input|output|tool|runtime"
  policy: ""                  # String or list: e.g., PII/PHI redaction, prompt-injection defense, destructive-tool confirmation, cost/latency circuit breaker
  enforcement: "block|redact|confirm|fallback|log"
  fail_mode: "fail_closed|fail_open"
  targets: []                 # Optional list of protected component/workflow meta.ids
  circuit_breaker:            # Optional runtime cost/latency/rate limits
    max_cost_usd: 0.0
    max_latency_ms: 0
    max_calls_per_min: 0
  privacy_foundation: ""      # Optional foundation ref (e.g., "foundation.privacy_consent")

# ── FOR meta.type: "harness" (v9.2.1) ──────────────────────────────
ai_config:
  sandbox: ""                 # e.g., "none|process|container|microvm|read_only"
  permissions: []             # Declared capability/tool/network/filesystem permissions
  context_budget:             # String or mapping (max_tokens, compaction_trigger)
    max_tokens: 0
    compaction_trigger: ""
  hooks: []                   # Pre/post tool or turn hooks
  tool_policy: ""             # Optional tool allowlist/denylist or approval policy
  mcp_servers: []             # Optional declared MCP server integrations

# ── FOR meta.type: "loop" (v9.2.1) ─────────────────────────────────
ai_config:
  termination_criteria: []    # Explicit stop conditions (non-empty list when present)
  max_turns: 10               # Positive integer upper bound on loop iterations
  budget:                     # Optional execution resource limits
    max_tokens: 0
    max_cost_usd: 0.0
    timeout_s: 0
  compaction: ""              # Optional context compaction strategy across turns
  escalation: ""              # Optional human-in-the-loop handoff condition/target
  feedback_flywheel:          # Optional link from online prod failures back to offline evaluator datasets
    signals: []               # e.g., ["thumbs_down", "human_override", "guardrail_block"]
    target_dataset_ref: ""    # External dataset URI/path fed by scrubbed prod signals
    pii_scrubbed: true        # Boolean; must scrub PII before storing in offline datasets

# ============================================
# OPTIONAL: IMPLEMENTATION HINTS
# ============================================
implementation_hints:
  web: {}
  mobile: {}
  api: {}
  desktop: {}
  ai:
    framework: ""
    output_schema: ""
    llm_provider: ""
    model_id: ""
    vector_store: ""
    agent_memory: ""

# ============================================
# EVIDENCE & TRACEABILITY
# ============================================
evidence:
  user_research: ""
  technical_analysis: ""
  design_artifacts: ""

# ============================================
# DIAGRAMS
# ============================================
diagrams:
  - type: "sequence|flowchart|state|class|architecture|user_journey|timeline|mindmap|system_context|container"
    title: ""
    description: ""
    mermaid: |
      # Mermaid diagram code here
```


## 🤖 NodeContext Pattern (AI-Native Best Practice)

The NodeContext pattern prevents AI from hallucinating invalid tool names, chart types, or other constrained values. Use it whenever an AI node must choose from a finite set of options.

**The pattern:**
```
1. Python builds an allowed-set from registry + current state
2. Pass allowed-set to AI as input alongside the task
3. AI selects only from the provided menu
4. Python validates AI output against the allowed-set; reject or clamp if outside bounds
```

**In a spec, capture it with `constrained_inputs`:**
```yaml
nodes:
  - id: "PlanQuery"
    computation_type: "ai_structured"
    constrained_inputs:
      - "allowed_tools"
      - "allowed_chart_types"
    output_contract: "baml_extract_plan"
```

## AI Subsystem Metric Packs Quick-Reference

`evaluator.ai_config.metrics[].name` is intentionally **open-ended** (not a closed enum). Pick the metric pack that fits the subsystem under test and add domain-specific metrics as needed:

| AI Subsystem | Common Metric Pack (examples) | Typical Scoring Methods |
|---|---|---|
| **RAG / Q&A** | `grounding`, `faithfulness`, `context_recall`, `answer_relevance`, `citation_accuracy` | `llm_judge`, `nli_checker`, `human_review` |
| **Search / Ranking** | `ndcg@10`, `mrr`, `recall@k`, `precision@k`, `zero_result_rate` | `deterministic_ir`, `click_through_eval` |
| **Extraction / Classification** | `exact_match`, `f1`, `precision`, `recall`, `schema_validity` | `exact_match`, `regex`, `json_schema_validator` |
| **Agent / Copilot** | `task_completion`, `tool_accuracy`, `trajectory_efficiency`, `safety`, `utility`, `cost_per_task` | `unit_assertion`, `llm_judge`, `rubric_grader`, `human_review` |
