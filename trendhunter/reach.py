"""Bridge to Agent Reach (https://github.com/Panniantong/agent-reach).

Agent Reach gives one CLI with one JSON envelope for many platforms:
    agent-reach <channel> <action> [args]  ->  {schema_version, ok, channel, action, backend, items, meta, error}

TrendHunter reuses that envelope everywhere: native collectors (yt-dlp, RSS) build
the same item shape with `make_item`, so scoring never cares where data came from.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import hashlib
import subprocess
import threading
import time
from typing import Any, Optional

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".cache")
CACHE_TTL = int(os.environ.get("TRENDHUNTER_CACHE_TTL", "3600"))
_LOCK = threading.Lock()   # one agent-reach call at a time: public search has a burst limit
_GAP = 1.5                 # seconds between calls
_last = [0.0]


class ReachError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def make_item(*, title=None, url=None, author=None, published_at=None, text=None, raw=None) -> dict:
    """Same normalized item as agent_reach.runtime.result.make_item."""
    return {
        "title": title or None,
        "url": url or None,
        "author": author or None,
        "published_at": published_at or None,
        "text": text or None,
        "raw": raw,
    }


def agent_reach_bin() -> Optional[str]:
    found = shutil.which("agent-reach")
    if found:
        return found
    local = os.path.expanduser("~/.local/bin/agent-reach")
    return local if os.path.exists(local) else None


PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Channels added on top of Agent Reach by this project (see agent_reach_tiktok/)
PLUGIN_BIN = {"tiktok": os.path.join(PROJECT, "bin", "agent-reach-tiktok")}


def call(channel: str, action: str, *args: str, limit: Optional[int] = None,
         timeout: int = 90, backend: Optional[str] = None, extra: Optional[list] = None) -> dict:
    """Run one Agent Reach command and return its envelope (raises ReachError when not ok)."""
    exe = PLUGIN_BIN.get(channel) or agent_reach_bin()
    if not exe:
        raise ReachError("NEED_SETUP", "agent-reach is not installed (see README: uv tool install ...)")
    argv = [exe, channel, action, *args, *(extra or [])]
    if limit is not None:
        argv += ["--limit", str(limit)]
    if backend:
        argv += ["--backend", backend]
    argv += ["--timeout", str(timeout)]
    key = hashlib.sha1(json.dumps(argv[1:-2]).encode()).hexdigest()
    path = os.path.join(CACHE_DIR, key + ".json")
    if CACHE_TTL > 0 and os.path.exists(path) and time.time() - os.path.getmtime(path) < CACHE_TTL:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    with _LOCK:
        wait = _GAP - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout + 30)
        except subprocess.TimeoutExpired:
            raise ReachError("TIMEOUT", f"agent-reach {channel} {action} timed out") from None
        finally:
            _last[0] = time.time()
    out = proc.stdout.strip()
    try:
        env: dict[str, Any] = json.loads(out[out.index("{"):])
    except (json.JSONDecodeError, ValueError):
        raise ReachError("UPSTREAM_BROKEN", (proc.stderr or out or "no output")[:300]) from None
    if not env.get("ok"):
        err = env.get("error") or {}
        msg = re.sub(r"\x1b\[[0-9;]*m", "", err.get("message", "unknown error"))
        raise ReachError(err.get("code", "UPSTREAM_BROKEN"), msg)
    if env.get("items"):
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(env, f, ensure_ascii=False)
    return env
