#!/usr/bin/env python3
"""Fails when an alert has no section in RUNBOOK.md, or the other way round."""
import pathlib
import re
import sys

root = pathlib.Path(__file__).resolve().parent.parent
alerts = set()
for path in sorted((root / "charts/monitoring-extras/rules").glob("*.yaml")):
    alerts.update(re.findall(r"^\s*- alert: (\w+)", path.read_text(), re.M))

sections = set(re.findall(r"^### (\w+)$", (root / "RUNBOOK.md").read_text(), re.M))

missing = sorted(alerts - sections)
stale = sorted(sections - alerts)
for name in missing:
    print(f"no runbook section for alert {name}")
for name in stale:
    print(f"runbook section {name} has no alert")
print(f"{len(alerts)} alerts, {len(sections)} runbook sections")
sys.exit(1 if missing or stale else 0)
