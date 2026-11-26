"""
Rate limiting (tiêu chí 7) — sliding window trên Redis sorted set.

  • Mỗi API key tối đa RATE_LIMIT_PER_MINUTE request trong 60 giây
  • Vượt giới hạn → HTTP 429 + header Retry-After
  • State nằm trong Redis: mọi worker / instance dùng chung, restart agent không mất
"""
import hashlib
import math
import uuid

from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

WINDOW_SECONDS = 60

# Chạy nguyên khối trong Redis (atomic) để 2 worker gọi cùng lúc không cùng lọt qua.
# Dùng đồng hồ của Redis (TIME) → mọi instance chung một mốc thời gian.
#   KEYS[1] = key của client; ARGV = limit, window (giây), member duy nhất
#   Trả về {1, còn lại} nếu cho qua, {0, retry_after_ms} nếu bị chặn.
_SLIDING_WINDOW = r.register_script("""
local t = redis.call('TIME')
local now_ms = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local window_ms = tonumber(ARGV[2]) * 1000
local limit = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, now_ms - window_ms)
local count = redis.call('ZCARD', KEYS[1])
if count >= limit then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  return {0, tonumber(oldest[2]) + window_ms - now_ms}
end
redis.call('ZADD', KEYS[1], now_ms, ARGV[3])
redis.call('PEXPIRE', KEYS[1], window_ms)
return {1, limit - count - 1}
""")


def _bucket_key(api_key: str) -> str:
    # Không lưu API key thô trong Redis — chỉ lưu hash
    return "ratelimit:" + hashlib.sha256(api_key.encode()).hexdigest()[:24]


def check_rate_limit(key: str) -> int:
    """Raise 429 khi vượt giới hạn; trả về số request còn lại trong cửa sổ."""
    limit = settings.rate_limit_per_minute
    allowed, value = _SLIDING_WINDOW(
        keys=[_bucket_key(key)], args=[limit, WINDOW_SECONDS, uuid.uuid4().hex]
    )
    if not allowed:
        retry_after = max(1, math.ceil(int(value) / 1000))
        raise HTTPException(
            status_code=429,
            detail={"error": "Rate limit exceeded", "limit_per_minute": limit,
                    "retry_after_seconds": retry_after},
            headers={"Retry-After": str(retry_after),
                     "X-RateLimit-Limit": str(limit),
                     "X-RateLimit-Remaining": "0"},
        )
    return int(value)
