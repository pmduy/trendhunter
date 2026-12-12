"""Virality scoring and keyword extraction across platforms.

Raw numbers aren't comparable (a TikTok hashtag has 700M views, a Reddit post 900
points), so each platform is ranked on its own scale (log + percentile → 0-100),
then a topic that shows up on several platforms gets a cross-platform bonus.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict

STOP = set("""
a an the and or of to in on for with is are was were be been it this that these those at by from as how what why
who when which your you we they i my our me vs not but so do does did can will just about into new more most
có không là và của cho với các những một này đó được khi thì mà để trong trên từ ra vào lại rất cũng như
đã sẽ đang nào gì ai sao tại vì nên hay hoặc người mình bạn anh em chị nó họ chúng ta tôi thế nhé nha ạ
video full official mv tv shorts short live review top new hot 2025 2026 2027 ngày tháng năm
""".split())
BLOCK_RE = re.compile(r"\b(xs\w{0,3}|xổ số|kqxs|lô đề|soi cầu|casino|cá cược|bet|lottery)\b", re.I)
WORD_RE = re.compile(r"[\wÀ-ỹ]+", re.UNICODE)


def _log_metric(s) -> float:
    return math.log10(1 + s.views + 30 * s.engagement + 50 * s.posts)


def _percentiles(values: list) -> list:
    if not values:
        return []
    order = sorted(values)
    n = len(values)
    return [100 * (sum(1 for o in order if o <= v) - 0.5) / n if n > 1 else 70 for v in values]


def tokens(text: str) -> list:
    words = [w.lower() for w in WORD_RE.findall(text or "")]
    return [w for w in words if w not in STOP and not w.isdigit() and len(w) > 1]


def keywords_of(sig) -> set:
    toks = tokens(sig.title)
    grams = set(toks)
    grams |= {f"{a} {b}" for a, b in zip(toks, toks[1:])}
    grams |= {f"#{h}" for h in sig.hashtags}
    return grams


def is_relevant(sig, qtoks: set) -> bool:
    blob = strip_accents(f"{sig.title} {sig.text} {' '.join(sig.hashtags)}".lower())
    return any(t in blob for t in qtoks)


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").replace("đ", "d")


def score(signals: list, queries: list) -> tuple[list, list]:
    """Fill sig.score; return (signals sorted, keyword table)."""
    by_platform = defaultdict(list)
    for s in signals:
        by_platform[s.platform].append(s)
    base = {}
    for plat, sigs in by_platform.items():
        logs = [_log_metric(s) for s in sigs]
        # mix absolute size (log) and rank inside the platform
        mx = max(logs) or 1
        for s, pct, lg in zip(sigs, _percentiles(logs), logs):
            base[id(s)] = 0.6 * pct + 0.4 * (100 * lg / mx)

    # keyword table
    kw = defaultdict(lambda: {"score": 0.0, "platforms": set(), "mentions": 0, "examples": []})
    sig_kws = {}
    for s in signals:
        ks = keywords_of(s)
        sig_kws[id(s)] = ks
        for k in ks:
            e = kw[k]
            e["score"] += base[id(s)]
            e["platforms"].add(s.platform)
            e["mentions"] += 1
            if len(e["examples"]) < 3:
                e["examples"].append(s.title)
    qtoks = {strip_accents(t) for q in queries for t in tokens(q)}
    table = []
    for k, e in kw.items():
        if e["mentions"] < 2 and not k.startswith("#"):
            continue
        cross = 1 + 0.6 * (len(e["platforms"]) - 1)
        val = e["score"] * cross * (1.15 if " " in k else 1.0)  # phrases say more than single words
        table.append({"keyword": k, "score": val, "platforms": sorted(e["platforms"]),
                      "mentions": e["mentions"], "examples": e["examples"],
                      "is_query": strip_accents(k.lstrip("#")) in qtoks})
    table.sort(key=lambda r: r["score"], reverse=True)
    top = table[0]["score"] if table else 1
    for r in table:
        r["score"] = round(100 * r["score"] / top, 1)
    kw_score = {r["keyword"]: r["score"] for r in table}

    for s in signals:
        ks = [kw_score.get(k, 0) for k in sig_kws[id(s)] if strip_accents(k.lstrip("#")) not in qtoks]
        overlap = sorted(ks, reverse=True)[:3]
        bonus = sum(overlap) / 3 if overlap else 0
        val = 0.8 * base[id(s)] + 0.2 * bonus
        if BLOCK_RE.search(s.title or ""):
            val *= 0.2  # gambling / lottery: never suggest
        elif qtoks and not s.query and not is_relevant(s, qtoks):
            val *= 0.55  # market-wide trend unrelated to the user's topic
        s.score = round(val, 1)
    signals.sort(key=lambda s: s.score, reverse=True)
    return signals, table


def human(n: float) -> str:
    for unit, div in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if n >= div:
            return f"{n / div:.1f}{unit}"
    return str(int(n))
