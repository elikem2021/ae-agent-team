"""Decide which calendar events are calls, and merge duplicates."""
import re
from datetime import datetime

FREE_MAIL = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "yahoo.com", "icloud.com", "live.com", "proton.me"}
MEETING_LINKS = ("zoom.us/", "teams.microsoft.com/", "teams.live.com/", "meet.google.com/", "webex.com/")
# Scheduling tools add themselves as guests. They aren't people.
ROBOTS = ("workablemail.com", "calendly.com", "greenhouse.io", "hire.lever.co", "resource.calendar.google.com")


def domain(email: str) -> str:
    return email.rsplit("@", 1)[-1].lower()


def _under(d: str, parents) -> bool:
    return any(d == p.lower() or d.endswith("." + p.lower()) for p in parents)


def blocked(event: dict, cfg: dict) -> bool:
    emails = [a.get("email", "") for a in event.get("attendees", [])]
    emails += [(event.get(k) or {}).get("email", "") for k in ("organizer", "creator")]
    if any(_under(domain(e), cfg["calls"]["never_prep_domains"]) for e in emails if e):
        return True
    text = " ".join(str(event.get(k) or "") for k in ("summary", "location", "description")).lower()
    if any(d.lower() in text for d in cfg["calls"]["never_prep_domains"]):
        return True
    # Words are matched in the title only. Plenty of sales invites mention a lawyer in the body.
    title = (event.get("summary") or "").lower()
    return any(re.search(rf"\b{re.escape(w.lower())}\b", title) for w in cfg["calls"]["never_prep_words"])


def guests(event: dict, cfg: dict) -> list[dict]:
    mine = {e.lower() for e in cfg["me"]["emails"]}
    out = []
    for a in event.get("attendees", []):
        email = a.get("email", "").lower()
        if not email or email in mine or a.get("self") or a.get("resource"):
            continue
        if _under(domain(email), cfg["calls"]["internal_domains"]) or _under(domain(email), ROBOTS):
            continue
        out.append({"email": email, "name": a.get("displayName", "")})
    return out


def has_link(event: dict) -> bool:
    if event.get("hangoutLink") or event.get("conferenceData"):
        return True
    text = f"{event.get('location') or ''} {event.get('description') or ''}".lower()
    return any(link in text for link in MEETING_LINKS)


def join_link(event: dict) -> str:
    for point in (event.get("conferenceData") or {}).get("entryPoints", []):
        if point.get("entryPointType") == "video":
            return point.get("uri", "")
    if event.get("hangoutLink"):
        return event["hangoutLink"]
    text = f"{event.get('location') or ''} {event.get('description') or ''}"
    return next((u for u in re.findall(r"https://[^\s\"'<>]+", text) if any(m in u for m in MEETING_LINKS)), "")


def declined(event: dict) -> bool:
    return any(a.get("self") and a.get("responseStatus") == "declined" for a in event.get("attendees", []))


def find_calls(events: list[dict], cfg: dict, now: datetime, until: datetime) -> tuple[list[dict], list[dict]]:
    """Return (calls, skipped). Skipped events carry a reason so a miss can be explained."""
    calls, skipped = [], []

    def skip(event, why):
        # A blocked event's title is private too, so it never reaches the log.
        skipped.append({"title": "(private)" if why == "blocked" else event.get("summary", ""), "why": why})

    # Block first, and block every copy of the same slot: a second calendar entry for
    # the same meeting may not carry the guest list that identified it.
    blocked_starts = {(e.get("start") or {}).get("dateTime") for e in events if blocked(e, cfg)} - {None}
    for e in events:
        start = (e.get("start") or {}).get("dateTime")
        if blocked(e, cfg) or start in blocked_starts:
            skip(e, "blocked")
            continue
        if not start:
            skip(e, "all day")
            continue
        when = datetime.fromisoformat(start.replace("Z", "+00:00"))
        if not now < when <= until:
            skip(e, "outside the window")
            continue
        if e.get("status") == "cancelled" or declined(e):
            skip(e, "cancelled or declined")
            continue
        people = guests(e, cfg)
        if not people and not has_link(e):
            skip(e, "no guests and no meeting link")
            continue
        end = datetime.fromisoformat(e["end"]["dateTime"].replace("Z", "+00:00"))
        calls.append({
            "uids": [e.get("iCalUID") or e["id"]], "title": e.get("summary") or "Untitled call",
            "start": when, "end": end, "guests": people,
            "description": e.get("description") or "", "link": e.get("htmlLink", ""), "join": join_link(e),
        })
    return _merge(calls), skipped


def _merge(calls: list[dict]) -> list[dict]:
    """The same meeting often arrives twice: once from the invite, once from a scheduling tool."""
    merged = []
    for c in sorted(calls, key=lambda c: (c["start"], -len(c["guests"]))):
        emails = {g["email"] for g in c["guests"]}
        twin = next((m for m in merged if m["start"] == c["start"]
                     and emails & {g["email"] for g in m["guests"]}), None)
        if not twin:
            merged.append(c)
            continue
        twin["uids"] += c["uids"]
        twin["join"] = twin["join"] or c["join"]
        known = {g["email"]: g for g in twin["guests"]}
        for g in c["guests"]:
            if g["email"] not in known:
                twin["guests"].append(g)
            elif not known[g["email"]]["name"]:
                known[g["email"]]["name"] = g["name"]
        if c["description"] and c["description"] not in twin["description"]:
            twin["description"] = f"{twin['description']}\n\n{c['description']}".strip()
    return merged
