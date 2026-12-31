"""Stands in for Composio with saved results, for the sample deal and the tests."""
import json
from pathlib import Path

from .composio import ALLOWED, ComposioError


class Replay:
    def __init__(self, source):
        self.data = json.loads(Path(source).read_text()) if not isinstance(source, dict) else source
        self.log = []

    def run(self, slug: str, arguments: dict, account: str = "") -> dict:
        if slug not in ALLOWED:
            raise ComposioError(f"{slug} is not on the allowed list")
        self.log.append((slug, arguments))
        saved = self.data.get(slug)
        if isinstance(saved, list):  # [{"match": "text in the arguments", "data": {...}}]
            text = json.dumps(arguments).lower()
            saved = next((s["data"] for s in saved if s["match"].lower() in text), {})
        return saved or {}
