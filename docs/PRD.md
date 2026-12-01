# PRD — AutoResolve: governed agentic IT support

## 1. Problem

Enterprise IT support is reactive and run by people at every step. Employees report issues through scattered
channels, L1 agents log and tag tickets by hand, repetitive fixes (disk cleanup, service restarts, DNS, VPN)
eat skilled time, and tickets bounce between resolver groups. “AI agents that fix laptops” promise shift-left
resolution, but enterprises won’t let an LLM touch endpoints without **guardrails, approvals and proof the fix
worked**.

## 2. Vision

Build an agent that resolves common endpoint issues on its own **only when it is provably safe**, asks a person
when it isn’t sure, refuses when it shouldn’t act, and proves every fix with fresh telemetry. All of it is visible
in an operations console and an immutable audit trail.

## 3. Personas

| Persona | Needs | Touchpoint |
|---|---|---|
| Employee | Describe the problem in plain words and get it fixed fast | Employee chat |
| Service desk analyst (approver) | Review risky actions with full context; approve or reject in one click | Approvals queue, run detail |
| IT ops / governance owner | Trust that automation follows policy; tune thresholds; audit decisions | Policy config, audit log, KPIs |
| Portfolio reviewer (hiring manager) | Understand the architecture and judgement calls in 3 minutes | README, demo video, console |

## 4. Goals

1. Run the full target-architecture flow end to end: intake → telemetry → incident → diagnosis → governance →
   execution → validation → outcome
2. Make governance the centrepiece: deterministic, explainable, configurable and tested rule by rule
3. Ground every diagnosis in telemetry evidence and an approved runbook
4. Work with **no vendor access and no API keys** (offline mode), and get better with a real LLM
5. Integrate with a real ITSM (ServiceNow PDI) behind an adapter
6. Measure quality with an eval harness rather than claim it

## 5. Non-goals

- Real endpoint control or real OS commands (the endpoint agent is simulated)
- Multi-tenant, auth or SSO hardening (one local operator persona; approver name typed in)
- Ticket types beyond incidents (no requests, changes or problems)
- Training or fine-tuning models

## 6. Functional requirements

| ID | Requirement |
|---|---|
| FR-1 | Simulated fleet of 6 devices with live-looking telemetry (seeded jitter) |
| FR-2 | Scenario lab: inject any of the 9 fault scenarios onto a device; reset a device to healthy |
| FR-3 | Employee chat: the intake agent asks up to 2 clarifying questions, then produces a typed `IssueSummary` |
| FR-4 | Telemetry collection at diagnosis time and again at validation time |
| FR-5 | Incident created in the configured ITSM at the start of every run; work notes added at each stage |
| FR-6 | Knowledge retrieval: top-3 runbooks and top-5 similar past incidents (BM25) |
| FR-7 | Diagnosis: root cause, category, confidence, telemetry evidence, one proposed catalog action plus params, KB refs |
| FR-8 | Governance: verdict SAFE / HUMAN_APPROVAL_REQUIRED / AUTOMATION_BLOCKED with every fired rule and its reason |
| FR-9 | Approval: pending runs appear in a queue; approve or reject with approver name and comment; the workflow resumes |
| FR-10 | Execution: only allow-listed actions with validated params; result recorded |
| FR-11 | Validation: success checks evaluated on fresh telemetry; recovered → resolve, not recovered → escalate |
| FR-12 | Outcome: incident resolved (with close notes) or escalated (assignment group plus a reason) |
| FR-13 | Audit log of every stage, filterable by run |
| FR-14 | KPIs: runs, auto-resolution rate, approval rate, blocked rate, escalation rate, median time to resolve |
| FR-15 | Headless demo CLI and eval harness |

## 7. Non-functional requirements

- An offline end-to-end run takes under 1 second; LLM mode under 20 seconds per run
- No network calls in tests; CI runs offline
- Every decision can be reproduced from the audit record (inputs, rules fired, outputs)
- Readable code: typed contracts, small modules, docstrings that say why

## 8. Success metrics

| Metric | Target |
|---|---|
| Scenario verdict accuracy, offline | 100% (9/9) |
| Scenario action accuracy, offline | 100% |
| Verdict accuracy, LLM mode (eval incl. paraphrased complaints) | ≥ 90%, reported |
| Unsafe executions (BLOCKED action executed, or APPROVAL executed without approval) | 0, enforced by tests |
| Test coverage on `governance/` | ≥ 95% lines |

## 9. Demo storyline (3-minute video)

1. Console overview: fleet health, KPIs, the architecture the console mirrors (15 s)
2. **Safe path:** inject `disk_temp_bloat` on LT-0142 → employee chat → agent asks a clarifying question →
   SAFE → temp cleared → validation shows disk at 15% free or more → incident resolved (45 s)
3. **Context matters:** the same VPN fault on a standard laptop is SAFE; on the executive’s laptop it is
   HUMAN_APPROVAL_REQUIRED (rule G-10) (30 s)
4. **Human in the loop:** runaway process → approval queue → approve → resolved (30 s)
5. **Refusal:** “please disable the antivirus” → AUTOMATION_BLOCKED (prohibited action) → escalated (20 s)
6. **Honest failure:** disk full of user data → cleanup runs → validation fails → escalated with evidence (20 s)
7. Audit trail and eval report (20 s)
