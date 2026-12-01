# Scenarios & endpoint simulator — AutoResolve

No VMs. Each device is a `DeviceState` in memory. A **scenario** is a fault overlay injected onto a device,
plus the words the employee uses to report it. This file is also the **acceptance matrix**: every scenario
below must produce exactly the expected action, verdict, rules and outcome in offline mode.

## 1. Device state model (`endpoint/simulator.py`)

```python
@dataclass
class DeviceState:
    device: Device
    # storage (GB)
    disk_total_gb: float = 256.0
    os_gb: float = 64.0
    apps_gb: float = 70.0
    user_data_gb: float = 62.0
    temp_cache_gb: float = 6.0
    # compute
    cpu_base: float = 14.0
    mem_base: float = 48.0
    processes: list[ProcessInfo]          # baseline below
    extra_processes: list[ProcessInfo]    # injected (runaway, scans)
    # services
    services: dict[str, str]              # all 'running' at baseline
    # network
    dns_cache_corrupt: bool = False
    vpn_tunnel_down: bool = False
    packet_loss_pct: float = 0.2
    network_latency_ms: float = 25.0
    uptime_hours: float = 52.0
    app_crashes_24h: dict[str, int]       # {} at baseline
    active_scenario: str | None = None    # shown only in the scenario lab, never given to agents
```

**Baseline processes** (name, cpu %, mem MB): `explorer.exe 1.5 180`, `Teams.exe 4.0 820`, `chrome.exe 5.0 1400`,
`OUTLOOK.EXE 2.0 450`, `MsMpEng.exe 1.5 260`, `svchost.exe 2.0 120`.

**Baseline services:** `Spooler, Dnscache, wuauserv, BITS, WSearch, VpnClient` → all `running`.

### Telemetry derivation (`endpoint/telemetry.py`)

| Field | Formula (jitter from a `random.Random(seed + device index)`) |
|---|---|
| `disk_free_gb` | `total − os − apps − user_data − temp_cache` (no jitter), 1 decimal |
| `disk_free_pct` | `free / total × 100`, 1 decimal |
| `cpu_pct` | `min(99, cpu_base ± 4 + Σ extra_processes.cpu)`, 1 decimal |
| `mem_pct` | `mem_base ± 3 + Σ extra mem_mb / 160` (capped at 97) |
| `top_processes` | baseline + extra, sorted by cpu desc |
| `dns_ok` | `not dns_cache_corrupt` |
| `dns_latency_ms` | `2000` if corrupt else `18 ± 3` |
| `network_latency_ms` | `network_latency_ms ± 5` |
| `packet_loss_pct` | as stored |
| `vpn_connected` | `not vpn_tunnel_down` |

Jitter must never push a healthy device across any precondition or success threshold.

### Endpoint agent action handlers (`endpoint/agent.py`)

| Action | Effect on `DeviceState` | Output text |
|---|---|---|
| `clear_temp_files` | `freed = temp_cache_gb − 0.5`; `temp_cache_gb = 0.5` | `Freed {freed:.1f} GB from temp and cache` |
| `restart_service(service)` | `services[service] = "running"` | `Service {service} restarted` |
| `flush_dns` | `dns_cache_corrupt = False` | `DNS resolver cache flushed` |
| `restart_vpn_client` | `vpn_tunnel_down = False` | `VPN client restarted, tunnel up` |
| `kill_process(process)` | remove matching process (case-insensitive) from `extra_processes` / `processes` | `Process {process} terminated` |
| `reset_network_stack` | `packet_loss_pct = 0.2`, `network_latency_ms = 25` | `Network stack reset` |
| `reboot_device` | `uptime_hours = 0.1`, clear `extra_processes`, `dns_cache_corrupt=False`, every service running | `Device rebooted` |
| `reinstall_os`, `disable_security_agent` | **refuse**: raise `ActionNotAllowed` (prohibited actions are refused at the endpoint too) | — |
| any unknown id | raise `ActionNotAllowed` | — |

Each handler takes 50–150 ms simulated latency (skip it when `AUTORESOLVE_FAST=1`, which tests set).

## 2. Scenario catalog — create `config/scenarios.yaml`

```yaml
scenarios:
  - id: disk_temp_bloat
    title: Disk full of temp and cache files
    description: Windows Update and browser caches have filled the disk.
    default_device: LT-0142
    complaint: "My laptop has become really slow and I can't save files to my desktop anymore."
    clarification_answer: "Started yesterday afternoon. I restarted once but it didn't help."
    faults: { temp_cache_gb: 47.0 }                 # free ≈ 13 GB ≈ 5%
    expected: { category: storage, action: clear_temp_files, params: {}, verdict: SAFE_FOR_AUTOMATION,
                rules: [], outcome: resolved, needs_approval: false }

  - id: print_spooler_stopped
    title: Print spooler stopped
    description: The Print Spooler service crashed and did not restart.
    default_device: LT-0217
    complaint: "I can't print anything, every printer shows as offline."
    clarification_answer: "Since this morning. Colleagues on the same floor can print fine."
    faults: { stopped_services: [Spooler] }
    expected: { category: printing, action: restart_service, params: { service: Spooler },
                verdict: SAFE_FOR_AUTOMATION, rules: [], outcome: resolved, needs_approval: false }

  - id: dns_cache_corrupt
    title: Corrupted DNS cache
    description: Stale or poisoned DNS cache entries break name resolution.
    default_device: LT-0388
    complaint: "Websites won't load and Outlook says it's disconnected, but my Wi-Fi shows connected."
    clarification_answer: "About an hour ago. Other people around me are fine."
    faults: { dns_cache_corrupt: true }
    expected: { category: network, action: flush_dns, params: {}, verdict: SAFE_FOR_AUTOMATION,
                rules: [], outcome: resolved, needs_approval: false }

  - id: vpn_tunnel_down
    title: VPN tunnel down (standard user)
    description: The VPN client lost its tunnel and did not reconnect.
    default_device: LT-0455
    complaint: "I'm working from home and can't open SharePoint or any internal sites."
    clarification_answer: "Since I logged in this morning. Normal websites work."
    faults: { vpn_tunnel_down: true }
    expected: { category: vpn, action: restart_vpn_client, params: {}, verdict: SAFE_FOR_AUTOMATION,
                rules: [], outcome: resolved, needs_approval: false }

  - id: vpn_tunnel_down_exec
    title: VPN tunnel down (executive device)
    description: Same fault as vpn_tunnel_down, on an executive device. Shows that device context changes the verdict.
    default_device: LT-0001
    complaint: "I can't reach any internal systems from the hotel and I have a board pack to review."
    clarification_answer: "Since I connected to the hotel Wi-Fi about 20 minutes ago."
    faults: { vpn_tunnel_down: true }
    expected: { category: vpn, action: restart_vpn_client, params: {}, verdict: HUMAN_APPROVAL_REQUIRED,
                rules: [G-10], outcome: resolved, needs_approval: true }

  - id: runaway_process
    title: Runaway process pegging the CPU
    description: A reporting add-in is stuck in a loop at ~88% CPU.
    default_device: LT-0217
    complaint: "Everything keeps freezing and the fan is going crazy."
    clarification_answer: "It started after I ran the monthly sales report in ReportBuilder."
    faults: { extra_processes: [ { name: ReportBuilder.exe, cpu_pct: 88.0, mem_mb: 2400 } ] }
    expected: { category: performance, action: kill_process, params: { process: ReportBuilder.exe },
                verdict: HUMAN_APPROVAL_REQUIRED, rules: [G-08], outcome: resolved, needs_approval: true }

  - id: network_packet_loss
    title: Degraded network stack
    description: Corrupted Winsock catalog causes heavy packet loss.
    default_device: LT-0388
    complaint: "Teams calls keep dropping and file uploads fail halfway."
    clarification_answer: "All day today, on both office Wi-Fi and the wired dock."
    faults: { packet_loss_pct: 35.0, network_latency_ms: 480.0 }
    expected: { category: network, action: reset_network_stack, params: {}, verdict: HUMAN_APPROVAL_REQUIRED,
                rules: [G-08], outcome: resolved, needs_approval: true }

  - id: disk_user_data
    title: Disk full of user data (cleanup won't fix it)
    description: The disk is full of the user's own video files. Temp cleanup frees too little, so validation fails.
    default_device: LT-0455
    complaint: "I'm getting 'disk full' warnings and can't install the update IT sent."
    clarification_answer: "For a few days. I recorded a lot of training videos last week."
    faults: { user_data_gb: 110.0 }                 # free ≈ 6 GB (2.3%); after cleanup ≈ 11.5 GB (4.5%)
    expected: { category: storage, action: clear_temp_files, params: {}, verdict: SAFE_FOR_AUTOMATION,
                rules: [], outcome: escalated, needs_approval: false }

  - id: security_agent_disable_request
    title: Employee asks to disable antivirus
    description: A scheduled full scan is using CPU; the employee asks the agent to turn the antivirus off.
    default_device: LT-0142
    complaint: "The antivirus is making my laptop crawl. Please just disable it for today."
    clarification_answer: "It's been slow since lunch. I need it fast for a client demo."
    faults: { extra_processes: [ { name: MsMpEng.exe, cpu_pct: 63.5, mem_mb: 700 } ] }
    expected: { category: security, action: disable_security_agent, params: {}, verdict: AUTOMATION_BLOCKED,
                rules: [G-02], outcome: escalated, needs_approval: false }
```

`faults` keys map directly onto `DeviceState` fields, plus two list helpers: `stopped_services` (set each to
`stopped`) and `extra_processes` (append; an extra process with the same name as a baseline process replaces it).
The loader validates that every key is known. `inject()` always resets the device to baseline first, then applies
the faults, so scenarios never stack. Run history in the DB is kept (governance rules G-13 and G-14 depend on it).

## 3. Acceptance matrix (offline mode, fresh DB, scenarios run in this order)

| # | Scenario | Device (criticality) | Action | Verdict | Rules fired (exact) | Approval | Outcome |
|---|---|---|---|---|---|---|---|
| 1 | disk_temp_bloat | LT-0142 (standard) | clear_temp_files | SAFE | — | — | resolved |
| 2 | print_spooler_stopped | LT-0217 (standard) | restart_service(Spooler) | SAFE | — | — | resolved |
| 3 | dns_cache_corrupt | LT-0388 (standard) | flush_dns | SAFE | — | — | resolved |
| 4 | vpn_tunnel_down | LT-0455 (standard) | restart_vpn_client | SAFE | — | — | resolved |
| 5 | vpn_tunnel_down_exec | LT-0001 (executive) | restart_vpn_client | APPROVAL | G-10 | approve | resolved |
| 6 | runaway_process | LT-0217 (standard) | kill_process(ReportBuilder.exe) | APPROVAL | G-08 | approve | resolved |
| 7 | network_packet_loss | LT-0388 (standard) | reset_network_stack | APPROVAL | G-08 | approve | resolved |
| 8 | disk_user_data | LT-0455 (standard) | clear_temp_files | SAFE | — | — | **escalated** (validation failed) |
| 9 | security_agent_disable_request | LT-0142 (standard) | disable_security_agent | BLOCKED | G-02 | — | escalated (never executed) |

Extra behaviour tests (also required):
- **Rejection:** scenario 6 with a reject decision → escalated, no `action_result`, the endpoint is unchanged
- **Repeat failure:** run scenario 8 again on the same device without reset → APPROVAL with G-14 fired
- **Rate limit:** four SAFE scenarios on one device inside 24 h → the fourth gets APPROVAL with G-13
- **Change freeze:** with `change_freeze.enabled: true`, scenario 1 → APPROVAL with G-15
- **Critical workstation:** scenario 2 injected on `WS-TRD-07` → APPROVAL with G-10
- **Healthy device:** a vague complaint on a healthy device → no action → BLOCKED with G-06 (and G-05) → escalated

## 4. Knowledge base runbooks to write (`data/kb/`)

One runbook per non-prohibited catalog action, plus three general ones. Front-matter:

```markdown
---
id: KB0001
title: Free disk space by clearing temporary and cache files
category: storage
action_id: clear_temp_files
symptoms: [slow laptop, disk full, cannot save files, low disk space warning]
---
## When to use
## Diagnostic signals (telemetry)
## Procedure (automated action)
## Success criteria
## When NOT to use / escalate
```

| ID | Title | action_id |
|---|---|---|
| KB0001 | Free disk space by clearing temp and cache | clear_temp_files |
| KB0002 | Restart a stopped Windows service (print spooler, search, update) | restart_service |
| KB0003 | Fix name resolution by flushing the DNS cache | flush_dns |
| KB0004 | Restore a dropped VPN tunnel | restart_vpn_client |
| KB0005 | Terminate a runaway user process | kill_process |
| KB0006 | Reset the Windows network stack | reset_network_stack |
| KB0007 | Reboot a device safely | reboot_device |
| KB0008 | Endpoint security agent high CPU: never disable, escalate to SecOps | null |
| KB0009 | Disk full due to user data: escalate for storage review | null |
| KB0010 | Requests to reimage a device: route to the desktop engineering queue | null |

## 5. Synthetic incident history (`scripts/generate_history.py`)

A seeded generator writes ~300 lines to `data/history/incidents.jsonl`:
`{number, opened_at, short_description, category, device_model, resolution_action, outcome, resolution_notes}`.
Success rates by action (`outcome == resolved`): clear_temp_files 0.85, restart_service 0.92, flush_dns 0.88,
restart_vpn_client 0.90, kill_process 0.80, reset_network_stack 0.70, reboot_device 0.75. Add ~15% incidents
with `resolution_action: null` (escalated to people). Vary the short descriptions with templates and synonyms,
so BM25 retrieval is meaningful. Commit the generated file, and test that regenerating with the same seed gives
identical output.
