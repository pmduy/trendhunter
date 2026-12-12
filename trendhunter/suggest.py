"""Turn ranked trends into post ideas: caption per platform + hashtags + SEO keywords.

With Anthropic credentials (ANTHROPIC_API_KEY or `ant auth login`) Claude writes the
ideas; otherwise an offline template engine does it so the tool always works.
"""

from __future__ import annotations

import json
import os
import random

from .scoring import human

MODEL = "claude-opus-5-5"

IDEA_SCHEMA = {
    "type": "object",
    "properties": {
        "ideas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string"},
                    "why_trending": {"type": "string"},
                    "viral_potential": {"type": "integer"},
                    "best_platforms": {"type": "array", "items": {"type": "string"}},
                    "content_format": {"type": "string"},
                    "hook": {"type": "string"},
                    "captions": {
                        "type": "object",
                        "properties": {
                            "tiktok": {"type": "string"},
                            "facebook": {"type": "string"},
                            "youtube_title": {"type": "string"},
                            "youtube_description": {"type": "string"},
                            "reddit_title": {"type": "string"},
                        },
                        "required": ["tiktok", "facebook", "youtube_title", "youtube_description", "reddit_title"],
                        "additionalProperties": False,
                    },
                    "hashtags": {"type": "array", "items": {"type": "string"}},
                    "seo_keywords": {"type": "array", "items": {"type": "string"}},
                    "best_post_time": {"type": "string"},
                    "sources": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["topic", "why_trending", "viral_potential", "best_platforms", "content_format",
                             "hook", "captions", "hashtags", "seo_keywords", "best_post_time", "sources"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["ideas"],
    "additionalProperties": False,
}

SYSTEM = """Bạn là chiến lược gia nội dung mạng xã hội (TikTok, Facebook, YouTube, Reddit).
Bạn nhận dữ liệu trending THẬT vừa thu thập (kèm số view/tương tác và điểm viral 0-100).
Nhiệm vụ: chọn các chủ đề có khả năng nhiều view nhất cho người dùng đăng bài, và viết sẵn caption.
Quy tắc:
- Chỉ dựa vào dữ liệu được cung cấp; why_trending phải nhắc con số/nền tảng cụ thể từ dữ liệu.
- Caption đúng văn phong từng nền tảng: TikTok ngắn, hook 1 dòng đầu, có CTA; Facebook kể chuyện 3-5 dòng, câu hỏi kéo comment;
  YouTube title ≤ 70 ký tự chứa keyword chính, description 2-3 câu chứa keyword; Reddit title tự nhiên, không giật tít, không hashtag.
- hashtags: 5-10 cái, trộn hashtag trending có trong dữ liệu + hashtag ngách; bắt đầu bằng #.
- seo_keywords: 5-10 cụm từ người dùng thật sẽ gõ tìm kiếm.
- Không bịa sự kiện, không nêu đích danh cá nhân bình thường, tránh chủ đề nhạy cảm/tin giả. Bỏ qua trend cờ bạc/xổ số.
- sources: URL lấy từ dữ liệu.
- Viết bằng ngôn ngữ: {lang}."""


def _has_claude() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return os.path.isdir(os.path.expanduser("~/.config/anthropic"))


def _digest(signals: list, keywords: list, n_items: int = 40) -> str:
    rows = []
    for s in signals[:n_items]:
        rows.append({"platform": s.platform, "score": s.score, "title": s.title, "url": s.url,
                     "views": human(s.views), "engagement": human(s.engagement),
                     "posts": human(s.posts) if s.posts else None, "hashtags": s.hashtags[:6],
                     "snippet": (s.text or "")[:160]})
    kws = [{"keyword": k["keyword"], "score": k["score"], "platforms": k["platforms"]} for k in keywords[:40]]
    return json.dumps({"top_items": rows, "top_keywords": kws}, ensure_ascii=False)


def with_claude(signals, keywords, topic: str, n: int, lang: str) -> list:
    import anthropic

    client = anthropic.Anthropic()
    user = (f"Chủ đề/ngách người dùng quan tâm: {topic or '(không giới hạn — tìm trend chung)'}\n"
            f"Hãy đề xuất {n} ý tưởng bài đăng, xếp theo khả năng viral giảm dần.\n\nDỮ LIỆU:\n"
            + _digest(signals, keywords))
    resp = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=SYSTEM.replace("{lang}", lang),
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": IDEA_SCHEMA}},
        messages=[{"role": "user", "content": user}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("Claude response was cut off (max_tokens)")
    text = next(b.text for b in resp.content if b.type == "text")
    return json.loads(text)["ideas"]


# ── offline fallback ──────────────────────────────────────────────────────────
HOOKS = [
    "Không ai nói cho bạn biết điều này về {t} 👀",
    "{t} đang hot thật sự — đây là lý do",
    "Mình đã thử {t} và đây là kết quả",
    "3 điều phải biết về {t} trước khi quá muộn",
    "Sự thật đằng sau trend {t} 🔥",
]
TIMES = {"tiktok": "19:00–22:00", "facebook": "11:30–13:00 hoặc 20:00–21:30",
         "youtube": "17:00–20:00 (Shorts: 12:00 & 20:00)", "reddit": "20:00–23:00 giờ VN (sáng sớm giờ Mỹ)",
         "google": "Đăng sớm nhất có thể — trend tìm kiếm sống 24-48h"}


def _tagify(s: str) -> str:
    return "#" + "".join(ch for ch in s.lower() if ch.isalnum())


def offline(signals, keywords, topic: str, n: int, lang: str = "vi") -> list:
    random.seed(7)
    ideas, used = [], set()
    q = {w for w in topic.lower().replace("/", " ").split() if len(w) > 1}
    trending_tags = [k["keyword"] for k in keywords if k["keyword"].startswith("#")
                     and (not q or any(w in " ".join(k["examples"]).lower() for w in q))][:8]
    for s in signals:
        if len(ideas) >= n:
            break
        key = (s.hashtags[0] if s.platform == "tiktok" and s.hashtags else s.title.lower()[:40])
        if key in used or s.score < 1:
            continue
        used.add(key)
        t = s.title.strip()
        short = t if len(t) <= 60 else t[:57] + "…"
        related = [k["keyword"] for k in keywords
                   if not k["keyword"].startswith("#") and any(w in t.lower() for w in k["keyword"].split())][:6]
        seo = list(dict.fromkeys(([topic] if topic else []) + related + [short.lower()]))[:8]
        tags = list(dict.fromkeys(t.lower() for t in [f"#{h}" for h in s.hashtags[:4]] + [_tagify(w) for w in seo[:3]]
                                  + trending_tags[:2] + ["#xuhuong", "#fyp"]))[:10]
        hook = random.choice(HOOKS).format(t=short)
        plats = ["tiktok", "facebook", "youtube"] if s.platform in ("tiktok", "google") else \
            [s.platform] + [p for p in ("tiktok", "facebook", "youtube") if p != s.platform][:2]
        ideas.append({
            "topic": short,
            "why_trending": f"{s.platform}: {human(s.views)} lượt xem/ước tính"
                            + (f", {human(s.posts)} bài đăng" if s.posts else "")
                            + (f", {human(s.engagement)} tương tác" if s.engagement else "")
                            + f" — điểm viral {s.score}/100",
            "viral_potential": int(s.score),
            "best_platforms": plats,
            "content_format": "Video dọc 15-45s (TikTok/Reels/Shorts) + bài viết ngắn FB",
            "hook": hook,
            "captions": {
                "tiktok": f"{hook}\n👉 Xem tới cuối nhé! Bạn nghĩ sao? {' '.join(tags[:5])}",
                "facebook": f"{hook}\n\nDạo này ai cũng nhắc tới {short}. Mình tổng hợp nhanh những gì bạn cần biết 👇\n\n"
                            f"Bạn đứng về phía nào? Comment cho mình biết nhé! {' '.join(tags[:3])}",
                "youtube_title": (f"{short} — Sự thật bạn cần biết" if len(short) < 45 else short)[:70],
                "youtube_description": f"Tất cả về {short}. Trong video này: {', '.join(seo[:4])}. "
                                       f"Đăng ký kênh để cập nhật trend mới nhất!",
                "reddit_title": f"What do you think about {short}?" if lang != "vi" else f"Mọi người nghĩ sao về {short}?",
            },
            "hashtags": tags,
            "seo_keywords": seo,
            "best_post_time": TIMES.get(plats[0], TIMES["tiktok"]),
            "sources": [s.url] if s.url else [],
        })
    return ideas


def suggest(signals, keywords, topic: str = "", n: int = 8, lang: str = "vi", use_ai: bool = True, log=print):
    if use_ai and _has_claude():
        try:
            log(f"✍️  Claude ({MODEL}) đang viết caption…")
            return with_claude(signals, keywords, topic, n, lang), "claude"
        except Exception as e:  # noqa: BLE001
            log(f"  Claude lỗi ({e}); dùng template offline")
    else:
        log("✍️  Không thấy Anthropic credentials → dùng template offline")
    return offline(signals, keywords, topic, n, lang), "template"
