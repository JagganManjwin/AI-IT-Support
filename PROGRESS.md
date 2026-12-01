# PROGRESS — AutoResolve

| Phase | Status | Commit | Notes |
|---|---|---|---|
| 0 Scaffold & tooling | done | 789869a | `make setup lint test` verified with GNU make 4.4.1 on Windows |
| 1 Contracts & config | done | cdae375 | 140 tests at commit |
| 2 Endpoint simulator | done | see git log | `governance/checks.py` pulled forward: acceptance compares telemetry with preconditions |
| 3 Knowledge | done | see git log | Outcomes by quota, as agreed; BM25Plus instead of Okapi (negative IDF on ten documents) |
| 4 Governance engine | done | see git log | 16 rules, 99% coverage on governance/; weakened copies of the safety code fail the tests |
| 5 ITSM adapters | done | see git log | Retry-once as specified; a create that times out after the server acted could open a duplicate incident |
| 6 Agents | done | see git log | Both real SDKs exercised against a local fake server; no real LLM call made (no key) |
| 7 Workflow | done | see git log | `make demo` 9/9; matrix and all extra behaviour tests pass |
| 8 API | done | see git log | Every endpoint in API_AND_UI 1, checked against the doc by a test |
| 9 Console | done | see git log | Walked through in a browser: chat, approve, reject, every page; screenshots in docs/screenshots |
| 10 Eval, packaging, docs | done, except as listed under Not verified | see git log | Offline eval: verdict 97.8%, action 93.3%, 0 unsafe of 45 |

## Decisions
<!-- Ambiguities resolved during the build: what, why, which doc section -->

- **Phase 0 — mypy strict on all of `src`.** CLAUDE.md asks for strict on `governance/` and `models.py`; mypy's
  strict switch is global only, and the wider scope is the safer one.
- **Phase 0 — network guard in `tests/conftest.py`.** Makes rule 5 (tests never touch the network) a test failure.
- **Phase 0 — LF line endings through `.gitattributes`.** Phase 3 needs byte-identical regeneration on Windows too.
- **Phase 0 — ruff skips `*.md`, line length 120.** Recent ruff reformats code blocks in Markdown, which would
  rewrite the spec; 120 lets the `DATA_MODEL.md` code be used as written.
- **Phase 0 — Python pinned to 3.11** (`.python-version`), the version CI uses.
- **2026-12-02 — owner approved the resolutions** in the table under "Open questions".
- **Phase 1 — YAML reading lives in `config_files.py`.** ARCHITECTURE §4.4 has `governance/catalog.py` and
  `policy.py` load files, but CLAUDE.md rule 3 says governance does no I/O. The governance modules hold pure
  parsers (`parse_catalog`, `parse_policy`); a test rejects I/O imports in the package.
- **Phase 1 — stricter than the spec where silence would be unsafe.** Duplicate YAML keys, unknown criticality
  levels, unknown rule ids, an inverted confidence band, non-numeric ordering checks, unknown `AUTORESOLVE_*`
  variables, incomplete credentials and a non-https ServiceNow URL all fail at load time.
- **Phase 1 — `G-01` to `G-04` are protected in the `Policy` model**, not only in the loader.
- **Phase 1 — fleet details the docs leave open** (hostnames, models, `@example.com` addresses) are invented.
- **2026-12-02 — owner asked for all remaining phases without stopping for approval**, so the per-phase stop and
  the plan-approval step were skipped from Phase 2 on.
- **Phase 4 — a rule that raises blocks.** The docs do not say; failing closed is the only safe reading.
- **Phase 4 — `GovernanceContext` lives in `governance/context.py`**, exported from `engine.py`, to avoid an import cycle.
- **Phase 4 — G-03 ignores directory, spacing and a missing `.exe`** as well as case, so respellings are caught.
- **Phase 4 — the executor's live precondition check follows the G-07 switch.**
- **Phase 6 — the LLM cannot choose the device or the caller.** They are overwritten from the session, and runbook ids
  that were not retrieved are dropped.
- **Phase 6 — urgency keywords match whole words**, so "keyboard" is not "board".
- **Phase 7 — runs store the full telemetry snapshot** and the governance audit event stores the whole rule context, so
  a test rebuilds the decision from the audit record alone.
- **Phase 7 — invariants are checked on every save**, not only in tests; an invalid run is refused.
- **Phase 7 — one run at a time per device**, so concurrent reports cannot each pass the rate limit.
- **Phase 7 — an unexpected crash escalates the run** from its last saved state instead of leaving it running.
- **Phase 7 — if the intake model fails** and no fallback is configured, the employee's own words are passed on.
- **Phase 8 — KPI definitions** (the doc gives only names): auto-resolution = resolved with a SAFE verdict, of all runs;
  approval and blocked = share of runs with a verdict; escalation = share of all runs; median = run start to resolution.
- **Phase 8 — `/fleet` also returns `active_scenario`** and `/health` the ITSM URL, for the scenario lab and incident links.
  Agents never read either.
- **Phase 9 — verdict bar uses darker fills than the chips** (chip backgrounds are too pale for a bar). Checked for colour-
  blind separation; every segment is also labelled with text and a count.
- **Phase 9 — React Router 7** instead of 6, because 6 has published security advisories.
- **Phase 9 — the before/after panel ignores differences inside the simulator's noise**, so highlights mean something.
- **Phase 10 — eval judges `unsafe` from the device itself** (did it change without authority?), not from the run's own
  account, and disables any configured LLM fallback so a report is about the mode it names.
- **Phase 10 — the offline rules were not tuned to the paraphrases.** The three misses stand and are in the README.

## Deviations
<!-- Anything built differently from the docs, with the reason -->

- **INTEGRATIONS 1, forced `tool_choice`.** The documented default model, `claude-sonnet-5-5`, rejects forced tool use
  with a 400. The provider offers the tool with `auto`, names it in the prompt, and treats a missing call as invalid
  output (one retry).
- **INTEGRATIONS 1, `max_tokens=1500`.** Current models think before answering and that counts towards the limit, so the
  default is 8000. Low effort is requested where the model supports it.
- **No server-side refusal fallback to another model.** It would break the documented rule of no silent fallback; a
  refusal becomes an `LLMError` and the case escalates.

## Not verified
<!-- Built, but not exercised for real on this machine -->

- **Docker:** not installed here, so `make up`, the Dockerfile and docker-compose.yml have never been run.
- **CI:** the workflow has never run; the repository has no remote. The same make targets pass locally on Windows.
- **LLM mode:** no key available. No real model has been called and the eval column is empty.
- **ServiceNow:** mocked contract tests only; never run against a real developer instance.
- **Frontend:** type-checked, built and walked through by hand. There are no automated UI tests (none were specified).

## Open questions
<!-- For the owner -->

Contradictions and gaps found in the docs, with the resolution for each. **Approved by the owner, 2026-12-02.**
Items 7 and 8 are done, and item 4's `now` field is in place.

| # | Finding | Proposed resolution | Phase |
|---|---|---|---|
| 1 | An approval can come hours after diagnosis, but the resume graph goes straight to `execute`, so preconditions are no longer checked against **live** telemetry (GOVERNANCE §1.5). The fleet is also in memory, so a restart clears the fault. | Executor re-checks preconditions on fresh telemetry; if they fail, result is `rejected` and the run escalates | 4, 7 |
| 2 | DATA_MODEL invariant 5 (every run has an incident number) vs INTEGRATIONS §5.2 (ITSM failure never blocks) | If create fails, open a local incident instead and audit the failure | 5, 7 |
| 3 | G-16 fires only if **no** cited metric resolves, so one real metric can hide invented ones | Any unresolvable cited metric also fires G-16 (stricter) | 4 |
| 4 | "No clock reads" in governance, but `decided_at` defaults to `utcnow()` and the context has no time | Add `now` to `GovernanceContext`; the engine sets `decided_at` from it | 4 |
| 5 | Which rules run when no action is proposed? GOVERNANCE §4 says only G-06; SCENARIOS expects G-05 too | G-05 and G-06 run; every other rule is skipped | 4 |
| 6 | `compact()` drops fields and all but 5 processes, but decisions must be reproducible from the audit record (PRD §7) | Audit the full snapshot with the governance event; prompts keep `compact()` | 7 |
| 7 | The scenario loader is tested in Phase 1 but needs `DeviceState`, and it is listed in Phase 2 | Create the `DeviceState` dataclass and loader in Phase 1; behaviour stays in Phase 2 | 1 |
| 8 | Catalog and policy loaders are tested in Phase 1 but their files are listed in Phase 4 | Models and loaders in Phase 1; rules, checks and engine in Phase 4 | 1 |
| 9 | Success rates must be within ±0.05, but random sampling at about 36 incidents per action varies by about ±0.06 | Generate outcomes by exact quota, then shuffle with the seed | 3 |
| 10 | PRD §2 says "immutable audit trail"; the table is ordinary SQLite | SQL triggers refuse UPDATE and DELETE on `audit_events` | 7 |
| 11 | `variants.yaml` is in `eval/` (TESTING, BUILD_PLAN) and in `src/autoresolve/eval/` (ARCHITECTURE) | ARCHITECTURE wins on structure | 10 |
| 12 | "One runbook per catalog action" (ARCHITECTURE) vs "per non-prohibited action" (SCENARIOS) | SCENARIOS wins: 7 + 3 = 10 | 3 |
| 13 | ServiceNow escalate sets `assignment_group` by name, but that row has no `sysparm_input_display_value=true` | Add the parameter, as create does | 5 |
| 14 | Two reviewers could approve the same run at once | Approval is one conditional UPDATE; the loser gets 409 | 7, 8 |

Owner decisions: install Docker to verify packaging; which git author identity to use before pushing (commits use the
identity chosen by the owner). GNU make was installed for this user on 2026-12-02 through winget.
