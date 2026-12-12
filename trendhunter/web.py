"""Local web UI: python -m trendhunter.web  →  http://localhost:8765

Form → background scan (live log) → report shown inline. Standard library only.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .cli import run_scan

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORTS = os.path.join(ROOT, "reports")
JOBS: dict = {}

PAGE = r"""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TrendHunter</title><style>
:root{--bg:#f7f7f5;--card:#fff;--ink:#1c1c1a;--mute:#6f6e69;--line:#e6e5e0;--acc:#2f6fed}
@media(prefers-color-scheme:dark){:root{--bg:#161615;--card:#1f1f1e;--ink:#ededeb;--mute:#a1a09a;--line:#33332f;--acc:#6e9bff}}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:var(--bg);color:var(--ink)}
header{max-width:1100px;margin:0 auto;padding:24px 20px 8px}h1{margin:0;font-size:24px}
form{max-width:1100px;margin:0 auto;padding:0 20px;display:grid;gap:12px;grid-template-columns:1fr 110px 110px 130px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}
label{font-size:13px;color:var(--mute);display:block;margin-bottom:4px}
input,select{width:100%;padding:9px 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--ink);font:inherit}
.plats{grid-column:1/-1;display:flex;gap:16px;flex-wrap:wrap;align-items:center}.plats label{display:flex;gap:6px;align-items:center;color:var(--ink);margin:0;font-size:14px}
.plats input{width:auto}
button{background:var(--acc);color:#fff;border:0;border-radius:8px;padding:10px 18px;font:600 15px inherit;cursor:pointer;margin-left:auto}
button:disabled{opacity:.5;cursor:wait}
#log{max-width:1100px;margin:14px auto 0;padding:0 20px;font:12.5px/1.5 ui-monospace,Menlo,monospace;color:var(--mute);white-space:pre-wrap}
#log:empty{display:none}
iframe{display:block;width:100%;border:0;min-height:80vh;margin-top:10px}
#hist{max-width:1100px;margin:10px auto;padding:0 20px;font-size:13px;color:var(--mute)}#hist a{color:var(--acc);margin-right:12px;text-decoration:none}
@media(max-width:700px){form{grid-template-columns:1fr 1fr}}
</style></head><body>
<header><h1>🔥 TrendHunter</h1><div style="color:var(--mute)">Tìm trend TikTok · YouTube · Facebook · Reddit · Google → gợi ý caption + keyword</div></header>
<form id="f" class="card" style="margin-top:12px">
 <div><label>Chủ đề / ngách (cách nhau bởi dấu phẩy, bỏ trống = trend chung)</label><input name="topics" placeholder="vd: iphone 18, skincare, review đồ ăn"></div>
 <div><label>Thị trường</label><select name="geo">
  <option>VN</option><option>US</option><option>TH</option><option>ID</option><option>JP</option><option>PH</option><option>MY</option><option>GB</option></select></div>
 <div><label>Số ý tưởng</label><input name="ideas" type="number" value="6" min="1" max="15"></div>
 <div><label>Kết quả / nền tảng</label><input name="limit" type="number" value="6" min="2" max="20"></div>
 <div class="plats">
  <label><input type="checkbox" name="p" value="tiktok" checked>TikTok</label>
  <label><input type="checkbox" name="p" value="youtube" checked>YouTube</label>
  <label><input type="checkbox" name="p" value="facebook" checked>Facebook</label>
  <label><input type="checkbox" name="p" value="reddit" checked>Reddit</label>
  <label><input type="checkbox" name="p" value="google" checked>Google Trends</label>
  <button id="go">Tìm trend</button>
 </div>
</form>
<div id="log"></div>
<div id="hist"></div>
<div style="max-width:1100px;margin:0 auto;padding:0 20px"><iframe id="out" hidden></iframe></div>
<script>
const $=s=>document.querySelector(s);
async function hist(){const r=await fetch('/api/reports');const l=await r.json();
 $('#hist').innerHTML=l.length?'Báo cáo trước: '+l.slice(0,8).map(n=>`<a href="#" data-n="${n}">${n.replace('.html','')}</a>`).join(''):'';
 $('#hist').querySelectorAll('a').forEach(a=>a.onclick=e=>{e.preventDefault();show('/reports/'+a.dataset.n)})}
function show(u){const f=$('#out');f.hidden=false;f.src=u;f.onload=()=>{f.style.height=(f.contentDocument.body.scrollHeight+40)+'px'}}
$('#f').onsubmit=async e=>{e.preventDefault();const fd=new FormData(e.target);
 const body={topics:fd.get('topics').split(',').map(s=>s.trim()).filter(Boolean),geo:fd.get('geo'),
  ideas:+fd.get('ideas'),limit:+fd.get('limit'),platforms:fd.getAll('p')};
 if(!body.platforms.length){alert('Chọn ít nhất 1 nền tảng');return}
 $('#go').disabled=true;$('#go').textContent='Đang quét…';$('#log').textContent='';$('#out').hidden=true;
 const {id}=await (await fetch('/api/scan',{method:'POST',body:JSON.stringify(body)})).json();
 const t=setInterval(async()=>{const j=await (await fetch('/api/job?id='+id)).json();$('#log').textContent=j.log.join('\n');
  if(j.done){clearInterval(t);$('#go').disabled=false;$('#go').textContent='Tìm trend';
   if(j.report){show('/reports/'+j.report);hist()}}},1000)};
hist();
</script></body></html>"""


def _job(job_id, params):
    job = JOBS[job_id]
    try:
        res = run_scan(params.get("topics") or [], params.get("geo", "VN"), params.get("platforms") or [],
                       int(params.get("limit", 6)), int(params.get("ideas", 6)), "vi", False, REPORTS,
                       log=job["log"].append)
        if res:
            job["report"] = os.path.basename(res["base"]) + ".html"
    except Exception as e:  # noqa: BLE001
        job["log"].append(f"❌ Lỗi: {e}")
    job["done"] = True


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if u.path == "/api/job":
            job = JOBS.get(parse_qs(u.query).get("id", [""])[0])
            return self._send(200 if job else 404, json.dumps(job or {}, ensure_ascii=False))
        if u.path == "/api/reports":
            files = sorted((f for f in os.listdir(REPORTS) if f.endswith(".html")), reverse=True) \
                if os.path.isdir(REPORTS) else []
            return self._send(200, json.dumps(files))
        if u.path.startswith("/reports/"):
            name = os.path.basename(u.path)
            path = os.path.join(REPORTS, name)
            if name.endswith((".html", ".json")) and os.path.isfile(path):
                ctype = "text/html; charset=utf-8" if name.endswith(".html") else "application/json; charset=utf-8"
                with open(path, "rb") as f:
                    return self._send(200, f.read(), ctype)
        self._send(404, "{}")

    def do_POST(self):
        if urlparse(self.path).path != "/api/scan":
            return self._send(404, "{}")
        params = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        job_id = uuid.uuid4().hex[:8]
        JOBS[job_id] = {"log": [], "done": False, "report": None}
        threading.Thread(target=_job, args=(job_id, params), daemon=True).start()
        self._send(200, json.dumps({"id": job_id}))

    def log_message(self, *a):
        pass


def main():
    port = int(os.environ.get("PORT", "8765"))
    print(f"TrendHunter UI → http://localhost:{port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()


if __name__ == "__main__":
    main()
