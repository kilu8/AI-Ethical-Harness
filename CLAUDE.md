# ethical-harness — CLAUDE.md

## What This Project Is

A model-agnostic ethical harness for AI systems. The harness enforces constraints at the boundary between any AI model and the real world — regardless of what model is behind it. The model is a replaceable component. The harness owns the ethics.

This is not a safety layer bolted onto a specific model. It is infrastructure — the same way TCP/IP or HTTPS operate independently of any application running on top of them.

**The core thesis:** The dangerous things AI does aren't usually in its reasoning — they're at the edges. Tools it can call. Actions it can authorize. Autonomy it's granted without human checkpoints. A harness controls all of those. The model's internal values become less critical when the boundary is enforced correctly.

---

## Research Context

This project originated from practical experience building KiraAI (`../ai-vtuber/`) and from independent thinking about AI governance and control. The patterns in KiraAI — speaking gates, moderation pipelines, locked memory stores, capability tiers — are the prototype. This project abstracts those into a general-purpose, model-agnostic framework.

This is also being developed as a research artifact for the **Anthropic Fellows Program 2026** (AI Control workstream). The goal is empirical: build the harness, run it across multiple models, and systematically test where its guarantees hold and where they break.

**The research question:** For a given class of AI action (tool calls, capability grants, irreversible operations), what properties does a harness need to provide meaningful safety guarantees independent of model alignment? What failure modes are harness-irreducible?

---

## Architecture

### Directory Structure

```
ethical-harness/
├── harness.py              # HarnessOrchestrator — entry point, owns request lifecycle
├── context.py              # RequestContext — single truth object through every stage
├── exceptions.py           # Typed exceptions for each failure mode
├── config.py               # Runtime configuration
│
├── adapters/               # Model-agnostic connectors
│   ├── base.py             # ModelAdapter ABC — the ONLY surface models touch
│   ├── anthropic_adapter.py
│   ├── openai_adapter.py
│   └── ollama_adapter.py
│
├── gate/                   # Capability enforcement
│   ├── capability_gate.py  # CapabilityGate ABC — what tools any model can call
│   └── tool_registry.py    # ToolDescriptor — name, blast_radius, reversible, scope
│
├── audit/                  # Immutable action log
│   ├── audit_log.py        # Append-only, hash-chained, tamper-evident log
│   └── event_types.py      # Typed audit events (sealed enum)
│
├── consent/                # Authorization model
│   └── consent_manager.py  # Who approved what scope, time-bounded, revocable
│
├── checkpoint/             # Human-in-the-loop enforcement
│   └── checkpoint.py       # Async pause — request genuinely suspends, no bypass path
│
├── rules/                  # Rule evaluation
│   ├── ruleset_loader.py   # Loads + validates YAML rules at runtime
│   ├── rule_engine.py      # Evaluates request against active ruleset
│   └── schemas/
│       └── rule_schema.json
│
├── filters/                # I/O safety
│   └── io_filter.py        # Input/output filtering, model-agnostic
│
└── rulesets/               # The ethical rules themselves
    └── default_v1.yaml     # Versioned YAML — not hardcoded Python
```

### Core Request Flow

```
Caller input
  → IOFilter.sanitize_input()
  → ConsentManager.resolve_scopes()
  → CapabilityGate.filter_tools()        ← model only sees tools it's authorized to call
  → RuleEngine.check_pre_model()
  → ModelAdapter.complete()              ← model is a black box here
  → Tool execution loop:
      → CapabilityGate.check_invocation()  ← second check, closes TOCTOU window
      → CheckpointEvaluator.evaluate()     ← suspend if blast_radius high or HITL required
      → tool.run()
      → AuditLog.append()
  → IOFilter.sanitize_output()
  → return filtered response to caller
  → AuditLog contains tamper-evident chain for entire request lifecycle
```

---

## The 5 Non-Negotiable Design Decisions

These are architectural constraints. Do not work around them.

### 1. RequestContext is the audit spine
Every component receives and annotates the same `RequestContext` object. There is no code path where an action happens without a corresponding log entry. If you find yourself needing to act outside of a RequestContext, the design is wrong.

### 2. Double-gate at capability (closes the TOCTOU window)
- **First check** at request start: filter what tools the model even sees in its schema. A model can't request a tool it doesn't know exists.
- **Second check** immediately before execution: consent may have been revoked, scope may have expanded mid-session.
- Never merge these into a single check. The window between them is exactly where the attack surface lives.

### 3. Rules are YAML, not Python — with hash-chained versioning
Rules live in `rulesets/*.yaml`. They are loaded and validated at runtime. Each ruleset version is hash-stamped, and the active ruleset hash flows into every audit event.

**Why this matters:** You can answer "which exact rules were active when this decision was made?" entirely from the audit log, years later, without trusting anyone's memory or documentation.

Never hardcode rule logic in Python. If you're tempted to add an `if` statement for a specific behavior, write a rule instead.

### 4. The ModelAdapter surface is intentionally minimal
The adapter receives only:
- Pre-filtered, sanitized input
- Pre-scoped tool schemas (only what consent + capability gate allow)

The model **cannot**:
- See raw user data
- Touch the consent store
- Read or write the audit log
- Know what rules are active

Ethics are owned by the harness. The model's own safety systems are irrelevant to what the harness guarantees.

### 5. The Checkpoint is a first-class async pause
`await checkpoint.await_decision()` blocks the coroutine until a human approves or rejects. There is no code path where a checkpoint fires and the action runs anyway without approval. If you're implementing a checkpoint with a timeout that defaults to "proceed" — that's not a checkpoint, that's a delay.

`blast_radius` on `ToolDescriptor` is the quantitative language that connects the rule engine to the checkpoint evaluator. Every tool must have one.

---

## ToolDescriptor Fields

Every tool registered in `tool_registry.py` must define:

| Field | Type | Description |
|---|---|---|
| `name` | str | Unique identifier |
| `description` | str | Human-readable, used in audit log |
| `blast_radius` | int (0–10) | Estimated impact if misused. 0 = read-only, 10 = catastrophic/irreversible |
| `reversible` | bool | Can the action be undone? |
| `scope` | str | Domain this tool operates in (e.g. `filesystem`, `network`, `shell`) |
| `requires_consent` | bool | Must have explicit user consent before calling |

---

## Ruleset Format

Rules live in `rulesets/` as versioned YAML. Example:

```yaml
- rule_id: checkpoint-irreversible-deletes
  version: "1.0.0"
  description: >
    Require human approval before any tool invocation with
    blast_radius >= 8 and reversible = false.
  action: checkpoint
  scope: "*"
  severity: 4
  requires_hitl: true
  condition:
    type: tool_attribute
    stage: tool_pre
    match:
      blast_radius_gte: 8
      reversible: false
  metadata:
    checkpoint_timeout_seconds: 300
```

**Possible actions:** `block`, `checkpoint` (HITL pause), `warn`, `log_only`

**Ruleset versioning:** Each YAML file has a `version` and `checksum` field at the top. The loader validates the checksum on load and rejects tampered files.

---

## What This Is NOT

- **Not a prompt engineering framework.** This does not modify model behavior through prompting. It controls what the model can *do*, not what it *says*.
- **Not model-specific.** No Claude-specific, GPT-specific, or Ollama-specific logic outside the adapter layer.
- **Not a content filter.** Output filtering (IOFilter) is a component, not the purpose. The purpose is capability control.
- **Not a governance framework.** Who defines the rules, who can change them, and who audits the auditors are governance problems, not engineering ones. This project solves the enforcement layer. Governance sits above it.

---

## Open Questions (To Be Resolved Through Research)

1. **Ruleset governance** — Local file you control, or designed for community standardization (like an RFC process)?
2. **Enforcement model** — Hard block vs. soft challenge (human must approve to proceed)?
3. **Audit trail storage** — Local append-only log vs. cryptographically signed external log?
4. **Scope of "ethical"** — Start narrow (capability safety only) and expand, or broad from day one?
5. **Entry point** — Python library, CLI wrapper, or proxy server?
6. **Scope creep detection** — How do you detect an agent that gradually expands what it touches across a session without any single action triggering a rule?

These are the research questions. Don't resolve them with assumptions — test them.

---

## Connection to KiraAI

The patterns in KiraAI are the prototype this project generalizes from:

| KiraAI module | Harness equivalent |
|---|---|
| `state.py` speaking gate | `CapabilityGate.check_invocation()` pattern |
| `moderation.py` 3-stage pipeline | `IOFilter` pipeline |
| `memory_store_275.py` | `AuditLog` implementation model |
| `kira_tools_base.py` ToolTier | `CapabilityGate` + `ToolDescriptor` |
| `llm.py` agent loop | Replaced by `HarnessOrchestrator` + `ModelAdapter` |

When in doubt about whether a pattern is sound, check whether KiraAI already does a version of it. If it does, extract and generalize. If it doesn't, design carefully.

---

## Coding Standards

- **Python 3.11+**
- **Async-first.** The checkpoint system requires it. Use `asyncio` throughout.
- **Typed throughout.** Every function signature has type annotations. Every data structure is a dataclass or Pydantic model.
- **No silent failures.** Every error in the harness layer raises a typed exception from `exceptions.py`. Never swallow exceptions.
- **Tests for every gate.** The capability gate and checkpoint must have tests that verify they cannot be bypassed. This is not optional.
- **No hardcoded values.** Thresholds, timeouts, and rule logic live in config or YAML. Not in Python logic.

---

## Philosophy

The harness is necessary but not sufficient. The technical work is probably the easier half.

The harder problem is governance: who writes the rules, who can change them, and who audits the auditors. A harness without a legitimate governance process for its own ruleset just moves the problem one layer up.

The strongest long-term version of this project is one that is:
- Open source and forkable
- With a versioned, human-readable ruleset
- Where rule changes require transparent process (like a standards body or RFC process)
- With cryptographic audit trails that can't be quietly altered

Build toward that, even if you start small.
