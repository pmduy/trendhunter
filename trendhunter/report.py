"""Self-contained HTML report (open in any browser) + JSON dump."""

from __future__ import annotations

import html
import json

from .scoring import human

PLAT = {"youtube": ("YouTube", "#e5484d"), "tiktok": ("TikTok", "#12a594"), "reddit": ("Reddit", "#f76b15"),
        "facebook": ("Facebook", "#3e63dd"), "google": ("Google Trends", "#8e4ec6")}

CSS = """
:root{--bg:#f7f7f5;--card:#fff;--ink:#1c1c1a;--mute:#6f6e69;--line:#e6e5e0;--acc:#2f6fed}
@media(prefers-color-scheme:dark){:root{--bg:#161615;--card:#1f1f1e;--ink:#ededeb;--mute:#a1a09a;--line:#33332f;--acc:#6e9bff}}
*{box-sizing:border-box}body{margin:0;font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:var(--bg);color:var(--ink)}
main{max-width:1100px;margin:0 auto;padding:32px 20px 80px}h1{font-size:26px;margin:0 0 4px}h2{font-size:19px;margin:40px 0 12px}
.mute{color:var(--mute)}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin:12px 0}
.pill{display:inline-block;font-size:12px;padding:2px 8px;border-radius:99px;color:#fff;margin-right:4px}
.tag{display:inline-block;font-size:13px;padding:2px 8px;border-radius:6px;background:color-mix(in srgb,var(--acc) 12%,transparent);color:var(--acc);margin:2px 4px 2px 0}
.score{font-variant-numeric:tabular-nums;font-weight:700;font-size:22px}.bar{height:6px;border-radius:3px;background:var(--line)}
.bar>i{display:block;height:100%;border-radius:3px;background:var(--acc)}
table{width:100%;border-collapse:collapse;font-size:14px}td,th{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--mute);font-weight:600}td.n{text-align:right;font-variant-numeric:tabular-nums}a{color:var(--acc);text-decoration:none}
.cap{white-space:pre-wrap;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin:4px 0 10px;position:relative}
.cap button{position:absolute;top:6px;right:6px;font-size:12px;border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:6px;padding:2px 8px;cursor:pointer}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
.stat b{display:block;font-size:22px}.row{display:flex;gap:16px;align-items:baseline;justify-content:space-between}
"""

JS = """document.querySelectorAll('.cap').forEach(c=>{const b=document.createElement('button');b.textContent='Copy';
b.onclick=()=>{navigator.clipboard.writeText(c.dataset.t);b.textContent='Đã copy ✓';setTimeout(()=>b.textContent='Copy',1200)};c.appendChild(b)})"""


def e(s) -> str:
    return html.escape(str(s or ""))


def pill(p: str) -> str:
    name, color = PLAT.get(p, (p, "#777"))
    return f'<span class="pill" style="background:{color}">{e(name)}</span>'


def cap(label: str, text: str) -> str:
    return f'<div class="mute" style="font-size:13px">{e(label)}</div><div class="cap" data-t="{e(text)}">{e(text)}</div>'


def build(meta: dict, signals: list, keywords: list, ideas: list) -> str:
    counts = {}
    for s in signals:
        counts[s.platform] = counts.get(s.platform, 0) + 1
    stats = "".join(f'<div class="stat">{pill(p)}<b>{n}</b><span class="mute">tín hiệu</span></div>' for p, n in counts.items())

    idea_html = []
    for i, d in enumerate(ideas, 1):
        c = d["captions"]
        idea_html.append(f"""<div class="card"><div class="row"><h3 style="margin:0">{i}. {e(d['topic'])}</h3>
<span class="score">{int(d.get('viral_potential', 0))}<span class="mute" style="font-size:13px">/100</span></span></div>
<div style="margin:6px 0">{''.join(pill(p) for p in d.get('best_platforms', []))} <span class="mute">· {e(d.get('content_format'))} · ⏰ {e(d.get('best_post_time'))}</span></div>
<p><b>Vì sao hot:</b> {e(d.get('why_trending'))}<br><b>Hook:</b> {e(d.get('hook'))}</p>
{cap('TikTok caption', c['tiktok'])}{cap('Facebook post', c['facebook'])}
{cap('YouTube title', c['youtube_title'])}{cap('YouTube description', c['youtube_description'])}{cap('Reddit title', c['reddit_title'])}
<div><b>Hashtags:</b> {''.join(f'<span class="tag">{e(h)}</span>' for h in d.get('hashtags', []))}</div>
<div style="margin-top:6px"><b>Keyword SEO:</b> {''.join(f'<span class="tag">{e(k)}</span>' for k in d.get('seo_keywords', []))}</div>
{cap('Copy tất cả hashtag', ' '.join(d.get('hashtags', [])))}
<div class="mute" style="font-size:13px">Nguồn: {' · '.join(f'<a href="{e(u)}" target="_blank">{e(u[:60])}</a>' for u in d.get('sources', [])[:3])}</div></div>""")

    kw_rows = "".join(
        f'<tr><td>{e(k["keyword"])}</td><td>{"".join(pill(p) for p in k["platforms"])}</td><td class="n">{k["mentions"]}</td>'
        f'<td style="width:30%"><div class="bar"><i style="width:{k["score"]}%"></i></div></td><td class="n">{k["score"]}</td></tr>'
        for k in keywords[:30])
    sig_rows = "".join(
        f'<tr><td class="n"><b>{s.score}</b></td><td>{pill(s.platform)}</td><td><a href="{e(s.url)}" target="_blank">{e(s.title[:110])}</a>'
        f'<div class="mute" style="font-size:12px">{e(s.author)} {e(s.query and "· q: " + s.query)}</div></td>'
        f'<td class="n">{human(s.views)}</td><td class="n">{human(s.engagement) if s.engagement else "–"}</td>'
        f'<td class="n">{human(s.posts) if s.posts else "–"}</td></tr>' for s in signals[:60])

    return f"""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TrendHunter — {e(meta['topic'] or 'Trending')} ({e(meta['geo'])})</title><style>{CSS}</style></head><body><main>
<h1>🔥 TrendHunter — {e(meta['topic'] or 'Trending tổng hợp')}</h1>
<div class="mute">Thị trường {e(meta['geo'])} · {e(meta['generated_at'])} · caption bởi {e(meta['writer'])} · dữ liệu qua Agent Reach + yt-dlp</div>
<h2>Nguồn đã quét</h2><div class="grid">{stats}</div>
<h2>💡 Đề xuất bài đăng (caption + keyword)</h2>{''.join(idea_html) or '<p class="mute">Không có đề xuất.</p>'}
<h2>🔑 Keyword đang lên (gộp đa nền tảng)</h2><div class="card"><table><tr><th>Keyword</th><th>Nền tảng</th><th class="n">Lần xuất hiện</th><th></th><th class="n">Điểm</th></tr>{kw_rows}</table></div>
<h2>📈 Nội dung trending (xếp theo điểm viral)</h2><div class="card"><table><tr><th class="n">Điểm</th><th>Nền tảng</th><th>Nội dung</th><th class="n">View</th><th class="n">Tương tác</th><th class="n">Bài đăng</th></tr>{sig_rows}</table></div>
<p class="mute" style="font-size:13px">Điểm viral 0-100: xếp hạng trong từng nền tảng (log view/tương tác/số bài) + thưởng khi keyword xuất hiện trên nhiều nền tảng.
Reddit/Facebook lấy qua tìm kiếm công khai nên số liệu có thể thiếu; số view Reddit/Google là ước tính.</p>
</main><script>{JS}</script></body></html>"""


def to_json(meta, signals, keywords, ideas) -> str:
    return json.dumps({"meta": meta, "ideas": ideas, "keywords": keywords[:50],
                       "signals": [s.to_dict() for s in signals]}, ensure_ascii=False, indent=2)
