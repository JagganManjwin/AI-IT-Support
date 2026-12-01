---
description: Add a new fault scenario end to end
argument-hint: <scenario idea in plain words>
---

Add a new scenario for: $ARGUMENTS

1. Propose: id, title, device, faults (only existing `DeviceState` fields, or explain the new field needed),
   complaint, clarification answer, expected category / action / params / verdict / rules / outcome. Explain
   which governance rules make that verdict right. Wait for approval.
2. If a new action is needed, add it to `config/actions.yaml` with risk, params, preconditions and success
   checks, plus an endpoint handler, a runbook in `data/kb/`, history entries (regenerate with the same seed),
   and a row in the offline diagnoser table.
3. Add the scenario to `config/scenarios.yaml`, the acceptance matrix in `docs/SCENARIOS.md`, eval variants, and
   the parametrised integration test.
4. `make lint test demo` green → update `PROGRESS.md` → commit.
