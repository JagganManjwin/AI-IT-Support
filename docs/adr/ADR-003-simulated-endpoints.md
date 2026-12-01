# ADR-003: Simulated endpoints with injected faults

**Status:** accepted

## Context
The system needs broken devices to fix. Virtual machines are slow, hard to break in a repeatable way, and can't run in
CI.

## Decision
Each device is a `DeviceState` in memory. A scenario is a set of field changes plus the words an employee would use.
Telemetry is derived from the state with seeded noise. The endpoint agent maps catalog actions to handlers that change
the state.

## Consequences
- Reproducible to the decimal for a given seed, safe, and fast enough to run every scenario in tests.
- Agents only ever see telemetry. The active scenario is never in anything they receive.
- The agent interface (`run(device, action, params)`) is what a real agent would implement.
- Simulated faults are cleaner than real ones. Results here say nothing about messy real-world telemetry.
- State is lost on restart. The live precondition check makes that safe.
