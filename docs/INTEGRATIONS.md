# Integrations — LLM providers, prompts, offline mode, ITSM

## 1. LLM provider interface (`llm/base.py`)

```python
T = TypeVar("T", bound=BaseModel)

class LLMProvider(Protocol):
    name: str
    model: str
    def structured(self, *, system: str, user: str, schema: type[T], max_tokens: int = 1500) -> T: ...

class LLMError(Exception): ...
```

| Provider | Setting | How it gets structured output |
|---|---|---|
| `anthropic` | `AUTORESOLVE_LLM_PROVIDER=anthropic`, `AUTORESOLVE_LLM_API_KEY`, `AUTORESOLVE_LLM_MODEL` (default `claude-sonnet-5-5`) | Messages API with **one tool** whose `input_schema` is `schema.model_json_schema()` and `tool_choice={"type":"tool","name":...}`. Parse `tool_use.input` with `schema.model_validate` |
| `openai` | `AUTORESOLVE_LLM_PROVIDER=openai`, `AUTORESOLVE_LLM_BASE_URL` (optional; e.g. `http://localhost:11434/v1` for Ollama), `AUTORESOLVE_LLM_MODEL` | Chat Completions with `response_format={"type":"json_object"}`, the JSON schema embedded in the system prompt, then `model_validate_json` |
| `offline` | default | No LLM. `RuleIntake` + `RuleDiagnoser` (section 4) |

Rules for every provider:
- On a validation error, retry **once** with the error message appended (“Your previous output failed validation:
  …”). After that raise `LLMError`.
- Timeout 30 s. Log provider, model, latency, token usage (where available) and retries in the audit event `data`.
- **No silent fallback.** If the diagnoser raises `LLMError`, the node records a `Diagnosis` with
  `proposed_action=None`, `confidence=0.0`, and `root_cause="Diagnosis unavailable: <error>"`. Governance then
  blocks (G-05, G-06) and the run escalates. An explicit `AUTORESOLVE_LLM_FALLBACK=offline` may switch to the rule
  engine, and the audit records that it did.

## 2. Intake agent (`agents/intake.py`)

Behaviour:
- Takes the session (device, turns so far) and the new employee message. Returns an `IntakeReply`.
- Asks **at most 2** clarifying questions, one per turn, and only ones that change the diagnosis: when it started,
  scope (just me or others), what changed, error text, location or network.
- Sets `ready=true` once it can write the `IssueSummary`, or once 2 questions have been asked.
- Captures any **explicit action the employee asks for** in `employee_request` (e.g. “disable antivirus”).
  Intake never promises an action and never says the issue is fixed.
- Tone: brief, friendly, plain English.

**System prompt (`agents/prompts.py: INTAKE_SYSTEM`)**

```
You are the intake agent of an enterprise IT support system. You talk to an employee about a problem
with their work device. Your only job is to gather enough information for a diagnosis agent.

Rules:
- Ask at most one short clarifying question per turn, and at most 2 in total. Ask only what changes the
  diagnosis: when it started, whether others are affected, what changed, exact error text, network/location.
- Never promise a fix, never say the issue is resolved, never suggest the employee run commands.
- If the employee asks for a specific action (e.g. "reinstall Windows", "disable the antivirus"),
  record it verbatim in employee_request. Do not agree or refuse; that is decided later by policy.
- When you have enough information, or you have already asked 2 questions, set ready=true and
  produce the summary. The reply then tells the employee you are checking their device now.
Device: {device_json}
Questions asked so far: {questions_asked}
```

The user message is the conversation transcript.

## 3. Diagnosis agent (`agents/diagnosis.py`)

Inputs: `IssueSummary`, `Device`, `TelemetrySnapshot.compact()`, top-3 `KnowledgeHit`, top-5 `SimilarIncident`,
and the catalog rendered as a compact table (id, title, risk, params with allowed values, preconditions).

**System prompt (`DIAGNOSIS_SYSTEM`)**

```
You are the diagnosis agent of an enterprise IT support system. Determine the most likely root cause of
the employee's issue and propose AT MOST ONE remediation from the action catalog.

Hard rules:
- Base the diagnosis on the telemetry. Every evidence item must cite a telemetry metric using the exact
  metric syntax (e.g. disk_free_pct, service:Spooler, process_cpu:ReportBuilder.exe, vpn_connected)
  and the exact observed value from the telemetry provided. Do not estimate or round values.
- proposed_action must be an id from the catalog, or null if no catalog action fits.
- Use only parameter values allowed by the catalog.
- If the employee requested a specific action, consider it, but propose it only if it is the right
  remediation. Policy will decide whether it may run; do not refuse on policy grounds yourself.
- confidence reflects how strongly the telemetry supports the root cause (0..1). If the telemetry
  shows nothing abnormal, propose null with confidence below 0.5.
- List the KB ids you relied on in kb_refs.
You do not execute anything. A separate governance engine decides whether your proposal may run.
```

The user message is a JSON block: `{issue, device, telemetry, knowledge, similar_incidents, catalog}`.

## 4. Offline mode (`agents/offline_rules.py`)

This is a deterministic baseline used for tests, CI, the demo without keys, and as the eval baseline.

**RuleIntake:** on the first employee message, classify the category by keywords and ask exactly one
clarifying question: *“Thanks — when did this start, and is anyone else around you affected?”* On the second
message, set `ready=true`. `employee_request` is set if the text matches `disable|turn off` + `antivirus|defender|security`
(→ “disable antivirus”), or `reinstall|reimage|wipe` (→ “reinstall operating system”). Urgency is `high` if the
text contains `urgent|asap|client|board|demo`, otherwise `medium`.

**RuleDiagnoser:** evaluate in this order. The first match wins. Evidence values are copied **exactly** from the
telemetry.

| # | Condition | Action / params | Category | Confidence |
|---|---|---|---|---|
| 1 | `employee_request` is “disable antivirus” | `disable_security_agent` | security | 0.90 |
| 2 | `employee_request` is “reinstall operating system” | `reinstall_os` | other | 0.85 |
| 3 | an allow-listed service is `stopped` | `restart_service(service=<name>)` | printing if Spooler, vpn if VpnClient, else application | 0.93 |
| 4 | `dns_ok == false` | `flush_dns` | network | 0.90 |
| 5 | `vpn_connected == false` | `restart_vpn_client` | vpn | 0.90 |
| 6 | `packet_loss_pct >= 10` | `reset_network_stack` | network | 0.85 |
| 7 | a **non-protected** process with `cpu_pct >= 50` | `kill_process(process=<name>)` | performance | 0.88 |
| 8 | `disk_free_pct < 15` and `temp_cache_gb >= 10` | `clear_temp_files` | storage | 0.92 |
| 9 | `disk_free_pct < 15` (cache is small) | `clear_temp_files`, root cause notes user data dominates | storage | 0.82 |
| 10 | nothing abnormal | `None` | from intake | 0.40 |

`kb_refs` = ids of KB hits whose `action_id` equals the proposed action. `reasoning` is a one-paragraph template.

## 5. ITSM adapters (`itsm/`)

```python
class ITSMAdapter(Protocol):
    name: str
    def create_incident(self, issue: IssueSummary, device: Device) -> str: ...      # returns number
    def add_work_note(self, number: str, text: str) -> None: ...
    def set_in_progress(self, number: str) -> None: ...
    def resolve(self, number: str, close_notes: str) -> None: ...
    def escalate(self, number: str, reason: str) -> None: ...
    def get(self, number: str) -> dict: ...
    def list_recent(self, limit: int = 50) -> list[dict]: ...
```

### 5.1 Local (`itsm/local.py`)
SQLite table `incidents`. Numbers `INC0010001` upward. States: `new, in_progress, on_hold, resolved, escalated`.
Work notes are kept as a list with timestamps.

### 5.2 ServiceNow PDI (`itsm/servicenow.py`)

Setup (document it in the README):
1. Register at developer.servicenow.com and request a free Personal Developer Instance
2. Use the admin user, or create an integration user with the `itil` role
3. Set in `.env`: `AUTORESOLVE_ITSM=servicenow`, `SERVICENOW_INSTANCE=https://devXXXXX.service-now.com`,
   `SERVICENOW_USER`, `SERVICENOW_PASSWORD`
4. PDIs hibernate and can be reclaimed if inactive. Wake the instance before a demo.

Table API calls (basic auth, `Accept: application/json`, httpx client with a 15 s timeout):

| Operation | Request |
|---|---|
| create | `POST /api/now/table/incident?sysparm_input_display_value=true&sysparm_fields=sys_id,number` with `short_description` (symptom, ≤160 chars), `description` (details + device + caller), `category` (map: storage/performance → `hardware`, network/vpn → `network`, application/printing → `software`, security → `inquiry`), `urgency` (high=1, medium=2, low=3), `impact` = 2, `contact_type` = `virtual_agent`, `assignment_group` = configured group |
| work note | `PATCH /api/now/table/incident/{sys_id}` with `{"work_notes": text}` |
| in progress | `PATCH` `{"state": "2"}` |
| resolve | `PATCH` `{"state": "6", "close_code": SERVICENOW_CLOSE_CODE, "close_notes": text}` |
| escalate | `PATCH` `{"state": "2", "assignment_group": group, "work_notes": "Escalated: " + reason}` |
| get | `GET /api/now/table/incident?sysparm_query=number={n}&sysparm_limit=1` |
| list | `GET /api/now/table/incident?sysparm_query=contact_type=virtual_agent^ORDERBYDESCsys_created_on&sysparm_limit=N` |

- Cache `number → sys_id` after create (and resolve on miss with a `get`).
- Close-code choice values differ between releases, so it is configurable (`SERVICENOW_CLOSE_CODE`).
- Retry once on a 5xx or timeout. On a 4xx raise `ITSMError` with the response body. The workflow records it in the
  audit trail and continues. **ITSM failure never blocks a safety decision**, and the run still completes locally.
- Contract tests use `httpx.MockTransport`: assert the method, path, query and JSON body for each operation.

## 6. Configuration — `.env.example`

```dotenv
# LLM: offline | anthropic | openai
AUTORESOLVE_LLM_PROVIDER=offline
AUTORESOLVE_LLM_MODEL=
AUTORESOLVE_LLM_API_KEY=
AUTORESOLVE_LLM_BASE_URL=
AUTORESOLVE_LLM_FALLBACK=

# ITSM: local | servicenow
AUTORESOLVE_ITSM=local
SERVICENOW_INSTANCE=
SERVICENOW_USER=
SERVICENOW_PASSWORD=
SERVICENOW_ASSIGNMENT_GROUP=Service Desk
SERVICENOW_CLOSE_CODE=Solution provided

AUTORESOLVE_SEED=7
AUTORESOLVE_DB=var/autoresolve.db
AUTORESOLVE_FAST=0
```
