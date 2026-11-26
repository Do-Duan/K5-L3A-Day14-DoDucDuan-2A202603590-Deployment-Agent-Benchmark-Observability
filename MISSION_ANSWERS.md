# Day 14 Lab - Mission Answers

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns found (`01-localhost-vs-production/develop/app.py`)

1. **Hardcode secret trong code** (dòng 17–18): `OPENAI_API_KEY = "sk-hardcoded-..."` và `DATABASE_URL = "postgresql://admin:password123@..."`. Push lên GitHub là lộ key + mật khẩu DB, và nằm vĩnh viễn trong lịch sử git.
2. **Log ra secret** (dòng 34): `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")`. Khi chạy thật, log server in nguyên key ra stdout (đã thấy trong log ở Exercise 1.2), ai đọc được log là lấy được key.
3. **Dùng `print()` thay cho logging có cấu trúc** (dòng 33, 34, 38): không có level, timestamp, không phải JSON → log aggregator (Loki, Datadog…) không parse/lọc được; còn in toàn bộ câu hỏi + câu trả lời của user (rủi ro lộ dữ liệu).
4. **Không có config management** (dòng 21–22): `DEBUG = True`, `MAX_TOKENS = 500` cố định trong code, muốn đổi giữa dev/staging/prod phải sửa code và deploy lại.
5. **Không có health check** (dòng 42–43): không có `/health` hay `/ready` → platform (Railway/Render/K8s) không biết agent còn sống hay đã sẵn sàng để restart hoặc route traffic. Đã kiểm: `GET /health` trả **404**.
6. **Bind `host="localhost"`** (dòng 51): chỉ nhận kết nối từ chính máy đó; chạy trong container thì từ bên ngoài không gọi được (cần `0.0.0.0`).
7. **Port cố định 8000** (dòng 52): Railway/Render cấp port qua biến `PORT`, app không đọc → deploy lên không nhận request.
8. **`reload=True` luôn bật** (dòng 53): chế độ dev, tốn tài nguyên do watch file, không dùng cho production.
9. **Không xử lý shutdown**: không có lifespan/SIGTERM handler, không có readiness flag → khi platform tắt container, request đang chạy bị cắt ngang.
10. **Input qua query string, không validate**: `question: str` nhận từ query, không kiểm tra rỗng/độ dài; gửi JSON body thì trả 422 (xem 1.2).

### Exercise 1.2: Chạy bản develop

Chạy `python app.py` trong `01-localhost-vs-production/develop/` (Python 3.12, venv riêng).

```text
$ curl -i -X POST "http://localhost:8000/ask?question=Hello"
HTTP/1.1 200 OK
content-type: application/json

{"answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}

$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
HTTP/1.1 422 Unprocessable Entity
{"detail":[{"type":"missing","loc":["query","question"],"msg":"Field required","input":null}]}

$ curl -i http://localhost:8000/health
HTTP/1.1 404 Not Found
{"detail":"Not Found"}
```

Log phía server (đúng như anti-pattern 2 và 3: secret bị in ra log):

```text
INFO:     Uvicorn running on http://localhost:8000 (Press CTRL+C to quit)
INFO:     Started reloader process [26336] using WatchFiles
[DEBUG] Got question: Hello
[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this
[DEBUG] Response: Đây là câu trả lời từ AI agent (mock). ...
INFO:     127.0.0.1:55731 - "POST /ask?question=Hello HTTP/1.1" 200 OK
```

**Quan sát:** app chạy được, nhưng chưa production-ready: chỉ nghe `localhost`, port cứng, bật reloader, lộ secret trong log, không có health check.

### Exercise 1.3: So sánh develop và production

Chạy bản production (`cp .env.example .env`, `python app.py`):

```text
$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock). ...","model":"gpt-4o-mini"}

$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{}'
HTTP/1.1 422 Unprocessable Entity
{"detail":"question field is required"}

$ curl http://localhost:8000/health
{"status":"ok","uptime_seconds":4.6,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T16:20:18.449452+00:00"}

$ curl http://localhost:8000/ready
{"ready":true}

# Fail fast khi thiếu secret ở production:
$ ENVIRONMENT=production python -c "import config"
ValueError: AGENT_API_KEY must be set in production!
```

Server log: `Uvicorn running on http://0.0.0.0:8000`, không có dòng nào chứa key.

| Feature | Develop | Production | Tại sao quan trọng? |
|---------|---------|------------|---------------------|
| Config | Hardcode trong code (`OPENAI_API_KEY`, `DEBUG`, `MAX_TOKENS`) | `config.py` đọc mọi giá trị từ env var (`os.getenv`), có `.env.example` | Một bản build chạy được ở mọi môi trường, chỉ đổi env. Secret không vào git. `validate()` fail fast khi `ENVIRONMENT=production` mà thiếu `AGENT_API_KEY`, nên lỗi cấu hình lộ ra lúc khởi động chứ không phải lúc đang phục vụ |
| Secrets | Key + mật khẩu DB nằm trong code, còn in ra log | Lấy từ env, log chỉ ghi `question_length`, `client_ip` | Code và log thường được nhiều người/hệ thống đọc; lộ key thì phải revoke, xoá file không đủ vì còn trong lịch sử git |
| Health check | Không có (`/health` → 404) | `/health` (liveness, có uptime/version) + `/ready` (readiness, 503 khi chưa sẵn sàng) | Platform dùng `/health` để biết khi nào restart container, load balancer dùng `/ready` để chỉ gửi traffic vào instance đã sẵn sàng (lúc khởi động hoặc đang tắt) |
| Logging | `print()` text tự do | Logging theo level, format JSON | Log JSON parse, lọc và đếm được trong log aggregator; có level nên tắt DEBUG ở prod được |
| Shutdown | Đột ngột, không có hook | `lifespan` đặt `is_ready=False` rồi dọn dẹp; có handler SIGTERM | Khi deploy/scale, platform gửi SIGTERM: agent ngừng nhận request mới, xong request đang chạy rồi mới thoát, user không bị lỗi giữa chừng |
| Host / Port | `localhost:8000` cố định | `HOST` (mặc định `0.0.0.0`) và `PORT` từ env | Trong container phải bind `0.0.0.0` mới nhận được kết nối từ ngoài; Railway/Render tự inject `PORT` |
| Reload / Debug | `reload=True` luôn bật | `reload` chỉ bật khi `DEBUG=true` | Reloader tốn CPU, sinh thêm process, không ổn định cho production |
| Input | Query string, không validate | JSON body, `question` rỗng → 422 có thông báo rõ | API rõ ràng, lỗi input trả mã lỗi có nghĩa thay vì xử lý dữ liệu rác |
| CORS | Không cấu hình | `ALLOWED_ORIGINS` từ env | Chỉ frontend được phép mới gọi được từ trình duyệt |

**Hai điểm mình phát hiện thêm khi chạy thật bản production:**

1. **Log JSON của app không hiện ra.** Server log chỉ có dòng của uvicorn, không có `agent_request`/`agent_response`. Nguyên nhân: `config.py` chạy `settings.validate()` lúc import, gọi `logging.warning(...)` khi thiếu `OPENAI_API_KEY`. Lần gọi này tự cấu hình root logger ở mức WARNING, nên `logging.basicConfig(level=INFO, format=JSON)` trong `app.py` không còn tác dụng. Kiểm bằng `python -c "import logging, app; print(logging.getLogger().level)"` → `30` (WARNING). Cách sửa: gọi `basicConfig` trước khi import `config`, hoặc dùng `force=True`. Đây cũng là bài học cho Part 6: phải tự kiểm log JSON chứ không chỉ tin vào code.
2. **File `.env` không được đọc tự động.** `config.py` chỉ dùng `os.getenv`, không gọi `load_dotenv()` (dù `python-dotenv` có trong `requirements.txt`). Muốn dùng `.env` khi chạy local phải `export` biến hoặc thêm `load_dotenv()`. Trên cloud thì không sao, vì platform đặt env trực tiếp.

### Checkpoint 1

- **Vì sao hardcode secret nguy hiểm:** code được push, clone, review, nằm trong lịch sử git mãi mãi. Bot quét GitHub tìm key trong vài phút. Đổi key thì phải sửa code và deploy lại. Secret phải nằm trong env var hoặc secret manager của platform.
- **Dùng environment variables:** đọc qua `os.getenv("NAME", default)` tập trung ở một chỗ (`config.py`), có `.env.example` liệt kê biến (không có giá trị thật), `.env` nằm trong `.gitignore`.
- **Vai trò của health check:** liveness (`/health`) cho platform biết process còn sống, không thì restart. Readiness (`/ready`) cho load balancer biết instance đã sẵn sàng nhận traffic chưa.
- **Graceful shutdown:** khi nhận SIGTERM, ngừng nhận request mới (readiness → 503), chờ request đang xử lý xong, đóng kết nối (DB/Redis), rồi thoát với exit code 0.

---

## Part 2: Docker

### Exercise 2.1: Câu hỏi về `02-docker/develop/Dockerfile`

1. **Base image:** `python:3.11`, bản Python đầy đủ trên Debian (có sẵn gcc, header build, nhiều tool hệ thống). Đây là lý do image develop rất nặng (xem 2.3).
2. **Working directory:** `/app` (`WORKDIR /app`). Mọi lệnh `COPY`/`RUN`/`CMD` sau đó chạy tương đối với `/app`; thư mục tự được tạo nếu chưa có.
3. **Vì sao `COPY requirements.txt` trước:** Docker cache theo từng layer, layer nào có input thay đổi thì nó và mọi layer phía sau phải build lại. `requirements.txt` ít khi đổi, còn `app.py` đổi liên tục. Copy requirements và `pip install` trước, sau đó mới copy code, thì sửa code chỉ phải build lại layer `COPY app.py` (vài giây), layer `pip install` (chậm nhất) vẫn dùng cache. Nếu `COPY . .` trước thì sửa một dòng code cũng phải cài lại toàn bộ dependencies.
4. **CMD vs ENTRYPOINT:** `CMD` là lệnh/tham số **mặc định**, bị thay thế khi truyền lệnh vào `docker run <image> <lệnh khác>` (ví dụ `docker run --rm my-agent:develop sh -c 'which gcc'` mình dùng ở dưới chạy `sh` thay cho `python app.py`). `ENTRYPOINT` là lệnh **cố định** của container, tham số của `docker run` được nối thêm vào sau (chỉ đổi được bằng `--entrypoint`). Hay dùng chung: `ENTRYPOINT` là executable, `CMD` là tham số mặc định. Cả hai nên viết dạng exec (`["python", "app.py"]`) để process là PID 1 và nhận được SIGTERM.

### Exercise 2.2: Build và chạy image develop

Build từ gốc repo:

```text
$ docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .
...
#13 naming to docker.io/library/my-agent:develop done

$ docker run -d --name k5-dev -p 8000:8000 my-agent:develop

$ curl -i localhost:8000/health
HTTP/1.1 200 OK
{"status":"ok","uptime_seconds":1.2,"container":true}

$ curl -i -X POST "http://localhost:8000/ask?question=What%20is%20Docker%3F"
HTTP/1.1 200 OK
{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}

# Lệnh JSON trong CODE_LAB không dùng được với bản develop (nhận question qua query):
$ curl -s -o /dev/null -w '%{http_code}\n' -X POST localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"What is Docker?"}'
422

$ docker images my-agent:develop
IMAGE              ID             DISK USAGE   CONTENT SIZE
my-agent:develop   75329cb682af       1.67GB          426MB

$ docker exec k5-dev whoami
root
```

Quan sát: image develop **1.67 GB**, và container chạy bằng **root**.

### Exercise 2.3: Multi-stage build (`02-docker/production/Dockerfile`)

- **Stage 1 (`builder`, `python:3.11-slim`):** cài `gcc`, `libpq-dev` để build được các package cần compile, rồi `pip install --user -r requirements.txt` vào `/root/.local`. Stage này chỉ dùng để build, không đi vào image cuối.
- **Stage 2 (`runtime`, `python:3.11-slim`):** tạo user `appuser` (non-root), `COPY --from=builder /root/.local` (chỉ lấy thư viện đã cài), copy `main.py` + `utils/mock_llm.py`, `chown`, `USER appuser`, thêm `HEALTHCHECK` gọi `/health`, `CMD` dạng exec chạy uvicorn với 2 worker.
- **Vì sao nhỏ hơn:**
  1. Base `slim` thay cho bản full (bỏ gcc, header, tài liệu, nhiều package Debian).
  2. Compiler và cache apt chỉ nằm ở stage builder, bị bỏ lại khi sang runtime. Kiểm: `which gcc` trong image develop ra `/usr/bin/gcc`, trong image production ra `no gcc`.
  3. Image cuối chỉ thêm đúng 40.8 MB thư viện (`docker history`: layer `COPY /root/.local` = 40.8MB) và vài KB code.
  4. Ít package hơn nên cũng ít lỗ hổng bảo mật hơn, lại chạy non-root (`docker exec ... whoami` → `appuser`).

```text
$ docker build -f 02-docker/production/Dockerfile -t my-agent:advanced .
$ docker images | grep my-agent
IMAGE                ID             DISK USAGE   CONTENT SIZE
my-agent:advanced    ba347dc82b94        240MB         57.4MB
my-agent:develop     75329cb682af       1.67GB          426MB

$ docker image inspect my-agent:develop  --format '{{.Size}}'   # 1667779810 bytes
$ docker image inspect my-agent:advanced --format '{{.Size}}'   #  239815425 bytes
```

**So sánh kích thước (số đo trên máy mình):**

| Image | Disk usage | Content size (nén) |
|---|---:|---:|
| Develop (`python:3.11`, single-stage) | **1667.8 MB** (1.67 GB) | 426 MB |
| Production (`python:3.11-slim`, multi-stage) | **239.8 MB** | 57.4 MB |
| Chênh lệch | **giảm 85.6%** (nhỏ hơn ~7 lần) | giảm 86.5% |

Cách tính: (1667.8 − 239.8) / 1667.8 = 85.6%. Image production < 500 MB, đạt yêu cầu.

### Exercise 2.4: Docker Compose stack (`02-docker/production/docker-compose.yml`)

Chạy (đã `touch .env.local`, file nằm trong `.gitignore`):

```text
$ docker compose -p k5-day14-docker up -d --build
$ docker compose -p k5-day14-docker ps
SERVICE   IMAGE                   STATUS                    PORTS
agent     k5-day14-docker-agent   Up 12 seconds (healthy)   8000/tcp
nginx     nginx:alpine            Up 11 seconds             0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp
qdrant    qdrant/qdrant:v1.9.0    Up 23 seconds (healthy)   6333-6334/tcp
redis     redis:7-alpine          Up 22 seconds (healthy)   6379/tcp
```

**Sơ đồ kiến trúc:**

```text
                 ┌───────────────────── network "internal" (bridge) ─────────────────────┐
                 │                                                                        │
 Client ──:80──▶ │  nginx (nginx:alpine)  ──proxy_pass http://agent_backend──▶  agent:8000 │
 (host)          │  reverse proxy, rate limit 10r/s,          (FastAPI, 2 uvicorn         │
                 │  security headers                           workers, non-root)         │
                 │                                                │            │          │
                 │                            REDIS_URL=redis://redis:6379/0  QDRANT_URL=  │
                 │                                                ▼            ▼ http://qdrant:6333
                 │                                     redis:6379 (cache,   qdrant:6333    │
                 │                                     rate limit, vol      (vector DB,    │
                 │                                     redis_data)          vol qdrant_data)│
                 └────────────────────────────────────────────────────────────────────────┘
 Thứ tự khởi động: redis + qdrant healthy ──▶ agent (depends_on: service_healthy) ──▶ nginx
```

**Services được start:** 4 service: `nginx`, `agent`, `redis`, `qdrant`.

**Chúng giao tiếp thế nào:**
- Chỉ **nginx** mở cổng ra host (`80`, `443`). Agent không publish cổng, nên `curl localhost:8000/health` từ host không kết nối được (`000`), mọi request phải đi qua Nginx.
- Cả 4 container nằm chung network `internal` (`172.18.0.2–5`) và gọi nhau bằng **tên service** qua DNS nội bộ của Docker. Kiểm từ trong agent: `redis → 172.18.0.3`, `qdrant → 172.18.0.2`, `nginx → 172.18.0.5`. Log agent thấy request đến từ `172.18.0.5` (nginx).
- Nginx `proxy_pass` tới upstream `agent:8000` (khi scale nhiều instance thì round-robin), thêm header `X-Real-IP`, `X-Forwarded-For` và các security header.
- Agent nhận địa chỉ Redis/Qdrant qua env (`REDIS_URL`, `QDRANT_URL`) chứ không hardcode. `depends_on: condition: service_healthy` bảo đảm Redis và Qdrant đã healthy trước khi agent khởi động.
- Lưu ý khi đọc code: `main.py` của bài này **chưa thực sự dùng** Redis hay Qdrant (không import client, `requirements.txt` chỉ có `fastapi`, `uvicorn`). Stack chỉ minh hoạ cách nối dây. Việc dùng Redis thật cho rate limit và state là ở Part 5/6.

**Test qua Nginx:**

```text
$ curl -i http://localhost/health
HTTP/1.1 200 OK
Server: nginx
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
X-XSS-Protection: 1; mode=block

{"status":"ok","uptime_seconds":10.9,"version":"2.0.0","timestamp":"2026-11-26T16:27:40.624279"}

$ curl -i http://localhost/ask -X POST -H "Content-Type: application/json" -d '{"question": "Explain microservices"}'
HTTP/1.1 200 OK
Server: nginx
X-Frame-Options: DENY

{"answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}
```

Header `Server: nginx` và các security header chứng tỏ response đi qua reverse proxy. Log agent ở dạng JSON (`{"time":...,"level":"INFO","msg":"Starting agent..."}`), mỗi worker uvicorn một dòng. Xong thì dọn: `docker compose -p k5-day14-docker down -v`.

### Checkpoint 2

- **Cấu trúc Dockerfile:** `FROM` (base) → `WORKDIR` → `COPY` dependencies → `RUN pip install` → `COPY` code → `USER` → `EXPOSE`/`HEALTHCHECK` → `CMD`. Thứ tự đi từ ít thay đổi đến hay thay đổi, để tận dụng cache.
- **Lợi ích multi-stage:** tách môi trường build (compiler, header) khỏi môi trường chạy, nên image nhỏ hơn (ở đây giảm 85.6%), pull/deploy nhanh hơn, ít lỗ hổng hơn, không mang theo build tool lên production.
- **Docker Compose orchestration:** khai báo nhiều service, network, volume trong một file; `depends_on` + healthcheck điều khiển thứ tự khởi động; service gọi nhau qua tên; `restart: unless-stopped` tự khởi động lại khi crash.
- **Debug container:** `docker logs <container>` / `docker compose -p <project> logs agent` để xem log; `docker exec -it <container> sh` (hoặc `docker exec k5-dev whoami`) để chạy lệnh bên trong; `docker compose ps` xem trạng thái health; `docker history` / `docker image inspect` xem layer và kích thước.

---

## Part 3: Cloud Deployment

> Lớp K5 deploy thẳng **agent Part 6** (`06-lab-complete/`), không deploy app mẫu trong `03-cloud-deployment/`. Chi tiết, biến môi trường và lệnh test: [DEPLOYMENT.md](DEPLOYMENT.md).

### Exercise 3.1: Railway (nền tảng chính)

- **URL:** https://agent-production-38b7e5bb.up.railway.app
- Project `k5-day14-agent`: service `agent` (build bằng `Dockerfile` theo `railway.toml`) + service `Redis` (Railway Redis). `REDIS_URL=${{Redis.REDIS_URL}}` nối qua mạng nội bộ `redis.railway.internal`. `AGENT_API_KEY` đặt trên Railway bằng `railway variable set`, không có trong repo. Lần đầu đặt qua pipe trong PowerShell bị dính BOM (U+FEFF) nên lệnh có key trả 401; phát hiện qua log + độ dài key, đặt lại không qua pipe thì trả 200 (chi tiết trong DEPLOYMENT.md).
- Railway cấp `PORT=8080`; log startup của agent ghi `"port": 8080`, đúng như CMD `--port ${PORT:-8000}`.
- 4 lệnh tự kiểm ở CP6:

```text
$ BASE=https://agent-production-38b7e5bb.up.railway.app
$ curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"
200
$ curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"
200
$ curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'
401
$ curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'
200
```

`GET /ready` trả `{"ready":true,"redis":"ok"}`, tức là agent trên cloud kết nối được Redis.

- Ảnh: [screenshots/dashboard.png](screenshots/dashboard.png), [screenshots/running.png](screenshots/running.png), [screenshots/test.png](screenshots/test.png).

### Exercise 3.2: So sánh `railway.toml` và `render.yaml`

Cả hai file đều có trong `06-lab-complete/` và đều đúng cú pháp (script chấm kiểm cả hai). Mình deploy thật bằng Railway; `render.yaml` viết sẵn để dùng nếu chuyển sang Render.

| Khía cạnh | `railway.toml` | `render.yaml` | Vì sao khác |
|---|---|---|---|
| Phạm vi | Cấu hình **một service** (build + deploy). Project, Redis, biến môi trường tạo bằng CLI/dashboard | **Blueprint cả hạ tầng**: service web + Redis (Key Value) + biến môi trường trong một file | Railway coi config file là "config as code" cho từng service; Render coi file là Infrastructure as Code, đọc một lần để tạo mọi thứ |
| Cách build | `[build] builder = "DOCKERFILE"`, `dockerfilePath` | `runtime: docker`, `rootDir: 06-lab-complete`, `dockerfilePath`, `dockerContext` | Render Blueprint đọc từ gốc repo nên phải chỉ rõ thư mục con; Railway `railway up` upload thẳng thư mục hiện tại |
| Health check | `[deploy] healthcheckPath = "/health"`, `healthcheckTimeout = 100` | `healthCheckPath: /health` | Cùng ý nghĩa: platform chỉ chuyển traffic sang bản deploy mới khi `/health` trả 200 (zero-downtime deploy) |
| Restart | `restartPolicyType = "ON_FAILURE"`, `restartPolicyMaxRetries = 3` | Không khai báo (Render tự restart service web) | Railway cho chỉnh chính sách restart, Render dùng mặc định |
| Secret | **Không** nằm trong file; đặt bằng `railway variable set` / dashboard | `AGENT_API_KEY: generateValue: true` (Render tự sinh), hoặc `sync: false` (điền tay trên dashboard) | Vì Render khai báo biến ngay trong file nên cần cơ chế đánh dấu secret để không ghi giá trị vào git |
| Redis | Thêm bằng `railway add --database redis`, nối bằng biến tham chiếu `${{Redis.REDIS_URL}}` | Service `type: keyvalue` trong cùng file, nối bằng `fromService: … property: connectionString` | Cả hai đều lấy URL Redis từ platform, không hardcode; chỉ khác cú pháp tham chiếu |
| Port | Không khai báo; Railway inject `PORT` | Không khai báo; Render inject `PORT` (mặc định 10000) | App phải đọc `PORT` từ env, nên CMD dùng `${PORT:-8000}` |
| Định dạng | TOML | YAML | |

Lưu ý: khi deploy, Railway CLI 5.75 cảnh báo "Config as Code (railway.json / railway.toml) is deprecated … Existing files keep working until 2026-12-01" và khuyên chuyển sang `.railway/railway.ts`. Với bài lab vẫn dùng được, nhưng sau mốc đó nên chạy `railway config migrate`.

### Exercise 3.3: Pipeline CI/CD trên Cloud Run (đọc `cloudbuild.yaml` + `service.yaml`)

1. **Test:** Cloud Build chạy step `test` trong `python:3.11-slim`: cài `requirements.txt` + `pytest`, chạy `pytest tests/`. Test fail thì pipeline dừng, không build.
2. **Build:** step `build` (`waitFor: [test]`) build Docker image, gắn 2 tag `gcr.io/$PROJECT_ID/ai-agent:$COMMIT_SHA` và `:latest`, dùng `--cache-from …:latest` để tận dụng layer cache.
3. **Push:** step `push` đẩy cả hai tag lên Container Registry.
4. **Deploy:** step `deploy` chạy `gcloud run deploy ai-agent` với image đúng `$COMMIT_SHA` (truy được bản nào đang chạy, rollback dễ): region `asia-southeast1`, public (`--allow-unauthenticated`), 1–10 instance (`min-instances=1` tránh cold start), 512Mi/1 CPU, timeout 60s, `ENVIRONMENT=production`, secret lấy từ **Secret Manager** (`--set-secrets`), không nằm trong code.
5. `service.yaml` là cấu hình tương đương dạng Knative: autoscale theo `target: 80` request đồng thời mỗi instance (`containerConcurrency: 80`), `AGENT_API_KEY`/`OPENAI_API_KEY` lấy từ secret, `livenessProbe` gọi `/health` mỗi 30s và `startupProbe` gọi `/ready` (tối đa 10 lần × 3s) trước khi nhận traffic.

---

## Part 4: API Security

### Exercise 4.1: API Key authentication (`04-api-gateway/develop/app.py`)

- **Key được check ở đâu:** trong dependency `verify_api_key()` (dòng 39–54). `APIKeyHeader(name="X-API-Key", auto_error=False)` đọc header `X-API-Key`, rồi so sánh với `API_KEY = os.getenv("AGENT_API_KEY", ...)`. Endpoint `/ask` gắn `Depends(verify_api_key)` (dòng 70) nên mọi request vào `/ask` phải qua bước này trước. `/` và `/health` không gắn nên vẫn public (platform cần gọi `/health`).
- **Sai key thì sao:** **thiếu** header thì trả **401** `Missing API key...`; **có nhưng sai** thì trả **403** `Invalid API key.`. Request bị chặn trước khi gọi LLM, nên không tốn tiền. (Lưu ý: Part 6 yêu cầu cả thiếu lẫn sai đều trả **401**, khác bản demo này.)
- **Rotate key thế nào:** key đọc từ env `AGENT_API_KEY`, không nằm trong code. Muốn rotate thì đặt giá trị mới trên platform (Railway/Render variables) rồi restart/redeploy, không cần sửa code, báo key mới cho client và key cũ hết hiệu lực ngay. Muốn rotate không downtime thì cho app nhận tạm **hai** key (ví dụ `AGENT_API_KEYS=new,old`), chờ client chuyển hết sang key mới rồi bỏ key cũ.
- Điểm chưa tốt của bản demo: có giá trị mặc định `demo-key-change-in-production` (quên đặt env thì vẫn chạy với key ai cũng biết), `print(f"API Key: {API_KEY}")` in key ra log khi khởi động, so sánh bằng `!=` thay vì `hmac.compare_digest` (có thể bị timing attack).

Chạy `AGENT_API_KEY=secret-key-123 python app.py`:

```text
# Không có key
$ curl -i http://localhost:8000/ask -X POST -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 401 Unauthorized
{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

# Có key
$ curl -i http://localhost:8000/ask -X POST -H "X-API-Key: secret-key-123" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}

# Sai key
$ curl -i http://localhost:8000/ask -X POST -H "X-API-Key: wrong-key" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid API key."}
```

### Exercise 4.2: JWT authentication (`04-api-gateway/production/auth.py`)

**JWT flow:**
1. Client `POST /auth/token` gửi `username`/`password`. `authenticate_user()` kiểm tra trong `DEMO_USERS`; sai thì trả 401 `Invalid credentials`.
2. `create_token()` tạo payload `{sub, role, iat, exp = now + 60 phút}`, ký bằng HMAC-SHA256 (`HS256`) với `JWT_SECRET` (đọc từ env).
3. Client gửi `Authorization: Bearer <token>` ở mọi request.
4. `verify_token()` kiểm chữ ký và hạn bằng `jwt.decode(...)`. Thiếu token trả **401** (kèm `WWW-Authenticate: Bearer`), hết hạn trả **401**, token giả hoặc bị sửa trả **403**. Hợp lệ thì lấy `username`, `role` ngay từ token, **không cần tra DB** mỗi request (stateless, nên scale nhiều instance được, miễn dùng chung `JWT_SECRET`).

Payload là base64 nên ai cũng đọc được. Không được để mật khẩu hay secret trong payload; chữ ký chỉ chống **sửa**, không chống **đọc**.

```text
# Endpoint trong CODE_LAB (/token, admin/secret) không tồn tại ở bản này:
$ curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8000/token -X POST -H "Content-Type: application/json" -d '{"username": "admin", "password": "secret"}'
404

$ curl -i http://localhost:8000/auth/token -X POST -H "Content-Type: application/json" -d '{"username":"student","password":"wrong"}'
HTTP/1.1 401 Unauthorized
{"detail":"Invalid credentials"}

$ curl -i http://localhost:8000/auth/token -X POST -H "Content-Type: application/json" -d '{"username":"student","password":"demo123"}'
HTTP/1.1 200 OK
x-content-type-options: nosniff
x-frame-options: DENY
x-xss-protection: 1; mode=block
referrer-policy: strict-origin-when-cross-origin

{"access_token":"eyJ***MASKED***","token_type":"bearer","expires_in_minutes":60,"hint":"Include in header: Authorization: Bearer eyJ***"}

# Payload của token (decode base64 phần giữa, không cần secret):
{"sub":"student","role":"user","iat":1795710797,"exp":1795714397}     # exp - iat = 3600 s

$ curl -i http://localhost:8000/ask -X POST -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 401 Unauthorized
www-authenticate: Bearer
{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

$ curl -i http://localhost:8000/ask -X POST -H "Authorization: Bearer abc.def.ghi" -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid token."}

$ TOKEN="eyJ***MASKED***"
$ curl -i http://localhost:8000/ask -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 200 OK
{"question":"Explain JWT","answer":"Đây là câu trả lời từ AI agent (mock). ...","usage":{"requests_remaining":9,"budget_remaining_usd":2.1e-05}}

# Input validation (pydantic min_length=1):
$ curl -s -o /dev/null -w '%{http_code}\n' ... -d '{"question":""}'
422

# Phân quyền theo role:
$ curl -i http://localhost:8000/admin/stats -H "Authorization: Bearer $TOKEN"
HTTP/1.1 403 Forbidden
{"detail":"Admin only"}
```

### Exercise 4.3: Rate limiting (`04-api-gateway/production/rate_limiter.py`)

- **Thuật toán:** **sliding window log**. Mỗi user có một `deque` lưu timestamp các request; mỗi lần check thì bỏ timestamp cũ hơn `now - 60s`, đếm số còn lại; đủ `max_requests` thì trả 429, chưa đủ thì `append(now)`. Không phải token bucket: không có "token" được nạp dần, cửa sổ trượt theo từng request nên không có hiện tượng dồn gấp đôi ở ranh giới như fixed window.
- **Giới hạn:** user thường (`rate_limiter_user`) **10 request/60 giây**; admin (`rate_limiter_admin`) **100 request/60 giây**.
- **Bypass cho admin:** `app.py` chọn limiter theo role trong JWT: `limiter = rate_limiter_admin if role == "admin" else rate_limiter_user`. Đăng nhập `teacher/teach456` (role `admin`) thì có limit 100/phút. Mình test 15 request liên tiếp bằng token teacher: tất cả **200**. Muốn bỏ hẳn limit cho admin thì `if role != "admin": limiter.check(username)`, nhưng nên giữ limit cao thay vì bỏ hẳn, để token admin bị lộ cũng không đốt được tiền vô hạn.
- **Hạn chế:** state nằm trong RAM của process. Chạy 2 worker hoặc nhiều instance thì mỗi process đếm riêng, nên limit thực tế bị nhân lên, và restart là mất đếm. Production phải lưu trong Redis (sorted set `ZREMRANGEBYSCORE` / `ZCARD` / `ZADD` / `EXPIRE`), đúng như yêu cầu ở Part 6.

Vòng lặp 20 request bằng token `student` (sau 1 request ở 4.2, nên request thứ 10 của vòng lặp là request thứ 11 trong cửa sổ):

```text
$ for i in $(seq 1 20); do curl -s -o r.txt -w '%{http_code} ' http://localhost:8000/ask -X POST \
    -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question": "Test '$i'"}'; head -c 100 r.txt; echo; done
req  1: 200 {"question":"Test 1","answer":"Agent đang hoạt động tốt! ...","usage":{"requests_remaining":8,...
req  2: 200 ...
...
req  9: 200 ...
req 10: 429 {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":55}}
req 11: 429 {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":54}}
...
req 20: 429 {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":51}}

$ curl -i http://localhost:8000/ask -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":"Test 21"}'
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
x-ratelimit-reset: 1795710869
retry-after: 50
{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":50}}
```

Khi chạm limit: response **429** kèm `Retry-After` (giây phải chờ, giảm dần 55 → 50 khi cửa sổ trượt) và các header `X-RateLimit-*` để client biết khi nào thử lại. Request bị chặn trước `cost_guard` và trước khi gọi LLM. `GET /me/usage` sau đó cho thấy chỉ 10 request được tính tiền: `{"requests":10,"input_tokens":40,"output_tokens":308,"cost_usd":0.000191,"budget_usd":1.0,...}`.

### Exercise 4.4: Cost guard

**Bản có sẵn (`cost_guard.py`):** `check_budget()` chạy **trước** khi gọi LLM: tổng chi toàn hệ thống trong ngày ≥ $10 thì trả **503**; user đã tiêu ≥ $1/ngày thì trả **402 Payment Required**; ≥ 80% thì ghi log warning. `record_usage()` chạy **sau** khi gọi LLM: cộng token, quy ra tiền theo giá GPT-4o-mini ($0.15/1M input, $0.60/1M output). Record đổi theo ngày (`day != today` thì tạo mới), nên tự reset mỗi ngày. Hạn chế: lưu trong dict RAM nên mất khi restart, mỗi instance đếm riêng.

Hai lỗi nhỏ mình thấy khi chạy: response `/ask` ghi `"budget_remaining_usd": usage.total_cost_usd`, tức là số **đã tiêu** chứ không phải số còn lại (output trên hiện `2.1e-05`); và `budget_used_pct` bị làm tròn 1 chữ số nên hiện `0.0`.

**Bản mình tự viết, theo yêu cầu đề ($10/tháng/user, lưu Redis, reset đầu tháng):**

```python
import os
from datetime import datetime, timezone
import redis

r = redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)
MONTHLY_BUDGET_USD = float(os.getenv("MONTHLY_BUDGET_USD", "10"))

# Kiểm tra + cộng trong MỘT lệnh Lua → atomic, không bị race khi nhiều instance/worker gọi cùng lúc
_RESERVE = r.register_script("""
local current = tonumber(redis.call('GET', KEYS[1]) or '0')
local cost = tonumber(ARGV[1])
if current + cost > tonumber(ARGV[2]) then
  return 0
end
redis.call('INCRBYFLOAT', KEYS[1], cost)
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[3]))
return 1
""")

def _key(user_id: str) -> str:
    month = datetime.now(timezone.utc).strftime("%Y-%m")   # tháng mới → key mới → tự reset
    return f"budget:{user_id}:{month}"

def check_budget(user_id: str, estimated_cost: float) -> bool:
    """True nếu còn budget (đã trừ estimated_cost), False nếu vượt."""
    ok = _RESERVE(keys=[_key(user_id)], args=[estimated_cost, MONTHLY_BUDGET_USD, 32 * 24 * 3600])
    return ok == 1
```

Khác với solution mẫu trong CODE_LAB (`GET`, rồi `if`, rồi `INCRBYFLOAT` là 3 lệnh riêng): ở bản mẫu, hai request đồng thời có thể cùng đọc `current = 9.5`, cùng thấy còn budget và cùng cộng, nên vượt $10. Gói vào Lua script thì Redis chạy cả đoạn một cách atomic. Budget và key tháng lấy theo UTC; `EXPIRE` 32 ngày để key cũ tự dọn. Khi dùng trong `/ask`: `check_budget()` trả `False` thì raise `HTTPException(402)`.

Test với Redis thật (container `redis:7-alpine` tạm):

```text
alice 4 lần x $3: [True, True, True, False] spent = 9.0     ← lần 4 sẽ thành 12 > 10 → từ chối, không bị cộng
alice thêm $1 (vừa đủ 10): True spent = 10.0
alice thêm $0.01: False
bob (user khác) $5: True spent = 5.0                        ← budget tách riêng từng user
TTL key alice (giây): 2764800 | key: budget:alice:2026-11   ← 32 ngày, key theo tháng

# Process khác (redis-cli) đọc lại state, nên state không nằm trong RAM của app:
budget:bob:2026-11 = 5
budget:alice:2026-11 = 10
```

**Vì sao cần cả rate limit lẫn cost guard:** rate limit bảo vệ **tốc độ** (chống spam/DoS, chia đều tài nguyên: 10 req/phút); cost guard bảo vệ **tiền** (tổng chi phí trong ngày/tháng). Chỉ có rate limit thì 10 req/phút × 60 × 24 = 14 400 request/ngày/user vẫn có thể đốt rất nhiều tiền nếu mỗi request dài và tốn token. Chỉ có cost guard thì một client vẫn có thể bắn hàng nghìn request/giây làm sập service trước khi chạm budget. Hai lớp bổ sung cho nhau, cùng với auth (biết **ai** đang gọi để áp limit và budget theo user).

### Checkpoint 4

- **API key authentication:** header `X-API-Key` so với env `AGENT_API_KEY` qua dependency `verify_api_key` (4.1).
- **JWT flow:** login, nhận token ký HS256 có `exp`, gửi `Bearer`, server verify chữ ký và hạn mà không cần DB (4.2).
- **Rate limiting:** sliding window 10 req/phút/user, 100 với admin; vượt thì 429 + `Retry-After` (4.3). Ở Part 6 chuyển state sang Redis.
- **Cost guard với Redis:** key `budget:<user>:<YYYY-MM>`, kiểm tra và cộng atomic bằng Lua, reset theo tháng, vượt thì 402 (4.4).

---

## Part 5: Scaling & Reliability

> Máy làm bài là Windows. Python Windows không gửi được SIGTERM, nên phần graceful shutdown mình chạy bản develop **trong container** (dùng image `my-agent:develop` ở Part 2, mount thư mục `05-scaling-reliability/develop`, chạy `python app.py` làm PID 1) và gửi tín hiệu bằng `docker kill --signal TERM`.

### Exercise 5.1: Health checks (`05-scaling-reliability/develop/app.py`)

Hai endpoint đã có trong code:

```python
@app.get("/health")            # LIVENESS: process còn sống không?
def health():
    # trả 200 + uptime, version, environment, timestamp, checks (memory qua psutil: <90% "ok", ngược lại "degraded")
    ...

@app.get("/ready")             # READINESS: có nên nhận traffic không?
def ready():
    if not _is_ready:          # False khi đang khởi động (trước lifespan startup) và khi đang shutdown
        raise HTTPException(status_code=503, detail="Agent not ready. Check back in a few seconds.")
    return {"ready": True, "in_flight_requests": _in_flight_requests}
```

```text
$ curl -i localhost:8000/health
HTTP/1.1 200 OK
{"status":"ok","uptime_seconds":0.7,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T16:36:37.360487+00:00","checks":{"memory":{"status":"ok","note":"psutil not installed"}}}

$ curl -i localhost:8000/ready
HTTP/1.1 200 OK
{"ready":true,"in_flight_requests":1}     ← chính request /ready đang được đếm

$ curl -i -X POST "localhost:8000/ask?question=Long%20task"
HTTP/1.1 200 OK
{"answer":"Đây là câu trả lời từ AI agent (mock). ..."}
```

Ở bản production (`05-scaling-reliability/production/app.py`), `/ready` kiểm tra dependency thật: `_redis.ping()` lỗi thì trả **503** `Redis not available`. Load balancer sẽ không gửi traffic vào instance mất Redis, nhưng `/health` vẫn 200 để platform **không restart** container (restart không sửa được Redis).

**Liveness khác readiness ở đâu:**

| | `/health` (liveness) | `/ready` (readiness) |
|---|---|---|
| Câu hỏi | Process còn sống / có bị treo không? | Có nên gửi traffic vào instance này lúc này không? |
| Ai gọi | Platform / orchestrator (Docker `HEALTHCHECK`, Railway, K8s livenessProbe) | Load balancer / K8s readinessProbe |
| Fail thì | **Restart** container | **Ngừng route traffic** vào instance, không restart |
| Nên kiểm | Chỉ bản thân process, nhẹ, không phụ thuộc dịch vụ ngoài | Dependency cần để phục vụ (Redis, DB, model đã load), cờ startup/shutdown |

Nếu `/health` kiểm Redis thì khi Redis chết, **mọi** instance cùng bị restart liên tục mà vẫn không chạy được. Vì vậy Part 6 yêu cầu `/health` luôn 200, còn `/ready` mới trả 503.

### Exercise 5.2: Graceful shutdown

**Cách bản develop làm:**
1. **Ngừng nhận request mới:** uvicorn bắt SIGTERM, đóng socket lắng nghe (log `Shutting down`). Trong lifespan, `_is_ready = False` nên `/ready` trả 503 và load balancer ngừng gửi traffic.
2. **Hoàn thành request đang chạy:** middleware `track_requests` đếm `_in_flight_requests`. Uvicorn chờ các kết nối đang mở đóng hết (`Waiting for connections to close`, tối đa `timeout_graceful_shutdown=30`), lifespan chờ thêm cho đến khi `_in_flight_requests == 0` (tối đa 30 giây).
3. **Đóng kết nối / dọn dẹp:** phần sau `yield` của lifespan (bản này chỉ log; bản thật đóng Redis/DB pool ở đây).
4. **Thoát:** process kết thúc với exit code **0**.

Một signal handler đầy đủ theo khung của đề sẽ như sau. Với uvicorn thì **không cần** gọi `sys.exit()` trong handler, vì uvicorn đã tự bắt SIGTERM và chạy lifespan shutdown. Handler tự viết chỉ nên đặt cờ và log; gọi `sys.exit()` ngay trong handler sẽ cắt ngang request đang chạy.

```python
def shutdown_handler(signum, frame):
    global _is_ready
    _is_ready = False                      # 1. /ready → 503, LB ngừng gửi request mới
    logger.info(f"Received signal {signum}, draining {_in_flight_requests} in-flight requests")
    # 2 + 3 + 4: uvicorn chờ request đang chạy, gọi lifespan shutdown (đóng Redis/DB), rồi thoát exit 0
```

Trong log thật, dòng `Received signal 15 ...` của `handle_sigterm` in ra **sau cùng**, sau `Finished server process [1]`. Lý do: khi `uvicorn.run()` đang chạy, uvicorn thay handler SIGTERM bằng handler của nó, xong shutdown mới gọi lại handler gốc. Vì vậy việc "ngừng nhận request" thực tế do uvicorn và lifespan làm, không phải do `handle_sigterm`.

**Test 1: một request đang xử lý khi nhận SIGTERM** (script gửi `POST /ask`, sau 0.05 giây `docker kill --signal TERM`, rồi gửi thêm 1 request mới). Lặp 3 lần:

```text
=== lần 1
t=0.11s  gửi SIGTERM -> k5-p5dev
req 0:   200                    ← request đang chạy vẫn hoàn thành
req new: RemoteDisconnected     ← request mới sau SIGTERM bị từ chối
exit=0
INFO:     Shutting down
INFO:     172.17.0.1:37734 - "POST /ask?question=Long%20task HTTP/1.1" 200 OK   ← trả 200 SAU khi đã nhận SIGTERM
2026-11-26 16:37:28,526 INFO 🔄 Graceful shutdown initiated...
INFO:     Finished server process [1]

=== lần 2:  req 0: 200 | req new: ConnectionAbortedError | exit=0
=== lần 3:  req 0: 200 | req new: RemoteDisconnected     | exit=0   (log cũng có "Shutting down" trước "POST /ask ... 200")
```

Kết quả: cả 3 lần request đang chạy đều trả **200**, request mới bị từ chối, container thoát với **exit code 0**.

**Test 2: 20 request đồng thời, SIGTERM sau ~0.9 giây.** Kết quả: chỉ **2/20 trả 200**, 18 request bị `RemoteDisconnected`. Log server chỉ có 3 dòng `POST /ask` nghĩa là phần lớn request **chưa từng được uvicorn nhận**. Nguyên nhân nằm ở code: `ask_agent` là `async def` nhưng gọi `ask()` dùng `time.sleep()` đồng bộ, nên **chặn event loop**. Trong lúc đó uvicorn không `accept()` được kết nối mới, các kết nối nằm chờ trong backlog của socket. Khi SIGTERM đến, uvicorn đóng socket lắng nghe và các kết nối đang chờ bị reset. Graceful shutdown chỉ bảo vệ được request **đã được nhận**. Muốn an toàn khi tải cao thì:
- không gọi hàm blocking trong `async def` (dùng `def` để FastAPI chạy trong threadpool, hoặc `await asyncio.sleep` / client async);
- cho `/ready` trả 503 và chờ load balancer ngừng gửi traffic **trước khi** đóng socket (pre-stop delay vài giây).

### Exercise 5.3: Stateless design (`05-scaling-reliability/production/app.py`)

Code production đã ở dạng stateless. Mọi state của hội thoại nằm trong Redis, không nằm trong biến của process:

```python
def save_session(session_id, data, ttl_seconds=3600):
    _redis.setex(f"session:{session_id}", ttl_seconds, json.dumps(data))   # TTL 1 giờ, tự dọn

def load_session(session_id):
    data = _redis.get(f"session:{session_id}")
    return json.loads(data) if data else {}

def append_to_history(session_id, role, content):
    session = load_session(session_id)          # đọc từ Redis
    session.setdefault("history", []).append({...})
    session["history"] = session["history"][-20:]   # giữ tối đa 20 message
    save_session(session_id, session)           # ghi lại Redis
```

So với anti-pattern `conversation_history = {}` trong RAM: dict đó nằm riêng trong từng process. Chạy 3 instance thì request 1 vào instance A lưu history ở A, request 2 bị Nginx gửi sang B nên B không thấy gì; restart hay deploy là mất hết. Ngay cả **một** container với `--workers 2` cũng đã có 2 process, 2 dict khác nhau. Đưa state ra Redis thì instance nào cũng đọc được cùng một session, nên instance trở thành "dùng một lần": scale lên/xuống, restart, rolling deploy đều không mất dữ liệu.

Ba điểm mình thấy khi đọc code:
1. Nếu Redis không kết nối được lúc import, app **fallback sang `_memory_store` trong RAM** và chỉ `print` cảnh báo. Ở production nên fail (`/ready` 503) thay vì âm thầm chạy chế độ không scale được.
2. `append_to_history` đọc, sửa, ghi bằng 2 lệnh riêng (`GET` rồi `SETEX`), nên hai request cùng session đến 2 instance cùng lúc có thể ghi đè nhau và mất 1 message. Dùng `RPUSH` + `LTRIM` trên Redis list (như gợi ý `r.lrange(f"history:{user_id}", ...)` trong đề) thì atomic.
3. Trường `turn` bị lệch 1: history được đọc **sau** khi đã thêm câu hỏi hiện tại, rồi còn `+ 1`, nên lượt đầu của session mới trả `"turn": 2` (thấy trong output 5.4).

### Exercise 5.4: Load balancing

```text
$ cd 05-scaling-reliability/production && touch .env.local
$ docker compose -p k5-day14-scaling up -d --build --scale agent=3
$ docker compose -p k5-day14-scaling ps
NAME                       STATUS                    PORTS
k5-day14-scaling-agent-1   Up 6 seconds (healthy)    8000/tcp
k5-day14-scaling-agent-2   Up 6 seconds (healthy)    8000/tcp
k5-day14-scaling-agent-3   Up 6 seconds (healthy)    8000/tcp
k5-day14-scaling-nginx-1   Up 6 seconds              0.0.0.0:8080->80/tcp
k5-day14-scaling-redis-1   Up 17 seconds (healthy)   6379/tcp
```

10 request qua Nginx (cổng **8080**, endpoint **`POST /chat`**), in `served_by` trong body và header `X-Served-By` (Nginx gắn `$upstream_addr`):

```text
req 1  instance-49d229 redis  X-Served-By: 172.18.0.3:8000
req 2  instance-c02ed8 redis  X-Served-By: 172.18.0.4:8000
req 3  instance-6a9971 redis  X-Served-By: 172.18.0.5:8000
req 4  instance-49d229 redis  X-Served-By: 172.18.0.3:8000
req 5  instance-c02ed8 redis  X-Served-By: 172.18.0.4:8000
req 6  instance-6a9971 redis  X-Served-By: 172.18.0.5:8000
req 7  instance-49d229 redis  X-Served-By: 172.18.0.3:8000
req 8  instance-c02ed8 redis  X-Served-By: 172.18.0.4:8000
req 9  instance-6a9971 redis  X-Served-By: 172.18.0.5:8000
req 10 instance-49d229 redis  X-Served-By: 172.18.0.3:8000

$ docker compose -p k5-day14-scaling logs agent | grep "POST /chat" | awk '{print $1}' | sort | uniq -c
      4 agent-1        (172.18.0.3)
      3 agent-2        (172.18.0.4)
      3 agent-3        (172.18.0.5)
```

**Quan sát:**
- 3 instance được start, mỗi instance có `INSTANCE_ID` riêng.
- Nginx chia request theo **round-robin** đúng thứ tự .3, .4, .5, rồi lặp lại (4/3/3). DNS nội bộ của Docker trả 3 IP cho tên `agent`, Nginx đưa cả 3 vào `upstream agent_cluster`.
- Agent không publish cổng, chỉ Nginx mở `8080`. Mỗi agent bị giới hạn `cpus: 0.5`, `memory: 256M`.

**Khi một instance chết** (mình tự `docker stop k5-day14-scaling-agent-2` giữa hội thoại, xem 5.5): traffic tự chuyển sang 2 instance còn lại nhờ `proxy_next_upstream error timeout http_503` + `proxy_next_upstream_tries 3`. Tuy vậy request **đầu tiên** rơi vào instance chết mất **14.5 giây**: Nginx vẫn giữ IP cũ của agent-2, phải chờ kết nối timeout (`upstream timed out (110: Operation timed out) while connecting to upstream ... upstream: "http://172.18.0.4:8000/chat"`) rồi mới thử instance khác. Sau lần fail đó Nginx đánh dấu upstream hỏng (mặc định `max_fails=1`, `fail_timeout=10s`) nên các request sau không bị chậm. Muốn giảm thì đặt `proxy_connect_timeout 1s`, `max_fails`/`fail_timeout` rõ ràng, hoặc dùng LB có active health check theo `/ready`.

### Exercise 5.5: Test stateless

```text
$ python test_stateless.py
============================================================
Stateless Scaling Demo
============================================================

Session ID: a3c2d788-2290-4ee9-af0a-3571206a42cf

Request 1: [instance-c02ed8]
  Q: What is Docker?
  A: Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!...
Request 2: [instance-6a9971]
  Q: Why do we need containers?
Request 3: [instance-49d229]
  Q: What is Kubernetes?
Request 4: [instance-c02ed8]
  Q: How does load balancing work?
Request 5: [instance-6a9971]
  Q: What is Redis used for?
------------------------------------------------------------
Total requests: 5
Instances used: {'instance-6a9971', 'instance-49d229', 'instance-c02ed8'}
✅ All requests served despite different instances!

--- Conversation History ---
Total messages: 10
  [user]: What is Docker?...
  [assistant]: Container là cách đóng gói app để chạy ở mọi nơi. Build once...
  [user]: Why do we need containers?...
  ... (đủ 5 cặp user/assistant)
✅ Session history preserved across all instances via Redis!
```

**Giải thích:** 5 câu của **cùng một session** được **cả 3 instance** phục vụ luân phiên (c02ed8, 6a9971, 49d229, c02ed8, 6a9971), nhưng history vẫn đủ **10 message** theo đúng thứ tự. Mỗi instance trước khi trả lời đều đọc session từ Redis và ghi lại vào Redis, không instance nào giữ history trong RAM. Nếu dùng dict trong RAM, mỗi instance chỉ thấy 1–2 câu "của mình" và history trả về sẽ thiếu (và đổi theo instance nào trả lời request `/history`).

`test_stateless.py` **không tự tắt instance** nào, nên mình viết thêm một script nhỏ làm đúng kịch bản trong CODE_LAB: hội thoại 8 lượt, sau lượt 2 thì `docker stop` agent-2:

```text
Q1: 200 served_by=instance-49d229 upstream=172.18.0.3:8000 185 ms
Q2: 200 served_by=instance-6a9971 upstream=172.18.0.5:8000 128 ms
--- đã docker stop k5-day14-scaling-agent-2 ---
Q3: 200 served_by=instance-49d229 upstream=172.18.0.3:8000 145 ms
Q4: 200 served_by=instance-6a9971 upstream=172.18.0.4:8000, 172.18.0.5:8000 14486 ms   ← thử .4 (đã chết) → timeout → chuyển .5
Q5: 200 served_by=instance-49d229 upstream=172.18.0.3:8000 144 ms
Q6: 200 served_by=instance-6a9971 upstream=172.18.0.5:8000 142 ms
Q7: 200 served_by=instance-49d229 upstream=172.18.0.3:8000 167 ms
Q8: 200 served_by=instance-6a9971 upstream=172.18.0.5:8000 130 ms
history count: 16 | user msgs: ['Q1', 'Q2', 'Q3', 'Q4', 'Q5', 'Q6', 'Q7', 'Q8']
```

Mất một instance giữa chừng: **8/8 request vẫn 200** và history đủ **16 message (8 lượt)**, vì state nằm ở Redis chứ không ở instance vừa chết. Cái giá duy nhất là một request chậm 14.5 giây trong lúc Nginx phát hiện instance chết (xem 5.4). Dọn stack: `docker compose -p k5-day14-scaling down`.

### Checkpoint 5

- **Health và readiness:** `/health` trả 200 khi process sống; `/ready` trả 503 khi đang khởi động, đang tắt, hoặc mất Redis (5.1).
- **Graceful shutdown:** SIGTERM thì ngừng nhận mới, chờ request đang chạy, dọn dẹp, exit 0; đã kiểm bằng container thật, 3/3 lần request đang chạy trả 200 (5.2).
- **Stateless:** session/history trong Redis với TTL, không ở RAM (5.3).
- **Load balancing với Nginx:** round-robin qua DNS của Docker, `proxy_next_upstream` để failover; thấy rõ qua `X-Served-By` và log (5.4).
- **Test stateless:** 5 lượt qua 3 instance, history đủ 10 message; tắt 1 instance giữa chừng vẫn đủ 16 message (5.5).

---

## Part 6: Final Project (`06-lab-complete/`)

### Output `check_production_ready.py`

Chạy bản đầy đủ (có Docker) trong **WSL2 Ubuntu**, Python 3.12.16, `os.name = posix`, từ thư mục `06-lab-complete/`:

```text
$ python -c "import os; print(os.name)"
posix
$ python check_production_ready.py

================================================================
  Production Readiness Check — Day 14 Lab
================================================================

✅ 1. Dockerfile (multi-stage, < 500 MB)
     ✅ Dockerfile tồn tại
     ✅ requirements.txt tồn tại
     ✅ Multi-stage build (≥ 2 lệnh FROM)
     ✅ Base image gọn (slim / alpine / distroless) — stage cuối dùng python:3.11-slim
     ✅ Chạy bằng user non-root
     ✅ Có HEALTHCHECK
     ✅ Docker: build image thành công — 22s
     ✅ Docker: image < 500 MB — 273 MB
     ✅ Docker: container chạy được, GET /health → 200

✅ 2. docker-compose.yml (agent + redis)
     ✅ docker-compose.yml tồn tại
     ✅ Có service agent (build từ Dockerfile) + redis — services: agent, redis — đọc bằng docker compose config
     ✅ Service agent kết nối redis (REDIS_URL + depends_on)

✅ 3. .dockerignore
     ✅ .dockerignore tồn tại và có nội dung
     ✅ .dockerignore loại trừ .env (secrets)
     ✅ .dockerignore loại trừ __pycache__, venv

✅ 4. Health check endpoint (GET /health)
     ✅ Code có route /health
     ✅ Khi chạy: GET /health → 200 — uvicorn --workers 2

✅ 5. Readiness endpoint (GET /ready)
     ✅ Code có route /ready
     ✅ Khi chạy: GET /ready → 200
     ✅ Khi chạy: Redis mất kết nối → /ready 503 (còn /health vẫn 200)

✅ 6. API Key authentication
     ✅ Code đọc header X-API-Key
     ✅ Khi chạy: thiếu / sai API key → 401
     ✅ Khi chạy: API key đúng → 200

✅ 7. Rate limiting
     ✅ Code trả HTTP 429 khi vượt giới hạn
     ✅ Khi chạy: vượt giới hạn → 429 — 429 sau 5 request thành công (RATE_LIMIT_PER_MINUTE=5)
     ✅ Khi chạy: state nằm trong Redis — restart agent vẫn bị 429

✅ 8. Cost guard
     ✅ Code trả HTTP 402 khi hết budget
     ✅ Khi chạy: hết budget → 402 — 402 ở request thứ 1

✅ 9. Config từ environment variables
     ✅ app/config.py đọc biến môi trường
     ✅ .env.example liệt kê đủ biến cấu hình
     ✅ .env nằm trong .gitignore
     ✅ Không hard-code secret trong code
     ✅ Khi chạy: agent dùng AGENT_API_KEY và RATE_LIMIT_PER_MINUTE từ env

✅ 10. Structured logging
     ✅ Code ghi log dạng JSON
     ✅ Khi chạy: mọi dòng log của app là JSON hợp lệ — 17 dòng JSON

✅ 11. Graceful shutdown
     ✅ Code xử lý SIGTERM / lifespan shutdown
     ✅ Khi chạy: SIGTERM lúc đang có request → request vẫn 200, process tự thoát — exit code 0
     ✅ Docker: `docker stop` tắt êm (exit code 0, < 10s) — exit code 0, 1.1s

✅ 12. Public URL ready (Railway / Render config)
     ✅ Có railway.toml hoặc render.yaml (không chỉ toàn comment)
     ✅ railway.toml: builder + healthcheckPath = "/health"
     ✅ render.yaml: web service + healthCheckPath /health
     ✅ render.yaml: secret không ghi thẳng giá trị (generateValue / sync: false)
     ✅ App lắng nghe theo biến PORT do platform cấp

================================================================
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

Ghi chú: trước đó chạy bằng Python Windows được 11/12 (42/42 check), vì tiêu chí 11 bị ⚠️ "Windows không gửi được SIGTERM". Chạy trong WSL thì có thêm check SIGTERM ở runtime, nên đủ 43/43.

### Thiết kế

| Tiêu chí | Cách làm | File |
|---|---|---|
| 1. Dockerfile | 2 stage `python:3.11-slim`: builder tạo `/opt/venv` + `pip install`; runtime chỉ copy venv + `app/` + `utils/`, user `agent` (non-root), `HEALTHCHECK` gọi `/health`, `CMD sh -c "exec uvicorn ... --port ${PORT:-8000} --workers 2 --timeout-graceful-shutdown 8"` để uvicorn là PID 1. Image **273 MB** | `Dockerfile` |
| 2. Compose | `agent` build từ Dockerfile + `redis:7-alpine` có healthcheck và volume; agent `REDIS_URL=redis://redis:6379/0`, `depends_on: redis: condition: service_healthy`, `.env` là `required: false` | `docker-compose.yml` |
| 3. `.dockerignore` | Loại `.env*` (giữ `.env.example`), `__pycache__`, `venv`, `.git`, `*.md`, script chấm, `benchmark-observability/` | `.dockerignore` |
| 4. `/health` | Luôn 200, **không** chạm Redis (Redis chết thì platform không restart vòng lặp) | `app/main.py` |
| 5. `/ready` | 503 khi đang khởi động/tắt hoặc `PING` Redis lỗi; client Redis có timeout ngắn và không kết nối lúc import, nên agent khởi động được khi chưa có Redis | `app/main.py`, `app/redis_client.py` |
| 6. API key | `APIKeyHeader("X-API-Key")`, so bằng `hmac.compare_digest`; thiếu/sai → 401; server chưa đặt `AGENT_API_KEY` → từ chối tất cả (fail closed) | `app/auth.py` |
| 7. Rate limit | Sliding window trên Redis sorted set trong **một Lua script** (`ZREMRANGEBYSCORE` → `ZCARD` → `ZADD` → `PEXPIRE`), dùng `TIME` của Redis; atomic nên 2 worker/nhiều instance không cùng lọt qua; key là hash SHA-256 của API key; vượt → 429 + `Retry-After` | `app/rate_limiter.py` |
| 8. Cost guard | Ước lượng token (~4 ký tự/token) × giá gpt-4o-mini; `INCRBYFLOAT` vào `cost:daily:YYYY-MM-DD` và `cost:monthly:YYYY-MM` (MULTI/EXEC, có TTL); đã chạm `DAILY_BUDGET_USD` hoặc `MONTHLY_BUDGET_USD` → 402 | `app/cost_guard.py` |
| 9. Config | `Settings` đọc mọi giá trị qua `os.getenv` (có `load_dotenv(override=False)` cho local); `ENVIRONMENT=production` mà thiếu `AGENT_API_KEY` → không cho khởi động | `app/config.py`, `.env.example` |
| 10. Log JSON | `JsonFormatter` tự viết (`json.dumps`), logger `agent` không propagate; middleware ghi 1 dòng/request (`request_id`, `method`, `path`, `status`, `ms`); stack trace chỉ nằm trong log | `app/logging_setup.py`, `app/main.py` |
| 11. Graceful shutdown | Không tự đăng ký handler SIGTERM (tránh chặn handler của uvicorn). Uvicorn ngừng nhận kết nối, chờ request đang chạy (tối đa 8s), rồi lifespan đặt `ready=False` và đóng Redis. `/ask` là `def` (chạy trong threadpool) nên `time.sleep` của mock LLM không chặn event loop (bài học ở Part 5) | `app/main.py`, `Dockerfile` |
| 12. Deploy config | `railway.toml` (`builder = "DOCKERFILE"`, `healthcheckPath = "/health"`) và `render.yaml` (web docker + Key Value Redis, `AGENT_API_KEY` dùng `generateValue: true`, `REDIS_URL` lấy `fromService`) | `railway.toml`, `render.yaml` |

### Test tay bằng `docker compose` (agent + Redis, `RATE_LIMIT_PER_MINUTE=3`, key ngẫu nhiên trong `.env` tạm, đã xoá sau khi test)

```text
GET /health                       200  {"status":"ok","version":"1.0.0","environment":"staging",...}
GET /ready                        200  {"ready":true,"redis":"ok"}
POST /ask không key               401  {"detail":"Invalid or missing API key. Include header: X-API-Key: <key>"}
POST /ask sai key                 401  {"detail":"Invalid or missing API key. Include header: X-API-Key: <key>"}
POST /ask question rỗng           422  {"error":"Invalid request","details":[{"field":"question","msg":"String should have at least 1 character"}]}
POST /ask thiếu question          422  {"error":"Invalid request","details":[{"field":"question","msg":"Field required"}]}
POST /ask JSON hỏng               422  {"error":"Invalid request","details":[{"field":"body","msg":"JSON decode error"}]}
GET /ask (sai method)             405  {"detail":"Method Not Allowed"}
POST /ask đúng key #1..#3         200  {"question":"What is deployment?","answer":"Deployment là quá trình ...","usage":{...}}
POST /ask #4 (vượt limit 3)       HTTP/1.1 429 Too Many Requests  retry-after: 60
                                  {"detail":{"error":"Rate limit exceeded","limit_per_minute":3,"retry_after_seconds":60}}
--- docker compose stop redis ---
GET /health (Redis chết)          200
GET /ready (Redis chết)           503  {"ready":false,"reason":"redis unavailable"}
POST /ask (Redis chết)            503  {"error":"Service temporarily unavailable"}      ← không lộ stack trace
--- docker compose start redis ---
GET /ready (Redis lên lại)        200  {"ready":true,"redis":"ok"}
```

Log của agent (mỗi dòng 1 JSON):

```text
{"ts": "2026-11-26T16:49:08.997+00:00", "lvl": "INFO", "logger": "agent", "msg": "request", "event": "request", "request_id": "b1218458cda04e36", "method": "GET", "path": "/ready", "status": 503, "ms": 4022.4}
{"ts": "2026-11-26T16:49:14.005+00:00", "lvl": "ERROR", "logger": "agent", "msg": "redis unavailable", "event": "redis_error", "path": "/ask", "error": "ConnectionError"}
```

Lưu ý: khi Redis chết, `/ready` và `/ask` mất ~4s mới trả 503 (tra DNS tên `redis` của container đã dừng + timeout kết nối). Vẫn nằm trong giới hạn của script chấm (15s), nhưng nếu muốn nhanh hơn có thể cache kết quả ping vài giây.

**Vì sao `/health` trả 200 khi Redis chết còn `/ready` trả 503:** `/health` (liveness) trả lời "process còn sống không". Nếu nó phụ thuộc Redis thì khi Redis chết, platform sẽ restart **mọi** instance liên tục mà vẫn không chạy được. `/ready` (readiness) trả lời "có nên gửi traffic vào không": mất Redis thì rate limit và cost guard không hoạt động, nên instance tạm rút khỏi load balancer và tự quay lại khi Redis lên (như output trên).

---

## AI log

| # | Hỏi AI gì | Nhận được gì | Tự sửa / tự kiểm thế nào |
|---|-----------|--------------|--------------------------|
| 1 | (Claude Code) Đọc repo, tóm tắt yêu cầu và lập kế hoạch làm bài theo checkpoint | Bản tóm tắt rubric/luật và kế hoạch CP0–CP8 | Đối chiếu lại với `RUBRIC.md`, `CHECKPOINTS.md`, `SUBMISSION.md` |
| 2 | (Claude Code) Kiểm tra Docker/WSL, chạy Part 1 và viết câu trả lời | Lệnh kiểm tra, output curl của develop/production, bảng so sánh | Output trong bài là output chạy thật trên máy; tự kiểm lại phần giải thích logging bằng lệnh in log level |
| 3 | (Claude Code) Build/chạy image develop và production, chạy stack Compose, trả lời Part 2 | Lệnh build/run, số đo `docker images`, sơ đồ kiến trúc, giải thích multi-stage | Số MB là output `docker images`/`docker image inspect` trên máy mình; tự kiểm non-root (`whoami`), gcc có/không trong image, DNS nội bộ giữa các service |
| 4 | (Claude Code) Chạy Part 4 (API key, JWT, rate limit), viết cost guard Redis cho Exercise 4.4 | Output curl 401/403/200/429 (đã che token), phân tích thuật toán, bản cost guard dùng Lua script | Chạy thật 2 server và vòng lặp 20 request; test cost guard với container Redis thật (4 kịch bản: vượt budget, vừa đủ, tách user, TTL); tự đọc lại vì sao bản mẫu GET + INCRBYFLOAT bị race |
| 5 | (Claude Code) Chạy Part 5: probe, test SIGTERM trong container, stack 3 instance, `test_stateless.py`, kịch bản tắt 1 instance | Script gửi request + `docker kill --signal TERM`, script hội thoại có `docker stop`, phân tích log | Lặp test SIGTERM 3 lần và thử thêm 20 request đồng thời (phát hiện `time.sleep` chặn event loop); tự đối chiếu `X-Served-By` với IP container và số dòng log mỗi agent |
| 6 | (Claude Code) Viết code Part 6 (`app/*.py`, Dockerfile, compose, `.dockerignore`, `.env.example`, `railway.toml`, `render.yaml`) theo các tiêu chí của `check_production_ready.py` | Code hoàn chỉnh, giải thích thiết kế từng tiêu chí | Chạy script chấm bản đầy đủ: Windows 11/12 (thiếu SIGTERM), WSL2 Ubuntu **PASS 12/12 (43/43)**; test tay stack compose: 401/422/405/429, tắt Redis xem `/health` 200, `/ready` 503, `/ask` 503 không lộ stack trace; không sửa script chấm. **Cần tự đọc lại và giải thích được từng file trong `app/`** |
| 7 | (Claude Code) Cài WSL2 Ubuntu (`wsl --install -d Ubuntu`), Python 3.12 qua `uv`, bật Docker WSL integration, chạy `check_production_ready.py` bản đầy đủ trong WSL | Output `PASS 12/12 · 43/43 checks` | Kiểm `os.name` = `posix` và `docker run hello-world` trong Ubuntu trước khi chạy; output dán nguyên văn từ lần chạy đó |
| 8 | (Claude Code) Deploy agent Part 6 lên Railway (cài CLI, tạo project + Redis + service, biến môi trường không phải secret, `railway up`, `railway domain`), viết `DEPLOYMENT.md` và Part 3 | Lệnh Railway CLI, so sánh `railway.toml`/`render.yaml`, tóm tắt pipeline Cloud Run | Tự đăng nhập Railway và tự đặt `AGENT_API_KEY` (AI không thấy key); kiểm `/health` 200, `/ready` 200 có `redis: ok`, `/ask` không key 401; tự chạy lệnh có key và chụp ảnh; khi lệnh có key trả 401, AI đọc log Railway và kiểm độ dài/ký tự đầu của key (không in giá trị) → tìm ra BOM, mình đặt lại key |
