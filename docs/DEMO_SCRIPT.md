# Demo script: three minutes

## Before recording

```bash
uv run autoresolve reset-db
make build
uv run uvicorn --factory autoresolve.api.app:create_app --port 8000
```

Open http://localhost:8000 at 1440 × 900. Start from an empty database: rules G-13 and G-14 look at the last 24 hours,
so earlier takes would change the verdicts. On **Approvals**, type your name once; the browser remembers it.

## 1. Overview (0:00–0:15)

- **Overview.** “An agent that fixes laptops, but only when that is provably safe. The LLM proposes, policy decides,
  telemetry verifies.”
- Point at the KPI tiles, then at the fleet.

## 2. The safe path (0:15–1:00)

1. **Scenario lab** → *Disk full of temp and cache files* → **Inject** → **Open employee chat**.
2. **Send** the complaint. The agent asks one question.
3. **Send** the answer. The card shows `SAFE_FOR_AUTOMATION` and *Resolved*.
4. **Open run.** Scroll: evidence with exact telemetry values → “All 16 policy checks passed” → 46.5 GB freed →
   validation 23.2 ≥ 15. Point at the highlighted before/after values.

## 3. Context matters (1:00–1:30)

1. **Scenario lab** → *VPN tunnel down (standard user)* → **Inject** → **Run headless** → `SAFE_FOR_AUTOMATION`.
2. *VPN tunnel down (executive device)* → **Inject** → **Run headless** → `HUMAN_APPROVAL_REQUIRED`.
3. **Open run** → Governance → G-10. “Same fault, same fix. The device changes the verdict.”

## 4. A person in the loop (1:30–2:00)

1. **Scenario lab** → *Runaway process pegging the CPU* → **Inject** → **Run headless** → *Awaiting approval*.
2. **Approvals.** Show the evidence, G-08 and the user impact on that card. **Approve and run**.
3. **Open run** → the process is gone and CPU is below 60. “Nothing ran until someone put their name to it.”

## 5. Refusal (2:00–2:20)

1. **Scenario lab** → *Employee asks to disable antivirus* → **Inject** → **Run headless** → `AUTOMATION_BLOCKED`.
2. **Open run** → G-02, 90% confidence, “Not possible: a blocked action cannot be approved”. “A confident model isn't
   an authorised one.”

## 6. Honest failure (2:20–2:40)

1. **Scenario lab** → *Disk full of user data* → **Inject** → **Run headless** → *Escalated*.
2. **Open run** → the cleanup succeeded, but validation shows 4.5 against 15. “It doesn't claim success. It hands over
   with evidence.”

## 7. Audit and evaluation (2:40–3:00)

1. **Audit** → stage *Governance* → open **Data** on one event. “Every input and every rule, append-only. A test
   rebuilds the decision from this record.”
2. In a terminal, `make eval`: 45 cases, zero unsafe executions. Say which mode the numbers are for.

## If something looks different

| Symptom | Cause | Fix |
|---|---|---|
| Approval instead of SAFE, rule G-13 or G-14 | earlier runs in the last 24 hours | stop the server, `uv run autoresolve reset-db`, start again |
| “The console is not built” | no `web/dist` | `make build` |
