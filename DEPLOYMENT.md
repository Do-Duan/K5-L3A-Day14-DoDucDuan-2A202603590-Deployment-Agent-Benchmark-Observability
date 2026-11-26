# Deployment Information

## Public URL

https://agent-production-38b7e5bb.up.railway.app

## Platform

**Railway**: project `k5-day14-agent`, environment `production`, gồm 2 service:

| Service | Nguồn | Vai trò |
|---|---|---|
| `agent` | `railway up` từ thư mục `06-lab-complete/` (builder `DOCKERFILE`, theo `railway.toml`) | Agent Part 6, 2 uvicorn worker, healthcheck `/health` |
| `Redis` | Railway Redis database | State của rate limiter và cost guard, agent nối qua mạng nội bộ `redis.railway.internal` |

Cách deploy:

```bash
npm i -g @railway/cli
railway login
cd 06-lab-complete
railway init --name k5-day14-agent
railway add --database redis
railway add --service agent \
  --variables 'ENVIRONMENT=production' --variables 'REDIS_URL=${{Redis.REDIS_URL}}' \
  --variables 'RATE_LIMIT_PER_MINUTE=10' --variables 'DAILY_BUDGET_USD=5' \
  --variables 'MONTHLY_BUDGET_USD=10' --variables 'LOG_LEVEL=INFO'
# Secret: sinh ngẫu nhiên và đặt thẳng lên Railway, không in ra, không ghi file
# PowerShell: sinh key vào biến rồi đặt (KHÔNG dùng pipe `|` — PowerShell 5.1 chèn BOM U+FEFF vào đầu chuỗi)
$k = python -c "import secrets;print(secrets.token_urlsafe(32))"; railway variable set "AGENT_API_KEY=$k" --service agent; Remove-Variable k
railway up --service agent --ci
railway domain --service agent
```

## Test Commands

Đặt `BASE` là URL public và `AGENT_API_KEY` là key đã đặt trên Railway (xem bằng `railway variable list --service agent`). Mỗi lệnh chỉ in mã HTTP nên chụp ảnh không lộ key.

```bash
BASE=https://agent-production-38b7e5bb.up.railway.app
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     # 200
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      # 200
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'   # 401
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'   # 200
```

Kết quả đã chạy (2026-11-26, sau khi đặt lại key — ảnh [screenshots/test.png](screenshots/test.png)):

```text
200      # /health
200      # /ready
401      # /ask không có key
200      # /ask có key
```

Nội dung trả về:

```text
$ curl -sS $BASE/health
{"status":"ok","version":"1.0.0","environment":"production","uptime_seconds":27.5,"timestamp":"2026-11-26T17:22:55.988358+00:00"}

$ curl -sS $BASE/ready
{"ready":true,"redis":"ok"}          ← agent kết nối được Redis trên Railway

$ curl -sS -o /dev/null -w '%{http_code}\n' $BASE/docs
404                                  ← Swagger UI tắt khi ENVIRONMENT=production
```

### Health Check

```bash
curl https://agent-production-38b7e5bb.up.railway.app/health
# {"status":"ok","version":"1.0.0","environment":"production",...}
```

### API Test (with authentication)

```bash
curl -X POST https://agent-production-38b7e5bb.up.railway.app/ask \
  -H "X-API-Key: $AGENT_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"user_id": "test", "question": "Hello"}'
```

### Sự cố khi deploy: lệnh có key trả 401

Lần đầu đặt key bằng `python ... | railway variable set AGENT_API_KEY --stdin` trong PowerShell 5.1, lệnh 4 bị từ chối. Log của agent trên Railway cho thấy `/ask` trả **401** (không phải lỗi route). Kiểm tra độ dài key (không in giá trị): 44 ký tự thay vì 43, ký tự đầu là `U+FEFF` (BOM) do PowerShell chèn khi pipe sang chương trình ngoài. `curl` không gửi ký tự đó nên `hmac.compare_digest` so không khớp → 401. Sửa: đặt lại key qua đối số (`"AGENT_API_KEY=$k"`), không pipe; key mới 43 ký tự ASCII, Railway tự redeploy, lệnh 4 trả 200.

## Environment Variables Set

Đặt trên Railway (service `agent` → Variables), **không** ghi trong code hay trong repo:

| Biến | Giá trị | Ghi chú |
|---|---|---|
| `AGENT_API_KEY` | *(secret, 43 ký tự ngẫu nhiên)* | Đặt bằng `railway variable set`, không xuất hiện trong repo |
| `REDIS_URL` | `${{Redis.REDIS_URL}}` | Tham chiếu biến của service Redis → `redis://default:***@redis.railway.internal:6379` |
| `ENVIRONMENT` | `production` | Thiếu `AGENT_API_KEY` thì agent không khởi động (fail fast) |
| `RATE_LIMIT_PER_MINUTE` | `10` | |
| `DAILY_BUDGET_USD` | `5` | |
| `MONTHLY_BUDGET_USD` | `10` | |
| `LOG_LEVEL` | `INFO` | |
| `PORT` | do Railway cấp (`8080`) | Dockerfile đọc `${PORT:-8000}`; log startup ghi `"port": 8080` |

## Screenshots

- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)
