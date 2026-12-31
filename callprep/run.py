"""Prep every call that starts in the next 24 hours and doesn't have a note yet.

Meant to run hourly. A call booked at short notice gets its note on the next run
instead of being missed because the 24-hour mark had already passed.
"""
import argparse
import json
import os
import sys
import tomllib
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import drive, note, research
from .calls import find_calls
from .composio import Composio
from .replay import Replay

ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path):
    if path.exists():
        for line in path.read_text().splitlines():
            key, eq, value = line.partition("=")
            if eq and value.strip() and not key.startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def load_state(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def save_state(path: Path, state: dict):
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(path)


def keys(call: dict) -> list[str]:
    # The start time is part of the key, so a rescheduled call gets a fresh note.
    return [f"{uid}@{call['start'].isoformat()}" for uid in call["uids"]]


def run(tools, cfg: dict, now: datetime, state: dict, deliver, complete=None) -> dict:
    until = now + timedelta(hours=cfg["calls"]["hours_before"])
    data = tools.run("GOOGLECALENDAR_EVENTS_LIST_ALL_CALENDARS", {
        "time_min": now.isoformat(), "time_max": until.isoformat(),
        "single_events": True, "response_detail": "full",
    })
    calls, skipped = find_calls([e["event"] for e in data.get("events", [])], cfg, now, until)
    unread = data.get("errors_by_calendar") or {}
    report = {"prepped": [], "already_done": 0, "skipped": skipped,
              "failed": [f"calendar not read: {c}" for c in unread]}
    if (data.get("bounded_outcome") or {}).get("complete") is False:
        report["failed"].append("calendar list was incomplete")
    for call in calls:
        if any(k in state for k in keys(call)):
            report["already_done"] += 1
            continue
        try:
            sources, gaps = research.gather(tools, call, cfg)
            extra = {"complete": complete} if complete else {}
            body, dropped = note.write(call, sources, cfg, **extra)
            where = deliver(call, note.render(call, body, sources, gaps))
        except Exception as e:  # one bad call must not cost the others their notes
            report["failed"].append(f"{call['title']}: {e}")
            continue
        state.update({k: where for k in keys(call)})
        report["prepped"].append({"title": call["title"], "note": where, "unsourced_claims_removed": dropped})
    return report


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", type=Path, default=ROOT / "config.toml")
    p.add_argument("--sample", action="store_true", help="use the made-up deal in samples/, no accounts needed")
    p.add_argument("--replay", type=Path, help="use saved tool results instead of live accounts")
    p.add_argument("--now", help="pretend it is this time (ISO 8601)")
    p.add_argument("--local", action="store_true", help="write the note to out/ instead of Google Docs")
    p.add_argument("--list", action="store_true", help="only show which events count as calls")
    a = p.parse_args(argv)
    if a.sample:
        a.config, a.replay, a.local = ROOT / "config.example.toml", ROOT / "samples/deal.json", True
        a.now = a.now or "2026-03-10T10:30:00-04:00"
    load_env(ROOT / ".env")
    if not a.config.exists():
        sys.exit("No config.toml. Copy config.example.toml and fill it in.")
    cfg = tomllib.loads(a.config.read_text())
    zone = ZoneInfo(cfg["calls"]["timezone"])
    now = datetime.fromisoformat(a.now).astimezone(zone) if a.now else datetime.now(zone)
    tools = Replay(a.replay) if a.replay else Composio()

    if a.list:
        until = now + timedelta(hours=cfg["calls"]["hours_before"])
        data = tools.run("GOOGLECALENDAR_EVENTS_LIST_ALL_CALENDARS", {
            "time_min": now.isoformat(), "time_max": until.isoformat(), "single_events": True, "response_detail": "full"})
        calls, skipped = find_calls([e["event"] for e in data["events"]], cfg, now, until)
        for c in calls:
            print(f"CALL  {c['start']:%a %d %b %H:%M}  {c['title']}  ({len(c['uids'])} calendar entries)")
        for s in skipped:
            print(f"skip  {s['title']}: {s['why']}")
        return 0

    def to_file(call, markdown):
        path = ROOT / "out" / (note.title(call).replace("/", "-").replace(":", "") + ".md")
        path.parent.mkdir(exist_ok=True)
        path.write_text(markdown)
        return str(path)

    deliver = to_file if a.local else lambda call, md: drive.save(tools, call, md, cfg)
    state_file = ROOT / "state" / "done.json"
    state = {} if a.replay else load_state(state_file)
    report = run(tools, cfg, now, state, deliver)
    if not a.replay:
        save_state(state_file, state)
    print(json.dumps(report, indent=2))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
