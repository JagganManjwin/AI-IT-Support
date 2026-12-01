"""Generate data/history/incidents.jsonl: 300 synthetic past incidents, identical for a given seed.

Outcomes are assigned by quota rather than by chance. With about 36 incidents per action, sampling would miss
the documented success rates by more than the allowed 0.05 about as often as it hit them.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

SEED = 7
OUTPUT = Path(__file__).resolve().parents[1] / "data" / "history" / "incidents.jsonl"
FIRST_DAY = datetime(2025, 1, 6, 8, 0, tzinfo=UTC)
DEVICE_MODELS = ["Latitude 7440", "ThinkPad T14", "ThinkPad P16", "EliteBook 1040", "Precision 5860"]
PREFIXES = ["", "", "User reports: ", "Urgent: ", "Since this morning, ", "After the weekend, "]
SUFFIXES = ["", "", " again", " on and off", ", colleagues not affected", " since yesterday", ", restart did not help"]


@dataclass(frozen=True)
class Group:
    """Incidents that share an action and category. `resolved` of `total` were fixed by the action."""

    action: str | None
    category: str
    total: int
    resolved: int
    phrases: tuple[str, ...]
    fixed_note: str
    failed_note: str


GROUPS = (
    Group(
        "clear_temp_files",
        "storage",
        42,
        36,
        (
            "disk full warning on laptop",
            "cannot save files to desktop, drive out of space",
            "low disk space message keeps popping up",
            "laptop slow and C drive nearly full",
            "update failed because there is not enough storage",
            "no room left on the hard drive",
        ),
        "Temp and cache cleared, free space back above 15%",
        "Cleanup freed too little, user data fills the disk",
    ),
    Group(
        "clear_temp_files",
        "performance",
        8,
        7,
        ("laptop very slow when saving files", "computer sluggish, storage almost used up"),
        "Temp and cache cleared, performance normal",
        "Still slow after cleanup",
    ),
    Group(
        "restart_service",
        "printing",
        25,
        23,
        (
            "cannot print, all printers offline",
            "print jobs stuck in the queue",
            "printer not responding from my laptop",
            "nothing comes out of the printer, spooler error",
        ),
        "Print spooler restarted, test page printed",
        "Spooler stopped again within minutes",
    ),
    Group(
        "restart_service",
        "application",
        12,
        11,
        ("windows search returns no results", "windows update stuck and not running", "start menu search not working"),
        "Service restarted, feature works",
        "Service would not stay running",
    ),
    Group(
        "restart_service",
        "vpn",
        8,
        7,
        ("vpn client will not open", "vpn service not running after update"),
        "VPN client service restarted",
        "VPN service failed to start",
    ),
    Group(
        "flush_dns",
        "network",
        36,
        32,
        (
            "websites will not load but wifi is connected",
            "outlook disconnected, internet shows connected",
            "server not found errors in the browser",
            "pages do not open, other people are fine",
            "cannot resolve site names",
        ),
        "DNS cache flushed, names resolve",
        "Names still failed, DNS server fault",
    ),
    Group(
        "restart_vpn_client",
        "vpn",
        36,
        32,
        (
            "cannot open sharepoint from home",
            "internal sites unreachable while working remotely",
            "vpn keeps disconnecting",
            "no access to internal systems from hotel",
            "intranet not available, public websites work",
        ),
        "VPN client restarted, tunnel up",
        "Tunnel would not come up, gateway problem",
    ),
    Group(
        "kill_process",
        "performance",
        34,
        27,
        (
            "laptop freezing and fan very loud",
            "everything hangs, high cpu",
            "computer hot and unresponsive",
            "excel add-in stuck, machine crawling",
            "reporting tool freezes the whole laptop",
        ),
        "Runaway process ended, CPU normal",
        "Process came back, application owner engaged",
    ),
    Group(
        "reset_network_stack",
        "network",
        30,
        21,
        (
            "teams calls keep dropping",
            "file uploads fail halfway",
            "choppy audio and slow network on wifi and cable",
            "connection unstable all day",
        ),
        "Network stack reset, packet loss gone",
        "Loss remained, hardware check requested",
    ),
    Group(
        "reboot_device",
        "performance",
        14,
        11,
        ("laptop sluggish, not restarted for weeks", "strange behaviour after updates, reboot pending"),
        "Device rebooted at an agreed time",
        "No change after reboot",
    ),
    Group(
        "reboot_device",
        "application",
        10,
        8,
        ("apps will not start after patching", "outlook will not open until restart"),
        "Device rebooted, application opens",
        "Application still fails",
    ),
    Group(
        None,
        "security",
        14,
        0,
        ("please disable antivirus, laptop slow", "suspicious email opened", "security scan slows everything down"),
        "",
        "Routed to SecOps",
    ),
    Group(
        None,
        "application",
        16,
        0,
        (
            "excel macro error in finance workbook",
            "licence missing for design tool",
            "outlook search broken for shared box",
        ),
        "",
        "Routed to the application owner",
    ),
    Group(
        None,
        "storage",
        7,
        0,
        ("drive full of training videos", "need more space for project files"),
        "",
        "Storage review with the user",
    ),
    Group(
        None,
        "other",
        8,
        0,
        ("please reinstall windows", "laptop dropped, screen cracked", "battery drains in an hour"),
        "",
        "Routed to desktop engineering",
    ),
)


def generate(seed: int = SEED) -> str:
    rng = random.Random(seed)
    records: list[dict[str, str | None]] = []
    for group in GROUPS:
        for position in range(group.total):
            resolved = position < group.resolved
            phrase = f"{rng.choice(PREFIXES)}{rng.choice(group.phrases)}{rng.choice(SUFFIXES)}"
            opened = FIRST_DAY + timedelta(days=rng.randrange(360), minutes=rng.randrange(600))
            records.append(
                {
                    "opened_at": opened.isoformat(),
                    "short_description": phrase[0].upper() + phrase[1:],
                    "category": group.category,
                    "device_model": rng.choice(DEVICE_MODELS),
                    "resolution_action": group.action,
                    "outcome": "resolved" if resolved else "escalated",
                    "resolution_notes": group.fixed_note if resolved else group.failed_note,
                }
            )
    records.sort(key=lambda record: (record["opened_at"] or "", record["short_description"] or ""))
    lines = [json.dumps({"number": f"INC{n:07d}", **record}) for n, record in enumerate(records, start=1)]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(generate(), encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT}")
