# CLAUDE.md — AutoResolve

## What this project is

**AutoResolve** is a governed, agentic IT support system and a serious portfolio project. An employee reports an
IT issue in chat. The agent gathers clarifying details, reads live endpoint telemetry, opens an incident,
diagnoses the root cause using telemetry, runbooks and past incidents, and proposes **one** remediation from a
fixed catalog. A **deterministic governance engine** then decides whether the fix is safe to automate, needs a
person’s approval, or is blocked. Approved fixes run on the endpoint, fresh telemetry confirms recovery, and the
incident is resolved or escalated. Every step is written to an audit trail.

It reproduces an enterprise target architecture (Nexthink Spark + Nexthink Remote Actions + ServiceNow AI
governance; see `docs/assets/target-architecture.png`) **without any vendor access**. Endpoints are simulated
and faults are injected as **scenarios** (no VMs). ServiceNow is optional through a free Personal Developer
Instance; a local ITSM store is the default.

The core story for reviewers is this: **the LLM proposes, policy decides, telemetry verifies.**

## Read these before writing code

| Order | File | Why |
|---|---|---|
| 1 | `docs/PRD.md` | Goals, scope, non-goals, success metrics |
| 2 | `docs/ARCHITECTURE.md` | Components, data flow, workflow graph, repo layout |
| 3 | `docs/DATA_MODEL.md` | The typed contracts every stage exchanges |
| 4 | `docs/GOVERNANCE.md` | Action catalog, policy rules, evaluation semantics |
| 5 | `docs/SCENARIOS.md` | Endpoint simulator and the fault scenarios (also the acceptance matrix) |
| 6 | `docs/INTEGRATIONS.md` | LLM providers, prompts, offline mode, ServiceNow PDI adapter |
| 7 | `docs/API_AND_UI.md` | REST API and the operations console |
| 8 | `docs/TESTING.md` | Test strategy and the eval harness |
| 9 | `docs/BUILD_PLAN.md` | Phases, tasks, acceptance criteria. **Work strictly in this order.** |

If two docs disagree, `GOVERNANCE.md` and `SCENARIOS.md` win on behaviour and `ARCHITECTURE.md` wins on
structure. Raise the conflict in your phase summary; don’t resolve it silently.

## Fixed stack (don’t swap without asking)

- **Backend:** Python 3.11+, FastAPI, Pydantic v2, LangGraph (workflow orchestration), SQLite via the stdlib
  `sqlite3` module with a thin repository layer, PyYAML, httpx, rank-bm25
- **LLM:** a provider interface with three implementations: `anthropic` (default for LLM mode), `openai`
  (any OpenAI-compatible endpoint, including Ollama), and `offline` (a deterministic rule engine, needs no API key)
- **ITSM:** an adapter interface with `local` (SQLite, default) and `servicenow` (PDI Table API)
- **Frontend:** React 18, Vite, TypeScript, Tailwind CSS, TanStack Query. Built into `web/dist` and served by FastAPI
- **Tooling:** uv (or pip) with `pyproject.toml`, ruff (lint and format), mypy (strict on `src/autoresolve/governance`
  and `models.py`), pytest, a Makefile, Docker plus docker-compose, and GitHub Actions CI

## Commands (create them in Phase 0, then keep them working)

```bash
make setup      # install backend + frontend deps
make dev        # API on :8000 with reload + Vite dev server on :5173
make test       # pytest (must pass offline, no network, no API keys)
make lint       # ruff check + ruff format --check + mypy
make demo       # headless run of every scenario, prints a results table
make eval       # eval harness -> reports/eval-<timestamp>.md
make build      # build frontend into web/dist
make up         # docker compose up
```

## Non-negotiable engineering rules

1. **The LLM never executes anything.** It returns a typed `Diagnosis`. Only the executor, after a governance
   verdict of SAFE (or HUMAN_APPROVAL plus a recorded approval), may call the endpoint agent.
2. **Allow-list only.** The endpoint agent runs action IDs from `config/actions.yaml`, with parameters
   validated against that file. No free-text commands anywhere in the system.
3. **Governance is pure and deterministic.** `governance/` holds pure functions with no I/O and no LLM calls.
   Every rule has its own unit test. Never weaken a rule or a threshold to make a test or the demo pass.
4. **Grounding:** an action’s `preconditions` must hold in live telemetry, or governance blocks it.
5. **Offline mode always works.** `make test`, `make demo` and the console must run end to end with
   `AUTORESOLVE_LLM_PROVIDER=offline` and no network. Tests never call real LLMs or ServiceNow; use fakes and
   `httpx.MockTransport`.
6. **Determinism:** the simulator uses a seeded RNG (`AUTORESOLVE_SEED`). The same seed gives the same telemetry.
7. **Typed boundaries:** every stage takes and returns the models in `DATA_MODEL.md`. No loose dicts between stages.
8. **Audit everything:** every workflow node writes an `AuditEvent` (stage, actor, message, data). Human
   approvals record approver, decision, comment and timestamp.
9. **Config over code:** catalog, policies, fleet and scenarios live in `config/*.yaml`. Secrets live only in
   `.env` (commit `.env.example`, never `.env`).
10. **No vendor impersonation:** the UI and docs use neutral names (“Endpoint agent”, “Governance engine”).
    The README may say the design is *modelled on* a Nexthink + ServiceNow target architecture.

## How to work

- Follow `docs/BUILD_PLAN.md` one phase at a time. Start each phase in plan mode: list the files you’ll create
  and the tests that prove the acceptance criteria, then implement.
- Write tests alongside code. A phase is done only when its acceptance criteria pass **and** `make lint test`
  is green.
- At the end of each phase:
  1. Run `make lint test`, plus `make demo` once Phase 7 exists
  2. Update `PROGRESS.md` (what’s done, deviations, open questions)
  3. Commit with a conventional commit message (`feat(governance): ...`)
  4. Stop, summarise in five lines or fewer, and wait for “continue”
- Keep functions small, name things after the domain (verdict, runbook, precondition), and write docstrings
  that say *why*.
- If something in the docs is ambiguous, choose the option most faithful to the governance principles, note it
  in `PROGRESS.md` under “Decisions”, and carry on.

## Definition of done (whole project)

- All 9 scenarios in `SCENARIOS.md` produce the expected diagnosis action, verdict and outcome in offline mode
  (100%), checked by tests and `make demo`
- Approval flow works end to end from the console (approve and reject)
- ServiceNow adapter passes mocked contract tests; README documents the PDI setup
- Eval harness produces a markdown report; LLM mode is measured, not assumed
- README has: a one-paragraph pitch, architecture diagram (mermaid), a target-to-build mapping table,
  governance rules table, quickstart in under 5 commands, screenshots placeholder, design decisions, roadmap
- CI green on push
