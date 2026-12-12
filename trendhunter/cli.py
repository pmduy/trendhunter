"""trendhunter — tìm trend đa nền tảng và gợi ý caption/keyword để đăng bài.

Ví dụ:
    python -m trendhunter scan "iphone 18" "review điện thoại" --geo VN
    python -m trendhunter scan --geo VN                 # không có chủ đề: lấy trend chung (Google Trends + TikTok)
    python -m trendhunter scan "skincare" -p tiktok,youtube --ideas 5 --no-ai
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys
import webbrowser

from . import report, scoring, sources, suggest


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def run_scan(topics, geo="VN", platforms=("youtube", "tiktok", "reddit", "facebook", "google"),
             limit=8, n_ideas=8, lang="vi", use_ai=True, out="reports", log=log):
    """Full pipeline: collect → score → suggest → write HTML/JSON. Returns dict or None."""
    plats = [p.strip() for p in platforms if p.strip() in sources.ALL]
    log(f"🔎 TrendHunter · geo={geo} · nền tảng={','.join(plats)} · chủ đề={topics or '(trend chung)'}")
    if not topics:
        # Discovery mode: seed queries from today's Google Trends for the market
        seeds = sources.ALL["google"].collect([], geo, 10, log)
        topics_for_search = [s.title for s in seeds if not re.search(r"xs|xổ số|kqxs|lottery", s.title, re.I)][:4]
        log(f"🌱 Seed từ Google Trends: {topics_for_search}")
    else:
        topics_for_search = topics

    sigs = sources.collect_all(plats, topics_for_search, geo, limit, log)
    if not sigs:
        log("Không thu được dữ liệu nào. Chạy `agent-reach doctor` để kiểm tra.")
        return None
    sigs, kws = scoring.score(sigs, topics_for_search)
    log(f"📊 {len(sigs)} tín hiệu · {len(kws)} keyword")

    ideas, writer = suggest.suggest(sigs, kws, " / ".join(topics), n_ideas, lang, use_ai, log)
    now = dt.datetime.now()
    meta = {"topic": " / ".join(topics), "geo": geo, "platforms": plats, "writer": writer,
            "generated_at": now.strftime("%Y-%m-%d %H:%M"), "seed_queries": topics_for_search}
    os.makedirs(out, exist_ok=True)
    slug = re.sub(r"[^\w]+", "-", scoring.strip_accents(meta["topic"] or "trending").lower()).strip("-")[:40]
    base = os.path.join(out, f"{now:%Y%m%d-%H%M%S}-{geo}-{slug}")
    with open(base + ".html", "w", encoding="utf-8") as f:
        f.write(report.build(meta, sigs, kws, ideas))
    with open(base + ".json", "w", encoding="utf-8") as f:
        f.write(report.to_json(meta, sigs, kws, ideas))
    log(f"✅ Xong: {os.path.basename(base)}.html")
    return {"ideas": ideas, "writer": writer, "base": base, "meta": meta}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="trendhunter", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sc = sub.add_parser("scan", help="quét trend + đề xuất caption/keyword")
    sc.add_argument("topics", nargs="*", help="chủ đề / ngách (bỏ trống = trend chung)")
    sc.add_argument("--geo", default="VN", help="mã quốc gia: VN, US, TH, ID, JP... (mặc định VN)")
    sc.add_argument("-p", "--platforms", default="youtube,tiktok,reddit,facebook,google")
    sc.add_argument("--limit", type=int, default=8, help="số kết quả mỗi truy vấn mỗi nền tảng")
    sc.add_argument("--ideas", type=int, default=8, help="số ý tưởng bài đăng")
    sc.add_argument("--lang", default="vi", help="ngôn ngữ caption (vi/en)")
    sc.add_argument("--no-ai", action="store_true", help="không dùng Claude, chỉ template")
    sc.add_argument("--out", default="reports")
    sc.add_argument("--open", action="store_true", help="mở báo cáo HTML sau khi xong")
    a = ap.parse_args(argv)

    res = run_scan(list(a.topics), a.geo, a.platforms.split(","), a.limit, a.ideas, a.lang,
                   not a.no_ai, a.out, log)
    if not res:
        return 1
    ideas, writer, base = res["ideas"], res["writer"], res["base"]

    # quick terminal summary
    print(f"\n=== TOP {len(ideas)} Ý TƯỞNG ({writer}) ===")
    for i, d in enumerate(ideas, 1):
        print(f"\n{i}. [{d['viral_potential']}/100] {d['topic']}  → {', '.join(d['best_platforms'])}")
        print(f"   Vì sao: {d['why_trending']}")
        print(f"   TikTok: {d['captions']['tiktok'].splitlines()[0]}")
        print(f"   Hashtag: {' '.join(d['hashtags'][:8])}")
        print(f"   Keyword: {', '.join(d['seo_keywords'][:6])}")
    print(f"\n📄 Báo cáo: {os.path.abspath(base)}.html\n🧾 JSON:    {os.path.abspath(base)}.json")
    if a.open:
        webbrowser.open("file://" + os.path.abspath(base + ".html"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
