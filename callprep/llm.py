"""Send one prompt to Claude: the API if a key is set, otherwise the Claude Code CLI.

Either way the model gets no tools. It reads invites, email and web pages written by
other people, so it must not be able to act on anything it finds in them.
"""
import os
import shutil
import subprocess
import tempfile

import requests


class LLMError(Exception):
    pass


def complete(system: str, prompt: str, model: str) -> str:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return _api(system, prompt, model)
    if shutil.which("claude"):
        return _cli(system, prompt, model)
    raise LLMError("set ANTHROPIC_API_KEY or install Claude Code")


def _api(system: str, prompt: str, model: str) -> str:
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
        json={"model": model, "max_tokens": 8000, "system": system,
              "messages": [{"role": "user", "content": prompt}]},
        timeout=300,
    )
    if not r.ok:
        raise LLMError(f"API {r.status_code}: {r.text[:300]}")
    return "".join(b.get("text", "") for b in r.json()["content"] if b["type"] == "text")


def _cli(system: str, prompt: str, model: str) -> str:
    cmd = ["claude", "-p", "--model", model, "--system-prompt", system, "--tools", "",
           "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence"]
    with tempfile.TemporaryDirectory() as empty:  # so no project files are picked up
        p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=400, cwd=empty)
    if p.returncode or not p.stdout.strip():
        raise LLMError((p.stderr or p.stdout or "empty reply")[:300])
    return p.stdout
