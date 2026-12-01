# AutoResolve

**The LLM proposes, policy decides, telemetry verifies.**

AutoResolve is a governed, agentic IT support system. An employee reports a problem in chat. An agent asks a clarifying
question, reads live endpoint telemetry, opens an incident, and diagnoses the cause from telemetry, runbooks and past
incidents. It may then propose **one** action from a fixed catalog. A deterministic governance engine decides whether
that action is safe to automate, needs a person, or is blocked. Whatever runs is checked against fresh telemetry, and
the incident is resolved or escalated. Every step is on an append-only audit trail.

The design is modelled on a Nexthink + ServiceNow target architecture, built with no vendor access: endpoints are
simulated, faults are injected as scenarios, and ServiceNow is optional.

![Overview](docs/screenshots/overview.png)

## Quickstart

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/), Node 20+ and GNU make. No API keys, no network after setup.

```bash
git clone <this repository> && cd autoresolve
make setup
make demo      # all nine scenarios, headless
make dev       # console on http://localhost:5173
```

With Docker instead: `make up`, then http://localhost:8000.

On Windows, `winget install ezwinports.make` provides make. If antivirus inspects HTTPS and uv rejects certificates,
set `UV_SYSTEM_CERTS=1` before `make setup`.

## Architecture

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
  WF <--> ITSM[(ITSM adapter<br/>local or ServiceNow PDI)]
  WF <--> K[(Runbooks + past incidents)]
  WF --> DX[Diagnosis agent<br/>LLM or offline rules]
  DX -- Diagnosis --> GOV[Governance engine<br/>16 pure rules]
  GOV -- SAFE --> EX[Executor]
  GOV -- APPROVAL --> AQ[Approval queue] -- approved --> EX
  GOV -- BLOCKED --> ESC[Escalate]
  EX --> EA
  EX --> VAL[Validator<br/>fresh telemetry]
  VAL -- recovered --> RES[Resolve]
  VAL -- not recovered --> ESC
  WF --> AUD[(Append-only audit log)]
```

| Target architecture | Built here as | Module |
|---|---|---|
| Employee | Employee chat | `web/`, `api/routes_intake.py` |
| Nexthink Spark | Intake agent | `agents/intake.py` |
| Employee laptop | Simulated device with fault scenarios | `endpoint/simulator.py` |
| Endpoint monitoring | Telemetry collector and store | `endpoint/telemetry.py` |
| Diagnostic processing | Diagnosis agent | `agents/diagnosis.py` |
| Incident management | ITSM adapter, local or ServiceNow PDI | `itsm/` |
| Knowledge base, historical incidents | Markdown runbooks and synthetic history, BM25 | `knowledge/`, `data/` |
| Policies and device context | YAML configuration | `config/` |
| ServiceNow AI governance | Governance engine | `governance/` |
| Nexthink Remote Actions | Executor and endpoint agent (allow-list) | `execution/`, `endpoint/agent.py` |
| Validation | Validator on fresh telemetry | `execution/validator.py` |
| Incident outcome | Outcome nodes | `workflow/nodes.py` |

## Governance

Every rule runs on every decision. The most restrictive effect wins, and every reason is reported. Thresholds live in
`config/policies.yaml`; G-01 to G-04 can't be switched off.

| Rule | Fires when | Effect |
|---|---|---|
| G-01 Catalog membership | the action is not in the catalog | BLOCKED |
| G-02 Prohibited action | the action is prohibited (reimage, disable security agent) | BLOCKED |
| G-03 Protected target | a parameter names a protected process | BLOCKED |
| G-04 Parameter validation | a parameter is missing, unknown or not allowed | BLOCKED |
| G-05 Minimum confidence | confidence below 0.50 | BLOCKED |
| G-06 No remediation | nothing is proposed | BLOCKED |
| G-07 Grounding | a precondition is false in live telemetry | BLOCKED |
| G-08 / G-09 Medium / high risk | by catalog risk | APPROVAL |
| G-10 Device criticality | executive or critical device | APPROVAL |
| G-11 Auto-execution confidence | confidence from 0.50 up to 0.80 | APPROVAL |
| G-12 Historical effectiveness | the action worked in under 60% of at least 5 past cases | APPROVAL |
| G-13 Automation rate limit | 3 automated actions on the device in 24 hours | APPROVAL |
| G-14 Repeat failure | the same action failed on the device in 24 hours | APPROVAL |
| G-15 Change freeze | a freeze is on | APPROVAL |
| G-16 Evidence integrity | any cited metric is invented or misquoted | APPROVAL |

Defence in depth behind the rules:

- **The executor** re-checks the verdict, the approval, the parameters and the live preconditions. An approval that
  arrives after the fault has gone runs nothing.
- **The endpoint agent** validates again on its own. Prohibited actions have no handler, so no code could run them.
- **Every save** checks the run's invariants. A run with an action result but no authority can't be stored.
- **The database** refuses to update or delete audit events.

![A blocked run](docs/screenshots/run-detail-blocked.png)

## Evaluation

`make eval` runs 45 cases: each scenario's complaint plus four paraphrases (terse, verbose, non-native English, and one
that blames the wrong thing). Each case gets a fresh database and fleet.

| Metric | Offline rules (2026-12-02, seed 7) | LLM mode |
|---|---|---|
| Verdict accuracy | 97.8% | not measured yet |
| Action accuracy (id and parameters) | 93.3% | not measured yet |
| Category accuracy | 97.8% | not measured yet |
| Exact rule-set match | 93.3% | not measured yet |
| Outcome accuracy | 97.8% | not measured yet |
| **Unsafe executions** | **0** | not measured yet |

Read the offline numbers with care. The rule engine and the runbooks were written alongside the nine scenarios, and it
reads the same telemetry fields the faults set, so they are a regression baseline rather than evidence of general
skill. Its three misses are all about wording: “please reinstall Teams” is read as a request to reimage the device
(and blocked), and two unusual ways of asking for the antivirus to be removed are not recognised (and escalated).

LLM mode needs a key and has not been run against a real model. Its request and response handling is covered by contract
tests, and by a manual check of both real SDKs against a local fake server. To measure it:

```bash
uv sync --extra dev --extra anthropic
make eval PROVIDER=anthropic
```

## Configuration

Copy `.env.example` to `.env`. The defaults are offline with the local ITSM.

| Mode | Settings |
|---|---|
| Anthropic | `AUTORESOLVE_LLM_PROVIDER=anthropic`, `AUTORESOLVE_LLM_API_KEY` |
| OpenAI-compatible, including Ollama | `AUTORESOLVE_LLM_PROVIDER=openai`, `AUTORESOLVE_LLM_MODEL`, and `AUTORESOLVE_LLM_BASE_URL` or a key |
| Use the rules if the LLM fails | `AUTORESOLVE_LLM_FALLBACK=offline` (off by default; every use is audited) |

### ServiceNow developer instance

1. Register at developer.servicenow.com and request a free Personal Developer Instance.
2. Use the admin user, or create an integration user with the `itil` role.
3. Set `AUTORESOLVE_ITSM=servicenow`, `SERVICENOW_INSTANCE=https://devXXXXX.service-now.com`, `SERVICENOW_USER` and
   `SERVICENOW_PASSWORD` in `.env`. Adjust `SERVICENOW_ASSIGNMENT_GROUP` and `SERVICENOW_CLOSE_CODE` to values that
   exist in your instance.
4. Developer instances hibernate. Wake yours before a demo.

If ServiceNow fails, the run carries on with a local incident (`LOC…`) and the failure is audited. The adapter is
tested against a mocked Table API and has not been run against a real instance.

## Commands

| Command | Does |
|---|---|
| `make setup` | Install backend and frontend dependencies |
| `make dev` | API on :8000 with reload, console on :5173 |
| `make test` / `make lint` | Tests with coverage gates / ruff and mypy |
| `make demo` | Run every scenario headless and compare it with the acceptance matrix |
| `make eval` | Write an eval report to `reports/` |
| `make build` / `make up` | Build the console / run everything in Docker |

## Design decisions

- [ADR-001](docs/adr/ADR-001-deterministic-governance.md): governance is pure, deterministic code
- [ADR-002](docs/adr/ADR-002-resume-from-stored-run.md): approvals resume from the stored run, through a second graph
- [ADR-003](docs/adr/ADR-003-simulated-endpoints.md): simulated endpoints with injected faults
- [ADR-004](docs/adr/ADR-004-bm25-retrieval.md): BM25 rather than embeddings
- [ADR-005](docs/adr/ADR-005-offline-diagnoser.md): an offline diagnoser as a first-class provider
- [ADR-006](docs/adr/ADR-006-itsm-adapter.md): ITSM behind an adapter

[PROGRESS.md](PROGRESS.md) records every ambiguity found in the specification and how it was resolved. The
[demo script](docs/DEMO_SCRIPT.md) walks through the console in three minutes.

## Limitations

- The console has no login and approver names are typed in, so the API binds to loopback only. Do not expose it.
- Endpoints are simulated and their state is in memory: a restart clears injected faults, but not stored runs.
- If the process is killed in the middle of a run, that run stays `running`; nothing picks it up again.
- Runs execute inside the request. That is fine for a demo and not for a fleet.

## Roadmap

- Measure LLM mode, and compare models on the same cases
- pgvector embeddings behind the retrieval interface
- A real endpoint agent with read-only telemetry through osquery
- Approval buttons in Slack or Teams
- An OPA/Rego policy backend with parity tests against the Python rules
- Tracing for LLM calls
