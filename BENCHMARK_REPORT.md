# Benchmark & Observability Report — Day 14

> Mọi con số lấy từ report JSON / CSV / screenshot thật trong repo (`reports/`, `benchmark-results/`, `screenshots/`), không ước lượng.

**Họ tên:** Do Duc Duan — 2A202603590
**Ngày chạy:** 2026-11-27 (Bước 1, develop) · Bước 2 (production): *CP8 — chưa chạy*
**Môi trường:** Laptop Windows 11, Intel Core i5-12500H (16 luồng), RAM 15.7 GB, Python 3.12 (Windows). Agent develop chạy 1 process uvicorn; `load_test.py` chạy trên **cùng máy**. Docker Desktop 29.9.3 (WSL2) cho Bước 2.

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | < **500** ms | Mock LLM mất 120–180 ms/call + retrieval ~20 ms, nên request bình thường ~200 ms. 500 ms chừa ~2.5× cho hàng đợi khi có tải mà người dùng chat vẫn thấy "tức thì". Đặt theo p95 (không theo average) để bắt được tail latency (mục 2.2) |
| Error rate `/ask` | < **2** % | Upstream LLM lỗi ngẫu nhiên ~1% (`MOCK_ERROR_RATE=0.01`), đo được 0.67–1.67%. 2% là error budget đủ chứa lỗi upstream bình thường; vượt 2% nghĩa là có sự cố thật. Alert đặt lỏng hơn (5% trong 1 phút) để tránh báo động vì spike ngắn |
| Accuracy trên golden dataset | ≥ **85** % (CI), mục tiêu 100% | 23 câu: 85% ≈ sai tối đa 3 câu. Ngưỡng CI 85% chặn bản tệ hẳn (v1 chỉ 4.3%); cộng với điều kiện **không regression** so với baseline để không câu nào đang đúng bị sai đi. Bản đã sửa KB đạt 100% nên dùng `--min-accuracy 1.0` khi so với nó |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2)

Lệnh: `python load_test.py --url http://localhost:8002 --requests 300 --concurrency <c> --out reports/load_v2_c<c>.json` (`MOCK_SLOW_RATE` mặc định 0.03).

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO |
|---|---|---|---|---|---|---|
| 1 | 3.91 | 203.4 | 236.3 | 1719.2 | 1.00% (3 × 503) | ✅ PASS |
| 10 | 33.35 | 201.0 | 466.8 | 1734.9 | 1.00% (3 × 503) | ✅ PASS |
| 50 | 91.45 | 216.7 | 568.3 | 1780.6 | 0.67% (2 × 503) | ❌ FAIL (p95) |
| 100 | 44.53 | 774.8 | 4060.3 | 4460.4 | 0.67% (2 × 503) | ❌ FAIL (p95) |

File: `reports/load_v2_c1.json`, `load_v2_c10.json`, `load_v2_c50.json`, `load_v2_c100.json`.

**Nhận xét:** RPS **gần tuyến tính ở mức thấp** rồi **bão hoà và sụt**:

- c = 1 → 10: RPS ×8.5 (3.91 → 33.35), p50 giữ ~200 ms. Mock LLM dùng `asyncio.sleep`, nên một process uvicorn chờ được nhiều request cùng lúc. Theo Little's Law, RPS ≈ concurrency / latency ≈ 10 / 0.26 s ≈ 38, khớp với số đo.
- c = 10 → 50: RPS chỉ ×2.7 (→ 91.45), p50 vẫn ~217 ms nhưng p90/p95 vọt lên ~545–568 ms. Bắt đầu có hàng đợi: một phần request phải chờ CPU chứ không chỉ chờ "LLM".
- c = 50 → 100: RPS **giảm** còn 44.53, p50 tăng gấp ~3.6 lần (774.8 ms), p95 4060 ms. Qua điểm bão hoà, thêm concurrency không thêm throughput mà chỉ làm hàng đợi dài ra.

Không tuyến tính vì phần "chờ LLM" song song được, nhưng phần **CPU** thì không: parse JSON, pydantic, middleware đo metrics, ghi log JSON mỗi request đều chạy trên **một** event loop (1 process, Python GIL). Thêm vào đó `load_test.py` chạy trên **cùng máy** nên tranh CPU với agent, và 100 kết nối mở cùng lúc trên Windows (Proactor event loop) tốn thêm chi phí. Điểm tối ưu của cấu hình này nằm khoảng c ≈ 20–50. Muốn tăng tiếp phải scale ngang (nhiều worker/instance sau load balancer, mục 5), không phải tăng concurrency trên một process.

### 2.2 Tail latency

Lệnh: khởi động lại v2 với từng giá trị `MOCK_SLOW_RATE`, chạy `--requests 300 --concurrency 20`, lưu `reports/load_v2_slow_<rate>.json`.

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 213.1 | 445.5 | 497.3 |
| 0.03 (mặc định) | 260.8 | 523.1 | 1708.1 |
| 0.1 | 368.4 | 1700.1 | 1726.9 |

(Thêm: p50 lần lượt 195.6 / 203.0 / 202.1 ms; RPS 91.7 / 62.29 / 45.99; SLO: PASS / FAIL / FAIL.)

**Nhận xét:**

- **p50 gần như không đổi** (~200 ms) ở cả 3 mức: người dùng "điển hình" không thấy gì khác.
- **avg chỉ tăng vừa phải**: 213 → 261 (+22%) → 368 ms (+73%). Request chậm (+1500 ms) bị chia đều cho 300 request nên average "pha loãng" vấn đề.
- **p99 nhạy nhất ở mức 3%**: 497 → **1708 ms** (×3.4) chỉ vì 3% request chậm. 3% > 1% nên p99 rơi đúng vào nhóm chậm.
- **p95 nhạy nhất ở mức 10%**: 445 → 523 → **1700 ms**. Khi tỉ lệ chậm vượt 5% thì cả p95 cũng nằm trong nhóm chậm, SLO p95 < 500 ms vỡ rõ rệt.
- RPS cũng giảm (91.7 → 45.99) vì request chậm chiếm chỗ concurrency lâu hơn.

Vì vậy **SLO không nên đặt theo average**: ở mức 3%, average 261 ms trông "ổn", trong khi cứ 100 người thì vài người chờ gần 2 giây, mà average không cho thấy điều đó. Percentile (p95/p99) đo đúng trải nghiệm của nhóm người dùng tệ nhất, và mỗi percentile "bắt" được tỉ lệ sự cố khác nhau (p99 thấy sự cố ≥ 1%, p95 thấy sự cố ≥ 5%), nên nên theo dõi cả hai.

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.3% (1/23) | 91.3% (21/23) | **100.0% (23/23)** |
| Avg tokens / câu | 56.7 | 109.1 | 116.9 |
| Tổng cost (USD) | 0.000399 | 0.000762 | 0.000818 |
| Cost / câu đúng (USD) | 0.00039855 | 0.00003627 | 0.00003557 |
| Quality gate | ❌ FAIL (< 80%) | ✅ PASS (≥ 80%, 0 regression so với v1) | ✅ PASS (≥ 100%, 0 regression so với v2) |

File: `reports/eval_v1.json`, `reports/eval_v2.json`, `reports/eval_v2_fixed.json`.
Lệnh cuối: `python eval/run_eval.py --url http://localhost:8002 --min-accuracy 1.0 --baseline reports/eval_v2.json --out reports/eval_v2_fixed.json` in `Quality gate (accuracy ≥ 100%, không regression): ✅ PASS`, exit code 0, "Câu được cải thiện: 2, Câu bị regression: 0".

**Những câu v2 trả lời sai ban đầu và cách bạn sửa:**

| ID | Keyword bị thiếu | Bạn đã sửa gì |
|---|---|---|
| `security-02` ("JWT khác gì API key trong xác thực?") | `token`, `hết hạn`, `chữ ký` | Retrieval không tìm được tài liệu nào (0 keyword khớp) nên v2 trả lời chung chung. Thêm vào `KNOWLEDGE_BASE` entry keyword `["jwt", "api key", "xác thực"]` với nội dung so sánh API key (chuỗi cố định, không tự hết hạn) và JWT (token có chữ ký số, chứa thời điểm hết hạn `exp`, server xác minh chữ ký không cần tra DB) |
| `scaling-03` ("Kubernetes HPA scale dựa trên những chỉ số nào?") | `cpu`, `memory`, `custom metrics` | Tương tự, 0 tài liệu khớp. Thêm entry `["hpa", "kubernetes", "autoscal"]`: "HPA tăng giảm số pod dựa trên CPU, memory hoặc custom metrics như RPS, độ dài hàng đợi, p95 latency…" |

Trước khi thêm, mình chạy thử retrieval với keyword mới trên **toàn bộ 23 câu** của golden dataset: chỉ đúng 2 câu này khớp, nên entry mới không thể "cướp" tài liệu của câu đang đúng (retrieval chọn entry có nhiều keyword khớp nhất). Eval cuối xác nhận 0 regression. Golden dataset **không** bị sửa.

**Quality gate trong CI:** `run_eval.py` trả **exit code 1** khi accuracy < `--min-accuracy` hoặc có câu bị regression so với `--baseline`. Thử với v1 so với baseline v2 (`python eval/run_eval.py --url http://localhost:8001 --baseline reports/eval_v2.json`): accuracy 4.3%, **20 câu bị regression**, `Quality gate ❌ FAIL`, **exit code 1**. Bước CI chỉ cần chạy lệnh đó; exit code ≠ 0 làm job fail, và nếu job được đặt là *required status check* trong branch protection thì PR không merge được:

```yaml
# .github/workflows/quality-gate.yml
name: quality-gate
on: [pull_request]
jobs:
  eval:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: 06-lab-complete/benchmark-observability/develop
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.11" }
      - run: pip install -r requirements.txt
      - name: Start agent v2
        run: |
          AGENT_VERSION=v2 MOCK_ERROR_RATE=0 PORT=8000 python app.py &
          for i in $(seq 1 20); do curl -sf localhost:8000/health && break; sleep 1; done
      - name: Eval + quality gate (fail PR nếu accuracy < 85% hoặc có regression)
        run: python eval/run_eval.py --url http://localhost:8000 --min-accuracy 0.85 --baseline reports/eval_v2.json
```

(`MOCK_ERROR_RATE=0` để lỗi upstream ngẫu nhiên không làm CI fail oan; baseline là report của bản đang ở nhánh chính, được commit trong repo.)

**Nhận xét về trade-off chất lượng / chi phí / latency giữa v1 và v2:**

- **Chất lượng:** v2 (RAG) tăng accuracy từ 4.3% lên 91.3% (100% sau khi bổ sung KB). v1 không có context nên trả lời chung chung, gần như không bao giờ chứa keyword mong đợi.
- **Chi phí mỗi câu:** v2 tốn gấp ~1.9 lần token (56.7 → 109.1) và gấp ~1.9 lần cost tổng (0.000399 → 0.000762 USD), vì prompt chứa thêm tài liệu được retrieve.
- **Chi phí mỗi câu đúng:** v2 **rẻ hơn ~11 lần** (0.00039855 → 0.00003627 USD), vì v1 trả tiền cho 22 câu sai. Đây là chỉ số đúng để so hai phiên bản: tiền bỏ ra cho câu trả lời **có ích**. Sửa KB tăng thêm 7.8 token/câu nhưng cost/câu đúng còn giảm nhẹ (0.00003557).
- **Latency:** v2 thêm bước retrieval (~20 ms) nên p50 tăng ~30 ms (171.2 → 202.7 ms trong eval). p95 của eval (1532 / 1546 / 232 ms) dao động mạnh chỉ vì vài request rơi vào nhóm "slow" 3%: với 23 mẫu, p95 thực chất là 1–2 request chậm nhất. Đúng như README cảnh báo, **eval không dùng để kết luận latency**; latency phải đo bằng load test (mục 2).
- Kết luận: đổi ~2× token và +30 ms lấy +87 điểm % accuracy là rất đáng.

---

## 4. Observability stack (production)

> ⏳ **CP8 — chưa làm** (Part 7 Bước 2, làm sau giờ lab).

### 4.1 Screenshot

- [ ] Dashboard Grafana khi đang có tải (thấy rõ Golden Signals)
- [ ] Một trace chậm trong Jaeger (thấy span nào chiếm thời gian)
- [ ] Một trace lỗi trong Jaeger (có event `exception`)
- [ ] Trang Alerts của Prometheus với ít nhất 1 alert đang **firing**

### 4.2 Thí nghiệm "phá hệ thống"

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | | | |
| B | `MOCK_SLOW_RATE=0.3` | | | |
| C | `LLM_MODEL=mock-llm-large` | | | |
| D | `docker pause` 1 instance | | | |
| E | `AGENT_VERSION=v1` | | | |

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

...

### 4.3 Debug bằng trace

Chọn 1 trace chậm nhất bạn tìm được:

- `trace_id`: ...
- Tổng thời gian: ... ms
- Span chiếm nhiều thời gian nhất: ... (... ms, ...%)
- Dòng log tương ứng (grep theo `trace_id`):

```json

```

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

> ⏳ **CP8 — chưa làm.**

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | | | | | |
| 3 | | | | | |

**Giải thích kết quả:** Scale có cải thiện p95 không? Nút thắt nằm ở đâu?

...

---

## 6. Kết luận

- 3 điều bạn học được về benchmark & observability:
  1. **Average nói dối, percentile thì không.** Chỉ 3% request chậm làm p99 tăng ×3.4 (497 → 1708 ms) trong khi average chỉ +22% và p50 không đổi. SLO phải đặt theo p95/p99, và mỗi percentile nhạy với một mức tỉ lệ sự cố khác nhau.
  2. **Throughput có điểm bão hoà.** Trên một process, RPS tăng gần tuyến tính tới c ≈ 10–50 rồi **giảm** ở c = 100 (91.45 → 44.53 req/s) và p95 vọt lên 4 s. Tăng tải quá điểm đó chỉ tạo hàng đợi; muốn thêm throughput phải scale ngang.
  3. **So phiên bản bằng "cost / câu đúng" và quality gate có baseline.** v2 đắt gấp ~2× mỗi câu nhưng rẻ hơn ~11× mỗi câu đúng. Eval với baseline + exit code biến "chất lượng" thành một bước CI chặn được merge; sửa lỗi phải kiểm cả regression chứ không chỉ accuracy tổng.
- Nếu đưa agent này lên production thật, bạn sẽ thêm metric / alert nào nữa?

  *(Hoàn thiện sau CP8.)* Dự kiến: metric `agent_question_length_chars` (đã thêm ở Exercise 7.1) để phát hiện prompt bất thường; tỉ lệ câu trả lời "không tìm được tài liệu" (retrieval miss) như một proxy chất lượng online; alert theo **burn rate** của error budget thay vì ngưỡng cố định.

---

## Phụ lục — Exercise 7.1: Đọc metrics của agent

Gọi `POST /ask` một lần vào v2 rồi đọc `GET /metrics`:

```text
http_requests_total{method="POST",route="/ask",status="200"} 1.0                      ← Counter
agent_in_flight_requests 0.0                                                            ← Gauge
http_request_duration_seconds_bucket{le="0.2",method="POST",route="/ask"} 0.0           ← Histogram (bucket)
http_request_duration_seconds_count{method="POST",route="/ask"} 1.0
http_request_duration_seconds_sum{method="POST",route="/ask"} 0.21774890000233427       (request này 218 ms > 0.2 s nên bucket le=0.2 = 0)
llm_tokens_total{model="mock-llm-small",type="input"} 91.0
llm_cost_usd_total{model="mock-llm-small"} 4.6649999999999996e-05
agent_info{model="mock-llm-small",version="v2"} 1.0
```

1. **Counter** chỉ tăng: `http_requests_total`, `llm_tokens_total`, `llm_cost_usd_total` (dùng với `rate()`). **Gauge** lên xuống: `agent_in_flight_requests` (và `agent_info` luôn = 1 để gắn nhãn version). **Histogram**: `http_request_duration_seconds` (các series `_bucket{le=...}`, `_count`, `_sum`; tính percentile bằng `histogram_quantile()`).
2. **Nếu label `route` dùng URL thật:** mỗi URL lạ mà bot quét (`/wp-admin`, `/.env`, `/a1b2c3`…) tạo một giá trị label mới. Với histogram, mỗi giá trị đó nhân thành ~14 series (12 bucket + `_count` + `_sum`), cộng thêm series counter theo từng `status`. Hàng nghìn URL thành hàng chục nghìn time series: Prometheus tốn RAM/disk, query chậm, có thể OOM, và kẻ tấn công điều khiển được số series. Dùng `route.path` (template) thì mọi URL không khớp gom vào **một** giá trị `unmatched`. Mình thử gọi 3 URL lạ trên v2: chỉ có một bộ series `route="unmatched"`, `http_requests_total{method="GET",route="unmatched",status="404"} 3.0`.
3. **Nhiệm vụ:** đã thêm vào `develop/app.py` Histogram `agent_question_length_chars` (bucket 20, 50, 100, 200, 500, 1000, 2000 ký tự), gọi `QUESTION_LENGTH.observe(len(body.question))` trong `/ask`. Sau 1 câu hỏi 40 ký tự: `agent_question_length_chars_count 1.0`, `agent_question_length_chars_sum 40.0`. Dùng Histogram chứ không dùng label `length=...` vì độ dài có vô số giá trị, làm label sẽ bùng nổ cardinality.
