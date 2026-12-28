"""Fixed-window rate limiting in Redis. Fails open if Redis is down: availability of lead capture
matters more than perfect limiting, and every write path has its own idempotency."""
import logging
import time

import redis

from growthos.config import get_settings
from growthos.core.errors import RateLimited

log = logging.getLogger(__name__)
_client: "redis.Redis | None" = None


def client() -> "redis.Redis":
    global _client
    if _client is None:
        _client = redis.Redis.from_url(get_settings().redis_url, socket_timeout=2, socket_connect_timeout=2)
    return _client


def hit(key: str, limit: int, window: int = 60) -> None:
    if not get_settings().rate_limit_enabled:
        return
    bucket = f"rl:{key}:{int(time.time()) // window}"
    try:
        pipe = client().pipeline()
        pipe.incr(bucket)
        pipe.expire(bucket, window)
        count = int(pipe.execute()[0])
    except redis.RedisError:
        log.warning("rate limiter unavailable")
        return
    if count > limit:
        raise RateLimited("Too many requests. Wait a minute and try again.")
