"""Trend sources, one per platform.

Same design as Agent Reach channels: each Source lists backends in order and the
first one that returns items wins (fallback chain). Every backend returns
Agent-Reach-shaped items; `to_signal` adds the numbers we rank on.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import reach
from .reach import ReachError, make_item

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/130 Safari/537.36"
HL = {"VN": "vi", "TH": "th", "ID": "id", "JP": "ja", "DE": "de", "FR": "fr", "ES": "es", "IT": "it", "BR": "pt", "MX": "es"}
HASHTAG_RE = re.compile(r"#([\wÀ-ỹ]{2,40})", re.UNICODE)



@dataclass
class Signal:
    platform: str
    title: str
    url: Optional[str]
    author: Optional[str] = None
    published_at: Optional[str] = None
    text: str = ""
    views: float = 0          # views / traffic / search volume
    engagement: float = 0     # likes + comments + points ...
    posts: float = 0          # number of posts using a hashtag
    hashtags: list = field(default_factory=list)
    query: str = ""
    backend: str = ""
    score: float = 0          # filled by scoring

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def _http_get(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "vi,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(5 * 1024 * 1024)


def parse_count(s) -> float:
    """'33.0M' -> 33e6, '1,2K' -> 1200, '100+' -> 100, '962' -> 962."""
    if s is None:
        return 0
    if isinstance(s, (int, float)):
        return float(s)
    m = re.search(r"([\d.,]+)\s*([KkMmBb]|N|Tr|tr|nghìn|triệu|tỷ)?", str(s))
    if not m:
        return 0
    num = m.group(1)
    if num.count(",") and not num.count("."):
        num = num.replace(",", "") if len(num.split(",")[-1]) == 3 else num.replace(",", ".")
    else:
        num = num.replace(",", "")
    try:
        v = float(num)
    except ValueError:
        return 0
    mult = {"k": 1e3, "n": 1e3, "nghìn": 1e3, "m": 1e6, "tr": 1e6, "triệu": 1e6, "b": 1e9, "tỷ": 1e9}
    return v * mult.get((m.group(2) or "").lower(), 1)


def hashtags_of(text: str) -> list:
    return list(dict.fromkeys(t.lower() for t in HASHTAG_RE.findall(text or "")))


class Source:
    name = "base"
    label = "Base"
    backends: tuple = ()  # names of methods, tried in order

    def collect(self, queries: list, geo: str, limit: int, log: Callable) -> list:
        out: list = []
        for q in queries or [""]:
            items, used = self._first_working(q, geo, limit, log)
            out += [self.to_signal(i, q, used) for i in items]
        return out

    def _first_working(self, query, geo, limit, log):
        last = None
        for b in self.backends:
            try:
                items = getattr(self, b)(query=query, geo=geo, limit=limit)
                if items:
                    log(f"  ✓ {self.label} [{b}] '{query}' → {len(items)}")
                    return items, b
            except ReachError as e:
                last = e
                if e.code in ("RATE_LIMITED", "PLATFORM_BLOCKED"):
                    break  # like Agent Reach FINAL_CODES: another backend won't help
            except Exception as e:  # noqa: BLE001
                last = e
        log(f"  ✗ {self.label} '{query}': {last}")
        return [], ""

    def to_signal(self, item: dict, query: str, backend: str) -> Signal:
        text = item.get("text") or ""
        return Signal(self.name, item.get("title") or text[:80], item.get("url"), item.get("author"),
                      item.get("published_at"), text[:600], hashtags=hashtags_of(text), query=query,
                      backend=backend)


# ── YouTube ───────────────────────────────────────────────────────────────────
class YouTube(Source):
    name, label = "youtube", "YouTube"
    backends = ("_ytdlp_week", "_reach_search")
    WEEK_FILTER = "EgIIAw%253D%253D"  # "uploaded this week"

    def _ytdlp_week(self, *, query, geo, limit):
        if not query:
            return []
        url = (f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}"
               f"&sp={self.WEEK_FILTER}&gl={geo}&hl={HL.get(geo.upper(), 'en')}")
        argv = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--flat-playlist", "--dump-json",
                "--playlist-end", str(limit), "--js-runtimes", "node", url]
        p = subprocess.run(argv, capture_output=True, text=True, timeout=120)
        items = []
        for line in p.stdout.splitlines():
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            items.append(make_item(title=d.get("title"), url=d.get("url"), author=d.get("channel"),
                                   text=d.get("description"),
                                   raw={"view_count": d.get("view_count"), "duration": d.get("duration")}))
        if not items and p.returncode:
            raise ReachError("UPSTREAM_BROKEN", p.stderr[-300:])
        return items

    def _reach_search(self, *, query, geo, limit):
        return reach.call("youtube", "search", query, limit=limit)["items"] if query else []

    def to_signal(self, item, query, backend):
        s = super().to_signal(item, query, backend)
        s.views = parse_count((item.get("raw") or {}).get("view_count"))
        return s


# ── TikTok ────────────────────────────────────────────────────────────────────
class TikTok(Source):
    """Agent Reach TikTok channel (agent_reach_tiktok/): trending hashtags of the market,
    the market's trending video feed, and videos per topic — all with real view counts."""
    name, label = "tiktok", "TikTok"

    def collect(self, queries, geo, limit, log):
        sigs = []
        jobs = [("hashtags", (), {"region": geo, "limit": 30}), ("trending", (), {"region": geo, "limit": limit})]
        jobs += [("search", (q,), {"limit": limit}) for q in queries if q]
        for action, args, kw in jobs:
            try:
                env = reach.call("tiktok", action, *args, limit=kw.pop("limit"),
                                 extra=[f"--{k}={v}" for k, v in kw.items()], timeout=120)
                log(f"  ✓ TikTok [{action}/{env.get('backend')}] {args[0] if args else geo} → {len(env['items'])}")
                sigs += [self.to_signal(i, args[0] if args else "", f"{action}/{env.get('backend')}")
                         for i in env["items"]]
            except ReachError as e:
                log(f"  ✗ TikTok {action} {args[0] if args else geo}: {e}")
        return sigs

    def to_signal(self, item, query, backend):
        s = super().to_signal(item, query, backend)
        raw = item.get("raw") or {}
        if "posts" in raw:  # hashtag row
            s.views, s.posts = float(raw.get("views") or 0), float(raw.get("posts") or 0)
            s.hashtags = [raw.get("hashtag", s.title.lstrip("#")).lower()]
        else:  # video
            s.views = float(raw.get("play_count") or 0)
            s.engagement = sum(float(raw.get(k) or 0) for k in ("digg_count", "comment_count", "share_count"))
            s.hashtags = raw.get("hashtags") or s.hashtags
        return s


# ── Reddit ────────────────────────────────────────────────────────────────────
class Reddit(Source):
    name, label = "reddit", "Reddit"
    backends = ("_reach_search",)

    def _reach_search(self, *, query, geo, limit):
        if not query:
            return reach.call("reddit", "subreddit", "popular", limit=limit)["items"]
        return reach.call("reddit", "search", query, limit=limit)["items"]

    def to_signal(self, item, query, backend):
        s = super().to_signal(item, query, backend)
        s.title = re.sub(r"\s*:\s*r/\w+$", "", s.title or "")
        pts = _metric(s.text, r"([\d.,]+\s*[KkMm]?)\s*points?")
        com = _metric(s.text, r"([\d.,]+\s*[KkMm]?)\s*comments?")
        s.engagement = pts + 2 * com
        s.views = s.engagement * 20  # rough reach estimate so platforms are comparable
        return s


# ── Facebook ──────────────────────────────────────────────────────────────────
class Facebook(Source):
    name, label = "facebook", "Facebook"
    backends = ("_reach_search",)
    _PAGE_PREFIX = re.compile(r"^([^-|]{2,40}?) - ")

    def _reach_search(self, *, query, geo, limit):
        return reach.call("facebook", "search", query, limit=limit)["items"] if query else []

    def to_signal(self, item, query, backend):
        s = super().to_signal(item, query, backend)
        title = re.split(r"\s*\|\s*", s.title or "")[0].rstrip(". …")
        m = self._PAGE_PREFIX.match(title)
        if m:
            s.author = s.author or m.group(1)
            title = title[m.end():]
        s.title = title
        t = s.text
        s.engagement = sum(_metric(t, rf"([\d.,]+\s*[KkMmN]?)\s*{w}") for w in
                           ("reactions?", "likes?", "comments?", "shares?", "bình luận", "lượt thích", "lượt chia sẻ", "cảm xúc"))
        s.views = max(_metric(t, r"([\d.,]+\s*[KkMmN]?)\s*(?:views|lượt xem)"), s.engagement * 30)
        return s


# ── Google Trends (cross-platform seed) ──────────────────────────────────────
class GoogleTrends(Source):
    name, label = "google", "Google Trends"
    backends = ("_rss",)
    NS = {"ht": "https://trends.google.com/trending/rss"}

    def collect(self, queries, geo, limit, log):
        items, used = self._first_working("", geo, limit, log)
        return [self.to_signal(i, "", used) for i in items]

    def _rss(self, *, query, geo, limit):
        root = ET.fromstring(_http_get(f"https://trends.google.com/trending/rss?geo={geo.upper()}"))
        items = []
        for it in root.iter("item"):
            news = [(n.findtext("ht:news_item_title", "", self.NS), n.findtext("ht:news_item_url", "", self.NS))
                    for n in it.findall("ht:news_item", self.NS)]
            title = it.findtext("title", "")
            items.append(make_item(
                title=title,
                url=news[0][1] if news else f"https://trends.google.com/trends/explore?q={urllib.parse.quote(title)}&geo={geo}",
                published_at=it.findtext("pubDate"),
                text=" | ".join(n[0] for n in news),
                raw={"traffic": it.findtext("ht:approx_traffic", "", self.NS), "news": news}))
        return items[:max(limit, 20)]

    def to_signal(self, item, query, backend):
        s = super().to_signal(item, query, backend)
        s.views = parse_count(item["raw"]["traffic"]) * 50  # searches → rough audience
        return s


def _metric(text: str, pattern: str) -> float:
    m = re.search(pattern, text or "", re.I)
    return parse_count(m.group(1)) if m else 0


ALL = {s.name: s for s in (YouTube(), TikTok(), Reddit(), Facebook(), GoogleTrends())}


def collect_all(platforms: list, queries: list, geo: str, limit: int, log=print) -> list:
    def run(name):
        log(f"→ {ALL[name].label}")
        return ALL[name].collect(queries, geo, limit, log)

    with ThreadPoolExecutor(max_workers=len(platforms)) as ex:
        results = list(ex.map(run, platforms))
    seen, out = set(), []
    for sig in (s for r in results for s in r):
        key = sig.url or (sig.platform + sig.title)
        if key not in seen:
            seen.add(key)
            out.append(sig)
    return out
