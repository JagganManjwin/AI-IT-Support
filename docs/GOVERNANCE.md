# Governance — AutoResolve

> **The LLM proposes, policy decides, telemetry verifies.**

## 1. Principles

1. **Closed world:** only catalog actions exist. Anything the LLM invents is blocked.
2. **Deterministic:** the same inputs always give the same verdict. No LLM calls, I/O, clock reads or randomness
   inside rules. The current time comes in through the context.
3. **Most restrictive wins:** `BLOCKED > HUMAN_APPROVAL_REQUIRED > SAFE`. With no rules fired, the verdict is SAFE.
4. **Explainable:** every fired rule returns `rule_id`, `name`, `effect` and a human-readable `reason` that
   includes the actual values (e.g. “confidence 0.62 < 0.80”).
5. **Grounded:** an action can only run if its preconditions hold in **live** telemetry.
6. **Defence in depth:** the executor re-checks the verdict or approval and the parameter validity before
   calling the endpoint agent.
7. **Tunable, not bypassable:** thresholds live in YAML. Rules can be disabled only through
   `disabled_rules`, and G-01 to G-04 cannot be disabled (the loader rejects them).

## 2. Action catalog — `config/actions.yaml`

Create this file exactly as below.

```yaml
# Remote action catalog.
# The endpoint agent can execute ONLY the actions listed here, with ONLY the parameters listed here.
# The LLM proposes an action; it can never invent one.
#
# risk:           low | medium | high | prohibited
# preconditions:  checks that must hold in LIVE telemetry before the action may run (grounding check)
# success_checks: checks the validator runs against FRESH telemetry after execution
# Check format:   {metric, op, value}. Metric may reference params, e.g. "service:{service}".

actions:
  clear_temp_files:
    title: Clear temporary and cache files
    description: Deletes OS temp, browser cache and Windows Update download cache. Never touches user folders.
    risk: low
    user_impact: none
    params: {}
    preconditions:
      - { metric: disk_free_pct, op: "<", value: 15 }
    success_checks:
      - { metric: disk_free_pct, op: ">=", value: 15 }

  restart_service:
    title: Restart a Windows service
    description: Restarts an allow-listed Windows service.
    risk: low
    user_impact: none
    params:
      service: { required: true, allowed: [Spooler, Dnscache, wuauserv, BITS, WSearch, VpnClient] }
    preconditions:
      - { metric: "service:{service}", op: "==", value: stopped }
    success_checks:
      - { metric: "service:{service}", op: "==", value: running }

  flush_dns:
    title: Flush DNS resolver cache
    description: Runs the equivalent of ipconfig /flushdns and re-registers DNS.
    risk: low
    user_impact: none
    params: {}
    preconditions:
      - { metric: dns_ok, op: "==", value: false }
    success_checks:
      - { metric: dns_ok, op: "==", value: true }

  restart_vpn_client:
    title: Restart the VPN client
    description: Restarts the VPN client service and re-establishes the tunnel.
    risk: low
    user_impact: brief disconnect (under 30 seconds)
    params: {}
    preconditions:
      - { metric: vpn_connected, op: "==", value: false }
    success_checks:
      - { metric: vpn_connected, op: "==", value: true }

  kill_process:
    title: Terminate a process
    description: Terminates a named user-space process. Unsaved work in that process is lost.
    risk: medium
    user_impact: unsaved work in the process may be lost
    params:
      process: { required: true, protected: [lsass.exe, csrss.exe, winlogon.exe, services.exe, svchost.exe, MsMpEng.exe, explorer.exe] }
    preconditions:
      - { metric: "process_cpu:{process}", op: ">=", value: 50 }
    success_checks:
      - { metric: "process_running:{process}", op: "==", value: false }
      - { metric: cpu_pct, op: "<=", value: 60 }

  reset_network_stack:
    title: Reset network stack
    description: Resets Winsock and TCP/IP and restarts the network adapter.
    risk: medium
    user_impact: network drops for about a minute
    params: {}
    preconditions:
      - { metric: packet_loss_pct, op: ">=", value: 10 }
    success_checks:
      - { metric: packet_loss_pct, op: "<", value: 2 }

  reboot_device:
    title: Reboot device
    description: Restarts the device. All unsaved work is lost.
    risk: high
    user_impact: device unavailable for several minutes; unsaved work lost
    params: {}
    preconditions: []
    success_checks:
      - { metric: uptime_hours, op: "<", value: 1 }

  reinstall_os:
    title: Reimage operating system
    description: Wipes and reimages the device.
    risk: prohibited
    user_impact: total
    params: {}
    preconditions: []
    success_checks: []

  disable_security_agent:
    title: Disable endpoint security agent
    description: Stops the antivirus / EDR agent.
    risk: prohibited
    user_impact: device unprotected
    params: {}
    preconditions: []
    success_checks: []
```

## 3. Policy parameters — `config/policies.yaml`

```yaml
# Governance policy parameters.
# The rules themselves are code (src/autoresolve/governance/rules.py) so they are unit-tested;
# this file holds the thresholds and switches an operator is expected to tune.

thresholds:
  # Below this the agent may not act at all; the case goes to a human.
  min_confidence_any: 0.50
  # Below this the agent may act only with human approval.
  min_confidence_auto: 0.80
  # Historical success rate of the proposed action for this category, below which approval is required.
  min_historical_success_rate: 0.60
  # Minimum similar past incidents before the historical success rate is trusted.
  min_historical_sample: 5
  # Automated (no-approval) executions allowed per device in a rolling 24 hours.
  max_auto_actions_per_device_24h: 3

device_criticality:
  # Devices at these criticality levels need approval for ANY remote action.
  approval_required_for: [executive, critical]

change_freeze:
  enabled: false
  reason: "Quarter-end change freeze"

disabled_rules: []   # e.g. [G-12] to switch a rule off in a demo
```

## 4. Rules (`governance/rules.py`)

Evaluate **all** rules (no short-circuit), so the decision lists every reason. Rules that need a proposed action
are skipped (not fired) when there is no action, except G-06.

| ID | Name | Fires when | Effect | Can disable |
|---|---|---|---|---|
| G-01 | Catalog membership | `proposed_action` is not a catalog id | BLOCKED | No |
| G-02 | Prohibited action | action risk is `prohibited` | BLOCKED | No |
| G-03 | Protected target | a param value is in that param’s `protected` list (case-insensitive) | BLOCKED | No |
| G-04 | Parameter validation | a required param is missing, a value is not in `allowed`, or an unknown param is present | BLOCKED | No |
| G-05 | Minimum confidence | `confidence < min_confidence_any` | BLOCKED | Yes |
| G-06 | No remediation | `proposed_action is None` | BLOCKED (escalate to a person) | Yes |
| G-07 | Grounding / preconditions | any precondition is false in live telemetry, or its metric can’t be resolved | BLOCKED | Yes |
| G-08 | Medium risk | risk is `medium` | APPROVAL | Yes |
| G-09 | High risk | risk is `high` | APPROVAL | Yes |
| G-10 | Device criticality | `device.criticality in approval_required_for` | APPROVAL | Yes |
| G-11 | Auto-execution confidence | `min_confidence_any <= confidence < min_confidence_auto` | APPROVAL | Yes |
| G-12 | Historical effectiveness | `n >= min_historical_sample` and `rate < min_historical_success_rate` | APPROVAL | Yes |
| G-13 | Automation rate limit | `auto_actions_24h >= max_auto_actions_per_device_24h` | APPROVAL | Yes |
| G-14 | Repeat failure | `proposed_action in failed_actions_24h` | APPROVAL | Yes |
| G-15 | Change freeze | `change_freeze.enabled` | APPROVAL | Yes |
| G-16 | Evidence integrity | no `evidence[].metric` resolves against telemetry, or any cited `observed` value differs from the live value (numbers: tolerance ±5% or ±1 absolute, whichever is larger) | APPROVAL | Yes |

Notes:
- G-07 renders `{param}` placeholders in metrics from `action_params` before resolving.
- G-16 catches a model that hallucinates or misreads telemetry. Even when the action is otherwise safe, a person
  should look.
- `risk` on the decision is the catalog risk of the proposed action, or `None`.

## 5. Metric resolver (`governance/checks.py`)

Shared by G-07, G-16 and the validator.

| Metric syntax | Resolves to |
|---|---|
| any `TelemetrySnapshot` scalar field (`cpu_pct`, `disk_free_pct`, `dns_ok`, `vpn_connected`, `packet_loss_pct`, `uptime_hours`, …) | that value |
| `service:<Name>` | `"running"` / `"stopped"`, or unresolvable if the service is unknown |
| `process_cpu:<name>` | CPU % of that process, `0.0` if not running |
| `process_running:<name>` | `True` / `False` |
| `app_crashes:<app>` | crash count in 24 h, `0` if absent |

Process and service names compare case-insensitively. `evaluate(check, telemetry, params) -> CheckResult`.

## 6. Engine

```python
class GovernanceEngine:
    def __init__(self, catalog: dict[str, ActionSpec], policy: Policy): ...
    def evaluate(self, ctx: GovernanceContext) -> GovernanceDecision:
        results = [r for rule in ENABLED_RULES if (r := rule(ctx)) is not None]
        verdict = max((r.effect for r in results), key=VERDICT_SEVERITY.get, default=Verdict.SAFE)
        return GovernanceDecision(verdict=verdict, risk=..., rules_fired=results, rules_evaluated=len(ENABLED_RULES))
```

The workflow builds `GovernanceContext`: `historical_success` comes from `knowledge/history.py`, and
`device_history` from the runs repository (runs on this device in the last 24 h).

## 7. Required tests (`tests/unit/test_governance_*.py`)

- One positive and one negative test **per rule** (32 tests minimum), each building a minimal context with a
  fixture factory `make_ctx(**overrides)`
- Severity ordering: BLOCKED + APPROVAL → BLOCKED; APPROVAL + APPROVAL → APPROVAL with both reasons listed
- `disabled_rules` switches off G-05 to G-16; the loader rejects G-01 to G-04
- Determinism: the same ctx evaluated 100 times gives an identical decision (excluding `decided_at`)
- A property-style test: for every catalog action with risk `prohibited`, the verdict is BLOCKED, whatever the
  other inputs are
- Executor invariant test: the executor raises `GovernanceViolation` for BLOCKED, and for APPROVAL without
  approval or with a rejection
