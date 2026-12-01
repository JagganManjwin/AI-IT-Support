# Build plan — AutoResolve

Work through the phases in order. Each phase ends with: `make lint test` green → `PROGRESS.md` updated →
conventional commit → a summary of five lines or fewer → **stop and wait for “continue”.**

| Phase | Name | Output |
|---|---|---|
| 0 | Scaffold & tooling | Repo skeleton, tooling, CI, Makefile |
| 1 | Contracts & config | Models, settings, YAML loaders |
| 2 | Endpoint simulator | Fleet, telemetry, endpoint agent, scenarios |
| 3 | Knowledge | Runbooks, synthetic history, retrieval |
| 4 | Governance engine | 16 rules, engine, executor guard |
| 5 | ITSM adapters | Local + ServiceNow PDI |
| 6 | Agents | Offline intake/diagnosis, LLM providers + prompts |
| 7 | Workflow | LangGraph graphs, persistence, audit, CLI demo |
| 8 | API | FastAPI routes + tests |
| 9 | Console | React operations console |
| 10 | Eval, packaging, docs | Eval harness, Docker, README, ADRs, demo script |

---

## Phase 0 — Scaffold & tooling

Tasks
- `pyproject.toml` (deps from `CLAUDE.md`; optional extras `anthropic`, `openai`, `dev`), `src/autoresolve/__init__.py`
- `Makefile` with every target in `CLAUDE.md` (later-phase targets may print “not yet implemented”)
- ruff + mypy config, `.gitignore` (`var/`, `.env`, `reports/`, `web/node_modules`, `web/dist`), `.env.example`
  (from `INTEGRATIONS.md §6`), `PROGRESS.md` with sections Done / Decisions / Deviations / Open questions
- `.github/workflows/ci.yml` (from `TESTING.md §4`, with the frontend steps guarded until Phase 9)
- One smoke test

Acceptance: `make setup lint test` passes on a clean clone.

## Phase 1 — Contracts & config

Tasks
- `models.py` exactly as `DATA_MODEL.md §1`; supporting types from §2 in their modules
- `settings.py` (env + `.env`)
- `config/actions.yaml`, `config/policies.yaml` (from `GOVERNANCE.md`), `config/fleet.yaml` (6 devices: LT-0142
  Priya Nair Finance standard; LT-0217 Arjun Mehta Sales standard; LT-0388 Sara Al-Qahtani Engineering standard;
  LT-0001 Daniel Brooks Executive Office **executive**; WS-TRD-07 Trading Desk 7 Treasury **critical**;
  LT-0455 Meera Iyer HR standard; all Windows 11), `config/scenarios.yaml` (from `SCENARIOS.md §2`)
- Loaders with validation: unknown keys fail loudly; G-01 to G-04 can’t be disabled

Acceptance: loader tests (valid files load; a malformed catalog, an unknown fault key or disabling G-02 raise
clear errors).

## Phase 2 — Endpoint simulator

Tasks
- `endpoint/simulator.py` (`DeviceState`, `Fleet.inject/reset/get`), `endpoint/telemetry.py` (derivation table),
  `endpoint/agent.py` (handlers, `ActionNotAllowed`), `endpoint/scenarios.py` (loader)
- `store/db.py` (schema + migrations-by-version) and `store/telemetry_repo.py`

Acceptance: per scenario, injected telemetry crosses the intended precondition; each handler restores the
success check (except `disk_user_data`, which stays below 15%); a healthy device crosses no threshold over
1,000 jittered samples; the same seed gives the same telemetry.

## Phase 3 — Knowledge

Tasks
- 10 runbooks in `data/kb/` (`SCENARIOS.md §4`), each real-sounding and specific (150–300 words)
- `scripts/generate_history.py` → `data/history/incidents.jsonl` (`SCENARIOS.md §5`)
- `knowledge/kb.py`, `knowledge/history.py` (BM25 search + `success_rate`)

Acceptance: for each scenario complaint, the expected runbook is in the top 3; success rates are within ±0.05 of
the configured rates; regeneration is byte-identical.

## Phase 4 — Governance engine (the centrepiece; take care)

Tasks
- `governance/catalog.py`, `policy.py`, `checks.py`, `rules.py` (G-01…G-16), `engine.py`
- `execution/executor.py` guard (`GovernanceViolation`) and `execution/validator.py`

Acceptance: every test in `GOVERNANCE.md §7`; `governance/` coverage ≥ 95%; mypy strict passes on `governance/`.

## Phase 5 — ITSM adapters

Tasks
- `itsm/base.py`, `itsm/local.py`, `itsm/servicenow.py` (`INTEGRATIONS.md §5`)

Acceptance: local CRUD tests; ServiceNow contract tests for every operation, including retry-once on 5xx and
`ITSMError` on 4xx.

## Phase 6 — Agents

Tasks
- `agents/offline_rules.py` (RuleIntake, RuleDiagnoser per `INTEGRATIONS.md §4`)
- `llm/base.py`, `llm/anthropic_provider.py`, `llm/openai_provider.py`; `agents/prompts.py`;
  `agents/intake.py`, `agents/diagnosis.py` (LLM implementations)

Acceptance: the offline diagnoser gives the expected action, params and category for all 9 scenarios, with evidence
values equal to the telemetry; provider contract tests with faked SDK clients; an LLM failure path test.
**Optional manual check:** with a real key, `python -m autoresolve.cli diagnose --scenario runaway_process`
prints a valid `Diagnosis`.

## Phase 7 — Workflow, persistence, audit, CLI demo

Tasks
- `workflow/state.py`, `nodes.py`, `graph.py` (main + resume graphs; `ARCHITECTURE.md §3`)
- `store/runs_repo.py`, `audit_repo.py`, `sessions_repo.py`; `services.py` (`build_services`)
- `cli.py`: `autoresolve demo [--approve-all] [--scenario ID]`, `autoresolve diagnose --scenario ID`,
  `autoresolve reset-db`
- `demo.py`: runs every scenario in matrix order and prints a table (scenario · device · action · verdict ·
  rules · outcome · ms) plus a pass/fail line against the expectations

Acceptance: the full acceptance matrix and all extra behaviour tests in `SCENARIOS.md §3` pass; the invariants
hold; `make demo` prints 9/9 passing.

## Phase 8 — API

Tasks
- `api/app.py` (CORS for :5173, error handler, static SPA mount), the routes in `API_AND_UI.md §1`,
  `api/schemas.py`

Acceptance: `TestClient` flows: inject → intake (2 turns) → submit → SAFE resolved; an approval flow; a rejection
flow; 409 on approving a run that isn’t pending; `/metrics` numbers match the runs in the DB.

## Phase 9 — Operations console

Tasks
- Scaffold `web/` (Vite React TS, Tailwind, TanStack Query, React Router)
- Every view in `API_AND_UI.md §2`, design tokens from §2.3, Run detail stepper mirroring the architecture
- `make build` outputs `web/dist`, served by FastAPI

Acceptance: `npm run build` and `tsc --noEmit` clean. Manually walk through the demo storyline in `PRD.md §9`
in the browser; take screenshots into `docs/screenshots/` (overview, chat, run detail SAFE, approval queue, run
detail BLOCKED, governance).

## Phase 10 — Eval, packaging, docs

Tasks
- Eval harness + `eval/variants.yaml` (`TESTING.md §3`); run it offline, and with an LLM if a key is present
- `Dockerfile` (multi-stage: node build → python slim), `docker-compose.yml` (one service, volume for `var/`)
- `README.md` (contents list in `CLAUDE.md` → Definition of done), ADR-001…006 in `docs/adr/`
- `docs/DEMO_SCRIPT.md`: the 3-minute video script with click-by-click steps

Acceptance: the Definition of done in `CLAUDE.md` is fully met; `docker compose up` serves the console on :8000.

---

## Stretch (only after Phase 10, and only if asked)

- Swap BM25 for pgvector embeddings behind the same interface
- Real endpoint agent for the developer’s own machine running **read-only** telemetry via osquery
- Slack or Teams approval buttons
- OPA/Rego policy backend running alongside the Python rules, with parity tests
- Langfuse tracing for LLM calls
