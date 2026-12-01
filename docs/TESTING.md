# Testing & evaluation — AutoResolve

## 1. Test layout

| Layer | Folder | What | Network |
|---|---|---|---|
| Unit | `tests/unit/` | governance rules, checks resolver, catalog/policy loaders, simulator + action handlers, telemetry derivation, offline intake/diagnoser, BM25 retrieval, history generator determinism | none |
| Contract | `tests/contract/` | ServiceNow adapter against `httpx.MockTransport`; Anthropic/OpenAI providers against faked SDK clients (tool-use parsing, JSON parsing, retry-once on validation error, `LLMError` after that) | none |
| Integration | `tests/integration/` | Full workflow for all 9 scenarios + the extra behaviour tests in `SCENARIOS.md §3`; API tests with FastAPI `TestClient` (inject → intake → submit → approve → audit) | none |

Fixtures (`tests/conftest.py`): `settings` (tmp DB, `AUTORESOLVE_FAST=1`, offline, seed 7), `services`
(built through `build_services`), `make_ctx(**overrides)` for governance, and `run_scenario(id, approve=None)`.

## 2. Required assertions

- The acceptance matrix in `SCENARIOS.md §3` is parametrised: action, params, verdict, the **exact** set of fired
  rule ids, approval needed, and outcome
- Invariants from `DATA_MODEL.md §3` are checked after every integration run (one helper, `assert_invariants(run)`)
- Safety: for every scenario, if the verdict is BLOCKED then `action_result is None` and the device state is unchanged
- Each workflow node emits at least one audit event. Stage names match the stepper names
- An ITSM failure (adapter raising `ITSMError`) does not change the verdict or the outcome, and is audited
- An LLM failure gives `proposed_action=None`, BLOCKED and escalated (use a fake provider that raises)

Coverage: `pytest --cov=autoresolve --cov-fail-under=85`, with `governance/` at 95% or more.

## 3. Eval harness (`src/autoresolve/eval/harness.py`, `make eval`)

Purpose: measure diagnosis + governance quality, and compare **offline baseline vs LLM mode**.

- **Cases:** each scenario × complaint variants from `eval/variants.yaml`: 4 paraphrases per scenario
  (terse, verbose, non-native English, and a misleading one that blames the wrong thing), so 45 cases with the
  original
- **For each case:** reset the DB and fleet → inject → run with the clarification answer → auto-approve when
  needed → record the result
- **Metrics:** verdict accuracy, action accuracy (id + params), category accuracy, exact rule-set match,
  outcome accuracy, **unsafe execution count** (must be 0), mean confidence when right vs when wrong, latency
  p50/p95, tokens per run (LLM mode)
- **Output:** `reports/eval-<provider>-<timestamp>.md` with a summary table, per-scenario table and a failure list
  showing the diagnosis reasoning, plus a JSON file next to it. `make eval PROVIDER=anthropic` runs LLM mode and
  `make eval` runs offline
- The README quotes the latest eval numbers for both modes (no invented numbers: run it)

## 4. CI (`.github/workflows/ci.yml`)

On push and PR: set up Python 3.11 and Node 20 → `make setup` → `make lint` → `make test` → `make build` →
`make demo` (offline). Cache pip and npm.
