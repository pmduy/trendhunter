# 🔥 TrendHunter

Tìm chủ đề đang trending trên **TikTok, YouTube, Facebook, Reddit và Google Trends**, chấm điểm khả năng viral, rồi gợi ý sẵn **caption cho từng nền tảng + hashtag + keyword SEO** để đăng bài.

Phần lấy dữ liệu dùng [Agent Reach](https://github.com/Panniantong/agent-reach): một CLI, một định dạng JSON chung cho mọi nền tảng.

## Cài đặt (một lần)

```bash
uv tool install https://github.com/Panniantong/Agent-Reach/archive/refs/tags/v1.6.0.zip
```

```bash
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
```

Muốn Claude viết caption hay hơn (không bắt buộc), đăng nhập Anthropic Console:

```bash
ant auth login   # hoặc export ANTHROPIC_API_KEY=...
```

Không có Anthropic credentials thì tool dùng template offline, vẫn chạy bình thường.

## Dùng

### Giao diện web (dễ nhất)

```bash
.venv/bin/python -m trendhunter.web
```

Mở http://localhost:8765, nhập chủ đề, bấm **Tìm trend**. Báo cáo hiện ngay bên dưới, mỗi caption có nút Copy.

### Dòng lệnh

```bash
./trend.sh "iphone 18" "review điện thoại" --geo VN --open
```

```bash
./trend.sh --geo VN --open        # không nhập chủ đề: tự lấy trend chung của thị trường
```

```bash
./trend.sh "skincare" -p tiktok,youtube --ideas 5 --lang vi --no-ai
```

| Tuỳ chọn | Ý nghĩa |
|---|---|
| `topics` | Chủ đề / ngách của bạn. Bỏ trống thì tool lấy hạt giống từ Google Trends hôm nay |
| `--geo` | Thị trường: VN, US, TH, ID, JP, … |
| `-p` | Các nền tảng: `youtube,tiktok,reddit,facebook,google` |
| `--limit` | Số kết quả cho mỗi truy vấn trên mỗi nền tảng (mặc định 8) |
| `--ideas` | Số ý tưởng bài đăng (mặc định 8) |
| `--no-ai` | Chỉ dùng template, không gọi Claude |
| `--open` | Mở báo cáo HTML khi chạy xong |

Kết quả nằm trong `reports/`: một file `.html` (có nút Copy cho từng caption) và một file `.json` (để nối vào pipeline khác).

## Cách hoạt động

```
sources.py  ─ mỗi nền tảng là 1 Source, các backend thử lần lượt (fallback, giống channel của Agent Reach)
  YouTube   : yt-dlp tìm video đăng trong tuần (có view)  → dự phòng: agent-reach youtube search
  TikTok    : channel TikTok của Agent Reach do project này viết thêm (agent_reach_tiktok/):
              hashtag trending 7 ngày + feed video trending VN + video theo chủ đề, có view thật
  Reddit    : agent-reach reddit search (điểm + số comment)
  Facebook  : agent-reach facebook search (bài công khai)
  Google    : RSS Google Trends theo quốc gia (lượt tìm kiếm)
scoring.py  ─ xếp hạng trong từng nền tảng (log view/tương tác/số bài → 0-100)
              + thưởng cho keyword xuất hiện trên nhiều nền tảng; loại trend xổ số/cờ bạc
suggest.py  ─ Claude (claude-opus-5-5, structured output) hoặc template → caption/hashtag/keyword
report.py   ─ báo cáo HTML + JSON
```

## Channel TikTok cho Agent Reach (`agent_reach_tiktok/`)

Agent Reach chưa có TikTok, nên project viết thêm một channel theo đúng API `Channel` / `Action` / `Param` của Agent Reach.
Dispatcher của Agent Reach chạy channel này như channel có sẵn: fallback giữa các backend, mã lỗi chung, timeout, tạm dừng backend lỗi, và envelope JSON `{schema_version, ok, channel, action, backend, items, meta, error}`.
Không cần đăng nhập, không cần key. Channel được gắn vào lúc chạy, không sửa file của Agent Reach đã cài.

```bash
bin/agent-reach-tiktok tiktok trending --region VN --limit 10   # video đang hot trong feed VN
bin/agent-reach-tiktok tiktok hashtags --region VN              # hashtag trending 7 ngày
bin/agent-reach-tiktok tiktok tags "skincare"                    # hashtag khớp từ khoá + tổng view
bin/agent-reach-tiktok tiktok tag saletochotnam                  # video top của 1 hashtag
bin/agent-reach-tiktok tiktok search "son môi" --limit 10         # video theo chủ đề
bin/agent-reach-tiktok tiktok read https://www.tiktok.com/@user/video/123
bin/agent-reach-tiktok channels                                  # mọi lệnh agent-reach khác vẫn dùng được
```

| Action | Backend (thứ tự fallback) | Dữ liệu |
|---|---|---|
| `trending` | tikwm | video + view/like/comment/share theo thị trường |
| `hashtags` | creative-center → web (Jina của Agent Reach) | hashtag, số bài, số view 7 ngày, ngày đỉnh |
| `tags` | tikwm | hashtag khớp từ khoá, tổng view, số creator |
| `tag` | tikwm | video top của 1 hashtag |
| `search` | tikwm | video top của các hashtag khớp từ khoá nhất |
| `read` | tikwm → yt-dlp | 1 video: caption, tác giả, ngày đăng, số liệu |

`tikwm` là API mirror công khai của bên thứ ba (không chính thức, giới hạn khoảng 1 request/giây). Channel tự giãn cách request.
Nếu một backend lỗi, Agent Reach sẽ tạm dừng nó một lúc rồi tự thử lại.

## Giới hạn cần biết

- Reddit và Facebook đang lấy qua tìm kiếm công khai (Exa), nên số liệu tương tác có thể thiếu. Muốn dữ liệu trong site đầy đủ hơn, chạy `agent-reach add reddit` / `agent-reach add facebook` rồi `agent-reach login <kênh>` (bạn tự đăng nhập trong trình duyệt riêng của Agent Reach).
- Tìm kiếm web của Agent Reach có giới hạn tần suất (`RATE_LIMITED`). Tool đã cache kết quả 1 giờ trong `.cache/` (đổi bằng biến `TRENDHUNTER_CACHE_TTL`, đơn vị giây) và gọi lần lượt từng lệnh. Nếu vẫn gặp, chờ vài phút hoặc bớt số chủ đề. Nếu đã `agent-reach add reddit` / `facebook`, khi web bị giới hạn tool sẽ tự chuyển sang trình duyệt.
- View của Reddit, Facebook và Google là **ước tính** để so được giữa các nền tảng. View YouTube và TikTok là số thật.
- `agent-reach doctor` kiểm tra tình trạng từng kênh.
