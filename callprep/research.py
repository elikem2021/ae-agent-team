"""Collect what the note is allowed to be based on.

Every item gets an id (C1, E2, W3). The model has to cite those ids, and
note.py drops anything that cites a source that doesn't exist.
"""
import re

from .calls import FREE_MAIL, domain
from .composio import ComposioError


def _clean(text: str, limit: int) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _emails(tools, call: dict, cfg: dict) -> list[dict]:
    terms = []
    for g in call["guests"]:
        d = domain(g["email"])
        # Searching a whole free-mail domain would pull in half the mailbox.
        terms.append(g["email"] if d in FREE_MAIL else d)
    if not terms:
        return []
    who = " OR ".join(f"from:{t} OR to:{t}" for t in sorted(set(terms)))
    data = tools.run("GMAIL_FETCH_EMAILS", {
        "query": f"({who}) newer_than:1y", "max_results": 10, "include_payload": False,
    }, account=cfg["apps"]["gmail_account"])
    out = []
    for m in data.get("messages", []):
        body = m.get("messageText") or (m.get("preview") or {}).get("body") or ""
        out.append({
            "title": f"Email: {m.get('subject') or '(no subject)'}",
            "date": (m.get("messageTimestamp") or "")[:10],
            "text": _clean(f"From {m.get('sender', '')} to {m.get('to', '')}. {body}", 1500),
            "url": "",
        })
    return out


def _web(tools, call: dict) -> list[dict]:
    queries = []
    for d in sorted({domain(g["email"]) for g in call["guests"]} - FREE_MAIL):
        queries.append((f"{d} company overview, product, customers", 2))
        queries.append((f"{d} company news announcement funding launch", 3))
    for g in call["guests"][:4]:
        d = domain(g["email"])
        if g["name"] and "@" not in g["name"] and d not in FREE_MAIL:
            queries.append((f"{g['name']} {d.split('.')[0]} role LinkedIn", 2))
    out, seen = [], set()
    for q, n in queries:
        data = tools.run("EXA_SEARCH", {"query": q, "numResults": n, "contents": {"highlights": {"maxCharacters": 900}}})
        for r in data.get("results", []):
            if r.get("url") in seen:
                continue
            seen.add(r.get("url"))
            out.append({
                "title": r.get("title") or r["url"], "date": (r.get("publishedDate") or "")[:10],
                "text": _clean(" ".join(r.get("highlights") or []) or r.get("text", ""), 900), "url": r["url"],
            })
    return out


def gather(tools, call: dict, cfg: dict) -> tuple[list[dict], list[str]]:
    """Return (sources, gaps). A lookup that failed is a gap in the note, not a silent hole."""
    people = ", ".join(f"{g['name']} <{g['email']}>".strip() for g in call["guests"]) or "none listed"
    sources = [{"id": "C1", "title": "Calendar invite", "date": "", "url": call["link"],
                "text": f"{call['title']}. Guests: {people}. {_clean(call['description'], 2500)}"}]
    gaps = []
    for on, prefix, label, fetch in (
        (cfg["apps"]["use_gmail"], "E", "Email history", lambda: _emails(tools, call, cfg)),
        (cfg["apps"]["use_web"], "W", "Web research", lambda: _web(tools, call)),
    ):
        if not on:
            continue
        try:
            found = fetch()
        except ComposioError as e:
            gaps.append(f"{label} could not be checked ({e}).")
            continue
        if not found:
            gaps.append(f"{label}: nothing found.")
        sources += [{"id": f"{prefix}{i}", **s} for i, s in enumerate(found, 1)]
    return sources, gaps
