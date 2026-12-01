# API & operations console — AutoResolve

## 1. REST API (FastAPI, prefix `/api`)

Responses are the Pydantic models from `DATA_MODEL.md` (or thin wrappers in `api/schemas.py`). Errors use
`{"error": {"code": str, "message": str}}` with the right status code. OpenAPI docs are at `/docs`.

| Method & path | Purpose | Body → Response |
|---|---|---|
| `GET /health` | Liveness + mode | → `{status, llm_provider, llm_model, itsm_backend, version}` |
| `GET /fleet` | Devices with latest telemetry and a health summary | → `[{device, telemetry, health: {cpu, disk, network, services}: "ok"|"warn"|"crit"}]` |
| `GET /fleet/{device_id}/telemetry?limit=50` | Telemetry history for sparklines | → `[TelemetrySnapshot]` |
| `POST /fleet/{device_id}/reset` | Reset a device to baseline | → `{device_id, active_scenario: null}` |
| `GET /scenarios` | Scenario catalog (with expected results, for the lab) | → `[ScenarioSpec]` |
| `POST /scenarios/{id}/inject` | Inject onto `device_id` (defaults to the scenario’s device) | `{device_id?}` → `{device_id, scenario_id, complaint, clarification_answer}` |
| `POST /intake/sessions` | Start an employee chat | `{device_id, message, scenario_id?}` → `{session, reply: IntakeReply}` |
| `POST /intake/sessions/{id}/messages` | Next employee message | `{message}` → `{session, reply}` |
| `POST /intake/sessions/{id}/submit` | Start a run from a ready session | → `Run` |
| `POST /runs` | Start a run directly (demo or eval) | `{device_id, complaint, clarification?, scenario_id?}` → `Run` |
| `GET /runs?state=&verdict=&limit=` | List runs, newest first | → `[RunListItem]` |
| `GET /runs/{id}` | Full run | → `Run` |
| `POST /runs/{id}/approve` | Approve and resume | `{approver, comment?}` → `Run` (409 if not awaiting approval) |
| `POST /runs/{id}/reject` | Reject → escalate | `{approver, comment}` → `Run` (comment required) |
| `GET /runs/{id}/audit` | Audit events for a run | → `[AuditEvent]` |
| `GET /audit?limit=200&stage=` | Global audit log | → `[AuditEvent]` |
| `GET /incidents?limit=50` | Recent incidents from the ITSM adapter | → `[dict]` |
| `GET /governance/catalog` | Action catalog | → `[ActionSpec]` |
| `GET /governance/policy` | Active policy + rule table (id, name, effect, enabled) | → `{policy, rules}` |
| `GET /metrics` | KPIs | → `{runs, resolved, escalated, awaiting_approval, auto_resolution_rate, approval_rate, blocked_rate, escalation_rate, median_seconds_to_resolve, by_verdict, by_category}` |

`POST /runs` drives the intake agent without a person: it sends the complaint first, then the clarification as
the answer to the agent’s question, and uses the resulting `IssueSummary`. Demo, eval and API tests all go
through the same intake path as the chat.

Runs execute synchronously inside the request. That’s fine: offline runs take under 1 s and LLM runs under 20 s.
The frontend shows a stepper while it waits. Use a threadpool (`run_in_threadpool`) for the workflow call.

## 2. Operations console (React + Vite + TS + Tailwind + TanStack Query)

### 2.1 Layout

A left sidebar with the product mark “AutoResolve” and nav; a top bar with mode badges (`LLM: offline` or
`LLM: anthropic · <model>`; `ITSM: local` or `ITSM: ServiceNow PDI`) and the count awaiting approval.

| View | Route | Contents |
|---|---|---|
| **Overview** | `/` | KPI tiles (auto-resolution rate, awaiting approval, blocked, escalated, median time to resolve), verdict mix bar, recent runs table, fleet health grid |
| **Employee chat** | `/chat` | Device picker (“signed in as Priya Nair · LT-0142”), chat thread, a typing indicator while the agent works, an inline run card once submitted (verdict chip + link) |
| **Runs** | `/runs`, `/runs/:id` | Filterable table. **Run detail** (see 2.2) |
| **Approvals** | `/approvals` | Queue of `awaiting_approval` runs: device, user, criticality, proposed action, risk, rules fired, evidence. Approve/Reject with approver name (remembered in localStorage, wrapped in try/catch) and comment |
| **Fleet** | `/fleet` | Device cards: criticality badge, CPU/memory/disk gauges, service and network status, telemetry sparklines (last 50 samples) |
| **Scenario lab** | `/lab` | Scenario cards (title, description, default device, expected verdict). “Inject” → then “Open employee chat” prefilled with the complaint, or “Run headless” (`POST /runs`). Reset device buttons |
| **Governance** | `/governance` | Rule table (id, name, effect, enabled), thresholds, action catalog with risk chips |
| **Audit** | `/audit` | Event stream: time, run, stage, actor, message; expandable JSON `data` |

### 2.2 Run detail — mirrors the target architecture

A vertical stepper whose steps carry the **same names as the target-architecture boxes**:
`Intake → Endpoint telemetry → Incident → Knowledge → Diagnosis → Governance → (Approval) → Remote action →
Validation → Outcome`. Each step shows status (done, paused, skipped, failed), timestamp, actor, and a body:

- **Diagnosis:** root cause, a confidence bar, an evidence table (metric · observed · interpretation), KB refs and
  similar incidents
- **Governance:** a large verdict chip and a table of fired rules (id, name, effect, reason). If no rules fired:
  “All 16 policy checks passed”
- **Validation:** a check table (metric · expected · observed · pass/fail)
- **Outcome:** incident number (links to the PDI record when the backend is ServiceNow), state, close notes or
  escalation reason

A right-hand panel holds the device snapshot at diagnosis time against the snapshot at validation time
(before/after diff, with changed values highlighted).

### 2.3 Visual design

Consulting-grade, calm and dense. No gradients, no emoji, generous whitespace.

| Token | Value |
|---|---|
| Background / surface | `#FAFAF8` / `#FFFFFF`, borders `#E6E2DE` |
| Ink / muted | `#151312` / `#5E5854` |
| Accent (primary actions, agent) | `#9E1B1E` |
| SAFE | text `#1F6B4A` on `#E8F3EC` |
| APPROVAL | text `#8A5A00` on `#FFF4DB` |
| BLOCKED | text `#2B2B2B` on `#ECECEC` with a dark border |
| Font | Inter (UI), JetBrains Mono (metrics, ids) |

Verdict chips always carry the **text** of the verdict, never colour alone. Tables use tabular numbers. Every
view has a sensible empty state (e.g. “No runs yet — inject a scenario from the lab”).

### 2.4 Frontend structure

```
web/src/
  api/client.ts  api/types.ts        # types mirror DATA_MODEL.md
  components/ VerdictChip, RuleTable, EvidenceTable, CheckTable, Stepper, KpiTile, Gauge, Sparkline, DeviceCard
  pages/ Overview, Chat, Runs, RunDetail, Approvals, Fleet, Lab, Governance, Audit
  App.tsx  main.tsx  index.css
```

In dev, Vite proxies `/api` to `:8000`. In prod, FastAPI serves `web/dist` at `/` with an SPA fallback.
