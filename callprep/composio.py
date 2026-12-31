"""Minimal client for the Composio Connect MCP server.

The agent only ever calls the tools in ALLOWED. The connected account can do far
more than that (send mail, delete files), so the limit is enforced here, not in a prompt.
"""
import json
import os

import requests

URL = "https://connect.composio.dev/mcp"

ALLOWED = {
    "GOOGLECALENDAR_EVENTS_LIST_ALL_CALENDARS",
    "GMAIL_FETCH_EMAILS",
    "EXA_SEARCH",
    "GOOGLEDRIVE_FIND_FILE",
    "GOOGLEDRIVE_CREATE_FOLDER",
    "GOOGLEDRIVE_MOVE_FILE",
    "GOOGLEDRIVE_CREATE_FILE_FROM_TEXT",
    "GOOGLEDOCS_CREATE_DOCUMENT_MARKDOWN",
}

# Large results are parked in a remote file and only previewed inline. This reads the
# file back with long strings clipped, so a big calendar isn't silently cut short.
READ_BACK = """python3 - <<'PY'
import json
def clip(v):
    if isinstance(v, str): return v[:2000]
    if isinstance(v, list): return [clip(x) for x in v]
    if isinstance(v, dict): return {k: clip(x) for k, x in v.items()}
    return v
d = json.load(open(%r))
print(json.dumps(clip(d["results"][0]["response"]["data"])))
PY"""


class ComposioError(Exception):
    pass


class NotConnected(ComposioError):
    pass


class Composio:
    def __init__(self, key: str | None = None, url: str = URL):
        self.url = url
        self.key = key or os.environ.get("COMPOSIO_CONSUMER_KEY", "")
        if not self.key:
            raise ComposioError("COMPOSIO_CONSUMER_KEY is not set")
        self.http = requests.Session()
        self.http.headers.update({
            "x-consumer-api-key": self.key,
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
        })
        self._id = 0
        self._ready = False

    def _rpc(self, method: str, params: dict, notify: bool = False):
        body = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            self._id += 1
            body["id"] = self._id
        r = self.http.post(self.url, json=body, timeout=180)
        if r.status_code == 401:
            raise ComposioError("Composio rejected the key (it must be a ck_ consumer key)")
        r.raise_for_status()
        if "mcp-session-id" in r.headers:
            self.http.headers["mcp-session-id"] = r.headers["mcp-session-id"]
        if notify:
            return None
        msg = self._message(r)
        if "error" in msg:
            raise ComposioError(str(msg["error"].get("message", msg["error"])))
        return msg["result"]

    def _message(self, r) -> dict:
        r.encoding = "utf-8"
        if "text/event-stream" not in r.headers.get("content-type", ""):
            return r.json()
        for block in r.text.replace("\r\n", "\n").split("\n\n"):
            data = "\n".join(l[5:].lstrip() for l in block.split("\n") if l.startswith("data:"))
            if data:
                msg = json.loads(data)
                if msg.get("id") == self._id:
                    return msg
        raise ComposioError("no reply in the event stream")

    def _meta(self, name: str, arguments: dict) -> dict:
        if not self._ready:
            self._rpc("initialize", {
                "protocolVersion": "2025-03-26", "capabilities": {},
                "clientInfo": {"name": "callprep", "version": "0.1"},
            })
            self._rpc("notifications/initialized", {}, notify=True)
            self._ready = True
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})
        text = "".join(c.get("text", "") for c in result.get("content", []))
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            raise ComposioError(f"{name} returned: {text[:300]}")

    def run(self, slug: str, arguments: dict, account: str = "") -> dict:
        if slug not in ALLOWED:
            raise ComposioError(f"{slug} is not on the allowed list")
        tool = {"tool_slug": slug, "arguments": arguments}
        if account:
            tool["account"] = account
        reply = self._meta("COMPOSIO_MULTI_EXECUTE_TOOL", {
            "tools": [tool], "sync_response_to_workbench": False,
        })
        results = (reply.get("data") or {}).get("results") or []
        if not results:
            raise self._error(slug, reply.get("error"))
        first = results[0]
        response = first.get("response") or {}
        if not response.get("successful"):
            raise self._error(slug, response.get("error") or first.get("error"))
        if "data" in response:
            return response["data"]
        path = (reply["data"].get("remote_file_info") or {}).get("file_path")
        if not path:
            raise ComposioError(f"{slug}: result was cut short and no file was given")
        out = self._meta("COMPOSIO_REMOTE_BASH_TOOL", {"command": READ_BACK % path})
        try:
            return json.loads(out["data"]["stdout"])
        except (KeyError, TypeError, json.JSONDecodeError):
            raise ComposioError(f"{slug}: could not read back the full result")

    @staticmethod
    def _error(slug: str, error) -> ComposioError:
        text = str(error or "unknown error")
        kind = NotConnected if "no active connection" in text.lower() else ComposioError
        return kind(f"{slug}: {text[:300]}")
