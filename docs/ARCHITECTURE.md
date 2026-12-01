# Architecture — AutoResolve

## 1. Target architecture → what we build

The target architecture (`docs/assets/target-architecture.png`) uses Nexthink and ServiceNow. We keep **every
box and every arrow** and replace each vendor component with our own service behind the same contract.

| Target box | Responsibility | AutoResolve component | Module |
|---|---|---|---|
| Employee | Reports the issue | Employee chat (console) | `web/` → `api/routes_intake.py` |
| Nexthink Spark | Asks clarifying questions, writes the issue summary | **Intake agent** | `agents/intake.py` |
| Employee laptop | Endpoint being diagnosed | **Simulated device** (fault scenarios) | `endpoint/simulator.py` |
| Endpoint monitoring | Collects laptop telemetry | **Telemetry collector** + store | `endpoint/telemetry.py`, `store/telemetry_repo.py` |
| Diagnostic processing | Issue + device context + telemetry | **Diagnosis agent** + context builder | `agents/diagnosis.py`, `knowledge/` |
| Incident management | Creates and manages the incident | **ITSM adapter** (local or ServiceNow PDI) | `itsm/` |
| Knowledge Base | Approved procedures | Markdown runbooks + BM25 index | `data/kb/*.md`, `knowledge/kb.py` |
| Historical incidents | Past tickets and outcomes | Synthetic history + BM25 + success stats | `data/history/incidents.jsonl`, `knowledge/history.py` |
| Policies & device context | Operational guardrails | `config/policies.yaml`, `config/fleet.yaml` | `governance/policy.py` |
| ServiceNow AI governance | Decides if automation is safe | **Governance engine** (pure rules) | `governance/` |
| SAFE / APPROVAL / BLOCKED | Three outcomes | `Verdict` enum + workflow routing | `workflow/graph.py` |
| Nexthink Remote Actions | Executes the approved action only | **Executor** → endpoint agent (allow-list) | `execution/executor.py`, `endpoint/agent.py` |
| Validation | Fresh telemetry checks recovery | **Validator** | `execution/validator.py` |
| Incident outcome | Resolve, close or escalate | Outcome node → ITSM | `workflow/nodes.py` |

## 2. Logical view

```mermaid
flowchart LR
  subgraph Employee side
    E[Employee chat] <--> IA[Intake agent]
  end
  subgraph Endpoint
    D[Simulated device<br/>+ fault scenarios] --> TC[Telemetry collector]
    EA[Endpoint agent<br/>allow-listed actions] --> D
  end
  IA -- IssueSummary --> WF((LangGraph workflow))
  TC -- TelemetrySnapshot --> WF
  WF <--> ITSM[(ITSM adapter<br/>local | ServiceNow PDI)]
  WF <--> K[(Knowledge: runbooks<br/>+ past incidents)]
  WF --> DX[Diagnosis agent<br/>LLM or offline rules]
  DX -- Diagnosis --> GOV[Governance engine<br/>pure rules + policies.yaml]
  GOV -- SAFE --> EX[Executor]
  GOV -- APPROVAL --> AQ[Approval queue] -- approved --> EX
  GOV -- BLOCKED --> ESC[Escalate]
  EX --> EA
  EX --> VAL[Validator<br/>fresh telemetry]
  VAL -- recovered --> RES[Resolve]
  VAL -- not recovered --> ESC
  WF --> AUD[(Audit log)]
```

## 3. Workflow (LangGraph)

Two compiled graphs share one state type and the same node functions.

**Main graph** (`build_main_graph`), started by `POST /api/runs`:

```mermaid
stateDiagram-v2
  [*] --> collect_telemetry
  collect_telemetry --> open_incident
  open_incident --> retrieve_context
  retrieve_context --> diagnose
  diagnose --> govern
  govern --> execute: SAFE
  govern --> await_approval: APPROVAL
  govern --> escalate: BLOCKED
  await_approval --> [*]: run paused (state=awaiting_approval)
  execute --> validate
  validate --> resolve: recovered
  validate --> escalate: not recovered / action failed
  resolve --> [*]
  escalate --> [*]
```

**Resume graph** (`build_resume_graph`), started by approve or reject:
`approval_gate → execute → validate → resolve | escalate`. A rejection routes `approval_gate → escalate`.

Why two graphs instead of a LangGraph interrupt plus checkpointer: the run is persisted in our own `runs` table
as a typed `Run`. Resuming from that record is simpler to test, survives restarts, and keeps one source of truth.
Record this as ADR-002.

### Workflow state

```python
class WorkflowState(TypedDict, total=False):
    run: Run                    # the typed record (DATA_MODEL.md), saved after every node
    telemetry: TelemetrySnapshot
    route: str                  # set by routing nodes
```

Each node: reads `state["run"]`, does one job, appends `AuditEvent`s, adds an ITSM work note where noted, saves
the run, and returns the updated state. Nodes take their dependencies from a `Services` container (below),
never from globals.

| Node | Does | ITSM side effect |
|---|---|---|
| `collect_telemetry` | `collector.collect(device_id)`; stores the snapshot on the run | — |
| `open_incident` | Creates the incident from the `IssueSummary` | create (state New → In Progress) |
| `retrieve_context` | Top-3 runbooks, top-5 similar incidents | work note: context summary |
| `diagnose` | `diagnoser.diagnose(issue, telemetry, device, kb, similar, catalog)` | work note: diagnosis + evidence |
| `govern` | `GovernanceEngine.evaluate(...)` → `GovernanceDecision`; route on the verdict | work note: verdict + rules fired |
| `await_approval` | Sets `run.state = awaiting_approval` | work note: “Awaiting approval for <action>” |
| `approval_gate` | Routes on `run.approval.decision` | work note: approver decision |
| `execute` | `executor.execute(action, params)` (re-checks the verdict or approval itself, defence in depth) | work note: action result |
| `validate` | Fresh telemetry; evaluates `success_checks` | work note: check table |
| `resolve` | `run.state = resolved` | resolve with close notes |
| `escalate` | `run.state = escalated` with a reason | assign to group + work note |

## 4. Components

### 4.1 Endpoint simulator (`endpoint/`)
- `simulator.py` — `Fleet` holds a `DeviceState` per device (see `SCENARIOS.md`). `inject(scenario_id,
  device_id)`, `reset(device_id)`, `tick()` for jitter.
- `telemetry.py` — `TelemetryCollector.collect(device_id) -> TelemetrySnapshot`, derived from `DeviceState` plus
  seeded jitter.
- `agent.py` — `EndpointAgent.run(action_id, params) -> ActionResult`. Maps action IDs to handler functions that
  mutate `DeviceState`. Unknown IDs raise `ActionNotAllowed`.

### 4.2 Knowledge (`knowledge/`)
- `kb.py` — loads `data/kb/*.md` (YAML front-matter: `id, title, category, action_id, symptoms`), BM25 over
  title + symptoms + body, `search(query, k=3) -> list[KnowledgeHit]`.
- `history.py` — loads `data/history/incidents.jsonl`, BM25 search, plus `success_rate(action_id, category)
  -> (rate, n)` used by rule G-12.
- `scripts/generate_history.py` — a seeded generator producing ~300 synthetic past incidents (committed output).

### 4.3 Agents (`agents/`)
- `intake.py` — `IntakeAgent.respond(session, message) -> IntakeReply`. Two implementations: `LLMIntake` and
  `RuleIntake` (offline).
- `diagnosis.py` — `Diagnoser.diagnose(...) -> Diagnosis`. Two implementations: `LLMDiagnoser` and
  `RuleDiagnoser` (offline). Contracts and prompts are in `INTEGRATIONS.md`.

### 4.4 Governance (`governance/`)
- `catalog.py` — loads and validates `config/actions.yaml` into `ActionSpec` models.
- `policy.py` — loads `config/policies.yaml` into a `Policy` model.
- `checks.py` — the metric resolver and comparison ops shared with the validator (`disk_free_pct`,
  `service:{name}`, `process_cpu:{name}`, `process_running:{name}`, …).
- `rules.py` — one function per rule, each returning `RuleResult | None`.
- `engine.py` — `GovernanceEngine.evaluate(ctx: GovernanceContext) -> GovernanceDecision`. The most severe verdict wins.

### 4.5 Execution (`execution/`)
- `executor.py` — refuses unless (verdict == SAFE) or (verdict == APPROVAL and approval == approved). Validates
  params against the catalog again, then calls the endpoint agent.
- `validator.py` — collects fresh telemetry and evaluates `success_checks` with `checks.py`.

### 4.6 ITSM (`itsm/`)
- `base.py` — `ITSMAdapter` protocol: `create_incident`, `add_work_note`, `set_in_progress`, `resolve`,
  `escalate`, `get`, `list_recent`.
- `local.py` — SQLite implementation (numbers `INC0010001`…).
- `servicenow.py` — PDI Table API (see `INTEGRATIONS.md`).

### 4.7 Persistence (`store/`)
SQLite file at `var/autoresolve.db`. Tables:

| Table | Columns |
|---|---|
| `runs` | `id TEXT PK, created_at, updated_at, device_id, scenario_id, state, verdict, incident_number, body JSON` |
| `audit_events` | `id INTEGER PK, run_id, at, stage, actor, message, data JSON` |
| `telemetry` | `id INTEGER PK, device_id, collected_at, body JSON` |
| `intake_sessions` | `id TEXT PK, device_id, created_at, status, body JSON` |
| `incidents` | (local ITSM only) `number TEXT PK, created_at, state, body JSON` |

Repositories wrap the SQL; nothing else touches `sqlite3`.

### 4.8 Services container (`services.py`)
`build_services(settings) -> Services` wires fleet, collector, endpoint agent, KB, history, intake agent,
diagnoser, governance engine, executor, validator, ITSM adapter, repositories and audit logger according to
settings. The API, CLI and tests all build through this one function. Tests pass overrides.

## 5. Repository layout

```
autoresolve/
├── CLAUDE.md  README.md  PROGRESS.md  Makefile  pyproject.toml  .env.example
├── Dockerfile  docker-compose.yml  .github/workflows/ci.yml
├── config/            actions.yaml  policies.yaml  fleet.yaml  scenarios.yaml
├── data/
│   ├── kb/            *.md runbooks (one per catalog action, plus 3 general ones)
│   └── history/       incidents.jsonl
├── docs/              (this kit) + adr/ADR-00x-*.md
├── scripts/           generate_history.py
├── src/autoresolve/
│   ├── models.py  settings.py  services.py  cli.py  demo.py
│   ├── endpoint/      simulator.py  telemetry.py  agent.py  scenarios.py
│   ├── knowledge/     kb.py  history.py
│   ├── agents/        intake.py  diagnosis.py  prompts.py  offline_rules.py
│   ├── llm/           base.py  anthropic_provider.py  openai_provider.py
│   ├── governance/    catalog.py  policy.py  checks.py  rules.py  engine.py
│   ├── execution/     executor.py  validator.py
│   ├── itsm/          base.py  local.py  servicenow.py
│   ├── workflow/      state.py  nodes.py  graph.py
│   ├── store/         db.py  runs_repo.py  audit_repo.py  telemetry_repo.py  sessions_repo.py
│   ├── eval/          harness.py  variants.yaml
│   └── api/           app.py  routes_*.py  schemas.py
├── web/               React + Vite + TS app (src/, dist/)
└── tests/             unit/  integration/  contract/
```

## 6. Design decisions (write each as a short ADR in `docs/adr/`)

| ADR | Decision | Reason |
|---|---|---|
| 001 | Governance as pure deterministic code, with thresholds in YAML | Auditable, testable rule by rule; the LLM can’t argue its way past policy |
| 002 | Persist the run; resume through a second graph rather than a LangGraph checkpointer | One source of truth, survives restarts, easy to test |
| 003 | Simulated endpoints with injected scenarios instead of VMs | Reproducible, safe, CI-friendly; same contract a real agent would implement |
| 004 | BM25 rather than embeddings for v1 | No model download, deterministic, good enough for runbook-sized corpora; the interface allows swapping in pgvector later |
| 005 | An offline rule-based diagnoser as a first-class provider | Demo and tests run without keys; also gives a baseline to compare LLM mode against in evals |
| 006 | ITSM behind an adapter with ServiceNow PDI support | Real enterprise integration without vendor licences |
