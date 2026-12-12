# -*- coding: utf-8 -*-
"""TikTok channel for Agent Reach — Vietnam-first, no login.

Written against Agent Reach's own Channel / Action / Param API, so the Agent Reach
dispatcher runs it like any built-in channel: ordered backends with fallback,
error codes (RATE_LIMITED, PLATFORM_BLOCKED…), timeouts and the unified envelope
    {schema_version, ok, channel, action, backend, items, meta, error}

    agent-reach-tiktok tiktok trending  [--region VN] [--limit 10]   # videos hot right now
    agent-reach-tiktok tiktok hashtags  [--region VN] [--limit 30]   # trending hashtags, 7 days
    agent-reach-tiktok tiktok tags      <keyword> [--limit 10]       # hashtags matching a keyword
    agent-reach-tiktok tiktok tag       <hashtag> [--limit 10]       # top videos of a hashtag
    agent-reach-tiktok tiktok search    <keyword> [--limit 10]       # videos about a keyword
    agent-reach-tiktok tiktok read      <video url>                  # one video with stats

Backends
  tikwm            public TikTok mirror API (play/like/comment/share counts, region feeds)
  creative-center  TikTok Creative Center trending-hashtag table, read via tokconnect.com
  web              Agent Reach's own Web channel (Jina reader) as fallback for the table
  yt-dlp           single video metadata straight from tiktok.com
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
import urllib.parse
from html import unescape

from agent_reach.channels.base import Action, Channel, Param
from agent_reach.runtime.result import (
    BAD_INPUT,
    NOT_FOUND,
    PLATFORM_BLOCKED,
    RATE_LIMITED,
    UPSTREAM_BROKEN,
    ReachError,
    make_item,
    unix_to_iso,
)
from agent_reach.runtime.run import http_request

_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
_TIKWM = "https://www.tikwm.com/api/"
_TIKWM_GAP = 1.1  # the free API allows about one request per second
_tikwm_lock = threading.Lock()
_tikwm_last = [0.0]

# market code -> tokconnect slug (TikTok Creative Center trending list per market)
MARKETS = {
    "VN": "vietnam", "TH": "thailand", "ID": "indonesia", "MY": "malaysia", "PH": "philippines",
    "JP": "japan", "GB": "uk", "UK": "uk", "DE": "germany", "FR": "france", "ES": "spain",
    "IT": "italy", "BR": "brazil", "MX": "mexico", "US": "",
}
_HTML_ROW = re.compile(
    r'<tr><td class="rank">(\d+)</td><td class="tag"><a[^>]*href="([^"]+)"[^>]*><strong>#([^<]+)</strong>(.*?)</td>'
    r'<td[^>]*data-label="Posts">([^<]+)</td><td[^>]*data-label="Views">([^<]+)</td>'
    r'<td data-label="Peak day">([^<]*)</td>',
    re.S,
)
_MD_ROW = re.compile(
    r"^\|\s*(\d+)\s*\|\s*\[\*\*#([^*]+)\*\*\]\(([^)]+)\)([^|]*)\|\s*([\d,.]+[KMB]?)\s*\|\s*([\d,.]+[KMB]?)\s*\|\s*([^|]*)\|",
    re.M,
)
_VIDEO_URL = re.compile(r"tiktok\.com/(@[\w.-]+)/video/(\d+)")


# ── helpers ──────────────────────────────────────────────────────────────────
def _tikwm(path: str, timeout: float, **form) -> dict:
    """POST to tikwm and return `data`, mapping its failures to Reach error codes."""
    with _tikwm_lock:
        wait = _TIKWM_GAP - (time.monotonic() - _tikwm_last[0])
        if wait > 0:
            time.sleep(wait)
        try:
            body = http_request(
                _TIKWM + path, timeout=timeout, data=urllib.parse.urlencode(form).encode(),
                headers={"User-Agent": _UA, "Content-Type": "application/x-www-form-urlencoded"},
            )
        finally:
            _tikwm_last[0] = time.monotonic()
    text = body.decode("utf-8", "replace")
    if text.lstrip().startswith("<"):
        raise ReachError(PLATFORM_BLOCKED, f"tikwm {path}: anti-bot challenge page",
                         hint="This tikwm endpoint is behind a browser check right now; other actions still work.")
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        raise ReachError(UPSTREAM_BROKEN, f"tikwm {path}: not JSON") from None
    if doc.get("code") != 0:
        msg = str(doc.get("msg") or "error")
        if "limit" in msg.lower():
            raise ReachError(RATE_LIMITED, f"tikwm: {msg}")
        if "not found" in msg.lower() or "url parsing" in msg.lower():
            raise ReachError(NOT_FOUND, f"tikwm: {msg}")
        raise ReachError(UPSTREAM_BROKEN, f"tikwm: {msg}")
    return doc.get("data") or {}


def _hashtags(text: str) -> list:
    return list(dict.fromkeys(t.lower() for t in re.findall(r"#([\wÀ-ỹ]+)", text or "")))


def _int(x) -> int:
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return 0


def _video_item(v: dict) -> dict:
    author = v.get("author") or {}
    uid = author.get("unique_id") or ""
    vid = v.get("video_id") or v.get("id") or v.get("aweme_id")
    title = (v.get("title") or "").strip()
    return make_item(
        title=title[:150] or f"TikTok video {vid}",
        url=f"https://www.tiktok.com/@{uid}/video/{vid}" if uid and vid else None,
        author=f"@{uid}" if uid else author.get("nickname"),
        published_at=unix_to_iso(v.get("create_time")),
        text=title,
        raw={
            "id": vid,
            "region": v.get("region"),
            "duration": _int(v.get("duration")),
            "play_count": _int(v.get("play_count")),
            "digg_count": _int(v.get("digg_count")),
            "comment_count": _int(v.get("comment_count")),
            "share_count": _int(v.get("share_count")),
            "collect_count": _int(v.get("collect_count")),
            "hashtags": _hashtags(title),
            "music": (v.get("music_info") or {}).get("title"),
            "author_nickname": author.get("nickname"),
            "cover": v.get("cover"),
        },
    )


def _count(s: str) -> int:
    s = s.strip().replace(",", "")
    mult = {"K": 1e3, "M": 1e6, "B": 1e9}.get(s[-1:].upper(), 1)
    try:
        return int(float(s.rstrip("KMBkmb")) * mult)
    except ValueError:
        return 0


def _hashtag_item(rank, link, tag, flags, posts, views, peak, source) -> dict:
    flags = re.sub(r"<[^>]+>", " ", unescape(flags or "")).strip()
    return make_item(
        title=f"#{tag}",
        url=link,
        text=f"#{tag}: {posts} posts, {views} views in 7 days, peak {peak.strip()}" + (f" ({flags})" if flags else ""),
        raw={"rank": int(rank), "hashtag": tag, "posts": _count(posts), "views": _count(views),
             "peak_day": peak.strip(), "flags": flags, "source": source},
    )


def _market(region: str) -> str:
    code = (region or "VN").upper()
    if code not in MARKETS:
        raise ReachError(BAD_INPUT, f"region must be one of {', '.join(sorted(MARKETS))}")
    return code


# ── channel ──────────────────────────────────────────────────────────────────
class TikTokChannel(Channel):
    name = "tiktok"
    description = "TikTok trending videos, hashtags and search (VN-first, no login)"
    level = "default"  # needs no tool, key or login

    actions = (
        Action(
            "trending",
            "Videos trending right now in a market's feed, with view/like/comment/share counts",
            (Param("region", "market code, e.g. VN, TH, ID, US", required=False, default="VN"),
             Param("limit", "max videos", required=False, type=int, default=10)),
            (("tikwm", "_tikwm_trending"),),
            live_test={"region": "VN", "limit": 2},
        ),
        Action(
            "hashtags",
            "Trending hashtags of the last 7 days in a market (TikTok Creative Center list)",
            (Param("region", "market code, e.g. VN", required=False, default="VN"),
             Param("limit", "max hashtags", required=False, type=int, default=30)),
            (("creative-center", "_cc_hashtags"), ("web", "_web_hashtags")),
            live_test={"region": "VN", "limit": 3},
        ),
        Action(
            "tags",
            "Hashtags matching a keyword, with total views and creators",
            (Param("query", "keyword, e.g. skincare"),
             Param("limit", "max hashtags", required=False, type=int, default=10)),
            (("tikwm", "_tikwm_tags"),),
            live_test={"query": "skincare", "limit": 2},
        ),
        Action(
            "tag",
            "Top videos of one hashtag",
            (Param("name", "hashtag without #"),
             Param("limit", "max videos", required=False, type=int, default=10)),
            (("tikwm", "_tikwm_tag_videos"),),
            live_test={"name": "skincare", "limit": 2},
        ),
        Action(
            "search",
            "Videos about a keyword (top videos of the best-matching hashtags)",
            (Param("query", "what to search for"),
             Param("limit", "max videos", required=False, type=int, default=10)),
            (("tikwm", "_tikwm_search"),),
            live_test={"query": "skincare", "limit": 2},
        ),
        Action(
            "read",
            "One video: caption, author, date and counts",
            (Param("target", "tiktok.com video link"),),
            (("tikwm", "_tikwm_read"), ("yt-dlp", "_ytdlp_read")),
            live_test={"target": "https://www.tiktok.com/@scout2015/video/6718335390845095173"},
        ),
    )

    def can_handle(self, url: str) -> bool:
        from agent_reach.utils.url import host_matches

        return host_matches(url, "tiktok.com", "vt.tiktok.com", "vm.tiktok.com")

    # trending ---------------------------------------------------------------
    def _tikwm_trending(self, *, region: str, limit: int, timeout: float) -> list:
        code = _market(region)
        out, seen = [], set()
        for _ in range(3):  # the feed returns a handful per call; it rotates between calls
            data = _tikwm("feed/list", timeout, region=code, count=min(limit, 20))
            for v in data if isinstance(data, list) else []:
                vid = v.get("video_id")
                if vid not in seen and not v.get("is_ad"):
                    seen.add(vid)
                    out.append(_video_item(v))
            if len(out) >= limit:
                break
        out.sort(key=lambda i: i["raw"]["play_count"] or 0, reverse=True)
        return out[:limit]

    # hashtags ---------------------------------------------------------------
    @staticmethod
    def _cc_url(region: str) -> str:
        slug = MARKETS[_market(region)]
        return f"https://tokconnect.com/trends/{slug + '/' if slug else ''}"

    def _cc_hashtags(self, *, region: str, limit: int, timeout: float) -> list:
        url = self._cc_url(region)
        page = http_request(url, timeout=timeout, headers={"User-Agent": _UA}).decode("utf-8", "replace")
        rows = _HTML_ROW.findall(page)
        if not rows:
            raise ReachError(UPSTREAM_BROKEN, "trending table not found in page (layout changed?)")
        return [_hashtag_item(r, link, tag, flags, posts, views, peak, url)
                for r, link, tag, flags, posts, views, peak in rows][:limit]

    def _web_hashtags(self, *, region: str, limit: int, timeout: float) -> list:
        from agent_reach.channels import get_channel

        url = self._cc_url(region)
        text = get_channel("web")._jina_read(target=url, timeout=timeout)[0]["text"] or ""  # type: ignore[union-attr]
        rows = _MD_ROW.findall(text)
        if not rows:
            raise ReachError(UPSTREAM_BROKEN, "trending table not found in page text")
        return [_hashtag_item(r, link, tag, flags, posts, views, peak, url)
                for r, tag, link, flags, posts, views, peak in rows][:limit]

    # keyword → hashtags → videos ------------------------------------------
    def _tags(self, query: str, limit: int, timeout: float) -> list:
        q = query.strip().lstrip("#")
        if not q:
            raise ReachError(BAD_INPUT, "query is empty")
        data = _tikwm("challenge/search", timeout, keywords=q, count=max(limit, 5), cursor=0)
        return data.get("challenge_list") or []

    def _tikwm_tags(self, *, query: str, limit: int, timeout: float) -> list:
        items = []
        for c in self._tags(query, limit, timeout)[:limit]:
            name = c.get("cha_name") or ""
            items.append(make_item(
                title=f"#{name}",
                url=f"https://www.tiktok.com/tag/{urllib.parse.quote(name)}",
                text=f"#{name}: {c.get('view_count', 0):,} total views, {c.get('user_count', 0):,} creators"
                     + (f". {c['desc']}" if c.get("desc") else ""),
                raw={"id": c.get("id"), "hashtag": name, "views": c.get("view_count"),
                     "creators": c.get("user_count"), "is_commerce": c.get("is_commerce")},
            ))
        return items

    def _videos_of(self, challenge_id: str, count: int, timeout: float) -> list:
        data = _tikwm("challenge/posts", timeout, challenge_id=challenge_id, count=min(count, 30), cursor=0)
        return [_video_item(v) for v in data.get("videos") or []]

    def _tikwm_tag_videos(self, *, name: str, limit: int, timeout: float) -> list:
        tag = name.strip().lstrip("#").lower()
        match = next((c for c in self._tags(tag, 5, timeout) if (c.get("cha_name") or "").lower() == tag), None)
        if not match:
            raise ReachError(NOT_FOUND, f"hashtag #{tag} not found")
        return self._videos_of(match["id"], limit, timeout)[:limit]

    def _tikwm_search(self, *, query: str, limit: int, timeout: float) -> list:
        tags = self._tags(query, 5, timeout)
        if not tags:
            raise ReachError(NOT_FOUND, f"nothing on TikTok matches '{query}'")
        out, seen = [], set()
        for c in tags[:3]:  # best-matching hashtags first
            for item in self._videos_of(c["id"], limit, timeout):
                if item["url"] not in seen:
                    seen.add(item["url"])
                    item["raw"]["via_hashtag"] = c.get("cha_name")
                    out.append(item)
            if len(out) >= limit * 2:
                break
        out.sort(key=lambda i: i["raw"]["play_count"] or 0, reverse=True)
        return out[:limit]

    # read -------------------------------------------------------------------
    def _check_url(self, target: str) -> str:
        t = str(target).strip()
        if not self.can_handle(t if "://" in t else f"https://{t}"):
            raise ReachError(BAD_INPUT, "target must be a tiktok.com video link")
        return t

    def _tikwm_read(self, *, target: str, timeout: float) -> list:
        data = _tikwm("", timeout, url=self._check_url(target), hd=0)
        return [_video_item(data)]

    def _ytdlp_read(self, *, target: str, timeout: float) -> list:
        from agent_reach.runtime.run import run_cmd

        url = self._check_url(target)
        out = run_cmd([sys.executable, "-m", "yt_dlp", "--no-warnings", "--dump-json", "--skip-download", url],
                      timeout=timeout, label="yt-dlp")
        d = json.loads(out.splitlines()[-1])
        return [make_item(
            title=(d.get("description") or d.get("title") or "")[:150],
            url=d.get("webpage_url"),
            author=f"@{d['uploader']}" if d.get("uploader") else d.get("channel"),
            published_at=unix_to_iso(d.get("timestamp")),
            text=d.get("description"),
            raw={"id": d.get("id"), "duration": d.get("duration"), "play_count": d.get("view_count"),
                 "digg_count": d.get("like_count"), "comment_count": d.get("comment_count"),
                 "share_count": d.get("repost_count"), "hashtags": _hashtags(d.get("description") or "")},
        )]
