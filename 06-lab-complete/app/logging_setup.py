"""Structured logging — mỗi dòng log của app là đúng 1 JSON object (tiêu chí 10)."""
import json
import logging
import sys
from datetime import datetime, timezone

# Các thuộc tính chuẩn của LogRecord — phần còn lại (truyền qua extra=...) được đưa vào JSON
_STD_ATTRS = set(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "lvl": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key not in _STD_ATTRS and not key.startswith("_"):
                entry[key] = value
        if record.exc_info:
            # Stack trace chỉ nằm trong log (1 dòng JSON), không bao giờ trả về cho client
            entry["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def get_logger(level: str = "INFO") -> logging.Logger:
    logger = logging.getLogger("agent")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.propagate = False  # không để root/uvicorn in lại dưới dạng text
    logger.setLevel(level)
    return logger
