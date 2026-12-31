import json
import tomllib
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest

from callprep import calls, drive, note, run
from callprep.composio import Composio, ComposioError, NotConnected
from callprep.replay import Replay

ROOT = Path(__file__).resolve().parent.parent
CFG = tomllib.loads((ROOT / "config.example.toml").read_text())
CFG["calls"]["never_prep_domains"] = ["lawfirm.example"]
NOW = datetime.fromisoformat("2026-03-10T10:30:00-04:00")
SAMPLE = json.loads((ROOT / "samples/deal.json").read_text())
EVENTS = [e["event"] for e in SAMPLE["GOOGLECALENDAR_EVENTS_LIST_ALL_CALENDARS"]["events"]]
REPLY = json.dumps({
    "summary": "s", "goal": "g", "agenda": [{"minutes": 45, "item": "all of it"}],
    "people": [{"name": "Dana", "role": "COO", "sources": []}],
    "company": [{"text": "42 stores", "sources": ["W1"]}, {"text": "invented", "sources": ["W99"]}],
})


def find(events, now=NOW, hours=24):
    return calls.find_calls(events, CFG, now, now + timedelta(hours=hours))


def event(**over):
    return {**json.loads(json.dumps(EVENTS[0])), **over}


def test_duplicates_merge_and_non_calls_are_skipped():
    found, skipped = find(EVENTS)
    assert len(found) == 1
    assert len(found[0]["uids"]) == 2
    assert found[0]["join"] == "https://meet.google.com/abc-defg-hij"
    assert {g["email"] for g in found[0]["guests"]} == {"dana.okafor@fernhill.example", "luis.brandt@fernhill.example"}
    assert {s["why"] for s in skipped} == {"no guests and no meeting link", "blocked"}


def test_two_calls_at_the_same_time_stay_separate():
    other = event(iCalUID="z", attendees=[{"email": "kim@other.example"}])
    assert len(find([EVENTS[0], other])[0]) == 2


def test_blocked_meeting_hides_its_title_and_its_copies():
    legal = event(summary="Settlement chat", attendees=[{"email": "a@mail.lawfirm.example"}])
    copy = event(iCalUID="copy", summary="Teams meeting", attendees=[])
    found, skipped = find([copy, legal])
    assert found == []
    assert {s["title"] for s in skipped} == {"(private)"}


def test_block_words_match_whole_words_in_the_title_only():
    assert find([event(description="Our lawyer may join")])[0]
    assert not find([event(summary="Call with lawyer")])[0]


def test_declined_and_cancelled():
    assert not find([event(attendees=[{"email": "x@y.example"}, {"email": "sam@northbeam.example", "self": True, "responseStatus": "declined"}])])[0]
    assert not find([event(status="cancelled")])[0]


def go(tools, state, saved):
    def deliver(call, md):
        saved.append(md)
        return "doc"
    return run.run(tools, CFG, NOW, state, deliver, complete=lambda *a: REPLY)


def test_one_note_per_call_across_runs():
    state, saved = {}, []
    first = go(Replay(SAMPLE), state, saved)
    second = go(Replay(SAMPLE), state, saved)
    assert len(saved) == 1 and second["already_done"] == 1
    assert first["prepped"][0]["unsourced_claims_removed"] == 2


def test_rescheduled_call_gets_a_new_note():
    state, saved = {}, []
    go(Replay(SAMPLE), state, saved)
    moved = json.loads(json.dumps(SAMPLE))
    for e in moved["GOOGLECALENDAR_EVENTS_LIST_ALL_CALENDARS"]["events"][:2]:
        e["event"]["start"]["dateTime"] = "2026-03-11T10:00:00-04:00"
    go(Replay(moved), state, saved)
    assert len(saved) == 2


def test_failed_save_is_reported_and_retried():
    state = {}

    def broken(call, md):
        raise RuntimeError("Drive is down")
    report = run.run(Replay(SAMPLE), CFG, NOW, state, broken, complete=lambda *a: REPLY)
    assert "Drive is down" in report["failed"][0] and state == {}


def test_failed_lookup_shows_up_in_the_note():
    class NoMail(Replay):
        def run(self, slug, arguments, account=""):
            if slug == "GMAIL_FETCH_EMAILS":
                raise ComposioError("token expired")
            return super().run(slug, arguments, account)
    saved = []
    go(NoMail(SAMPLE), {}, saved)
    assert "Email history could not be checked" in saved[0]


def test_unsourced_claims_never_reach_the_note():
    saved = []
    go(Replay(SAMPLE), {}, saved)
    assert "42 stores" in saved[0] and "invented" not in saved[0] and "COO" not in saved[0]


class FakeDrive:
    def __init__(self, docs_linked=True, existing=""):
        self.docs_linked, self.existing, self.made = docs_linked, existing, []

    def run(self, slug, arguments, account=""):
        self.made.append((slug, arguments))
        if slug == "GOOGLEDRIVE_FIND_FILE":
            is_folder = "apps.folder" in arguments["q"]
            return {"files": [{"id": "folder1"}] if is_folder else ([{"id": self.existing}] if self.existing else [])}
        if slug.startswith("GOOGLEDOCS") and not self.docs_linked:
            raise NotConnected("no active connection")
        return {"response_data": {"documentId": "doc1"}} if slug.startswith("GOOGLEDOCS") else {"id": "doc2"}


@pytest.mark.parametrize("tools,want", [
    (FakeDrive(), "doc1"), (FakeDrive(docs_linked=False), "doc2"), (FakeDrive(existing="old"), "old")])
def test_save(tools, want):
    call = find(EVENTS)[0][0]
    assert f"/d/{want}/" in drive.save(tools, call, "# Title\n\n## Goal\n\n**x**\n", CFG)
    if want == "old":
        assert all(slug == "GOOGLEDRIVE_FIND_FILE" for slug, _ in tools.made)


@pytest.fixture
def server():
    """A small stand-in for the MCP server: session header, event-stream replies, parked results."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            if self.headers.get("x-consumer-api-key") != "ck_good":
                self.send_response(401); self.end_headers(); return
            if "id" not in body:
                self.send_response(202); self.end_headers(); return
            result = {}
            if body["method"] == "tools/call":
                assert self.headers.get("mcp-session-id") == "s1"
                args = body["params"]["arguments"]
                if "command" in args:
                    out = {"data": {"stdout": '{"events": ["full é"]}'}}
                elif args["tools"][0]["tool_slug"] == "EXA_SEARCH":
                    out = {"data": {"results": [{"response": {"successful": False, "error": "No active connection"}}]}}
                else:
                    out = {"data": {"results": [{"response": {"successful": True, "data_preview": {}}}],
                                    "remote_file_info": {"file_path": "/mnt/x.json"}}}
                result = {"content": [{"type": "text", "text": json.dumps(out)}]}
            reply = json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": result}, ensure_ascii=False)
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("mcp-session-id", "s1")
            self.end_headers()
            self.wfile.write(f"event: message\ndata: {reply}\n\n".encode())
    s = HTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


def test_large_results_are_read_back_in_full(server):
    assert Composio("ck_good", server).run("GMAIL_FETCH_EMAILS", {}) == {"events": ["full é"]}


def test_missing_connection_bad_key_and_disallowed_tool(server):
    with pytest.raises(NotConnected):
        Composio("ck_good", server).run("EXA_SEARCH", {})
    with pytest.raises(ComposioError, match="rejected the key"):
        Composio("bad", server).run("EXA_SEARCH", {})
    with pytest.raises(ComposioError, match="allowed list"):
        Composio("ck_good", server).run("GMAIL_SEND_EMAIL", {})


def test_bad_model_reply_is_retried_once():
    replies = iter(["sorry", REPLY])
    call = find(EVENTS)[0][0]
    assert note.write(call, [], CFG, complete=lambda *a: next(replies))[0]["goal"] == "g"
