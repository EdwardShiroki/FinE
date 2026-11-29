"""Atomic rolling-window limits shared by all application workers."""
import threading
import time
import uuid
from django.core.cache import cache

_lock = threading.Lock()
_script = '''
local now = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - tonumber(ARGV[2]))
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[3]) then return 0 end
redis.call('ZADD', KEYS[1], now, ARGV[4])
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[2]) + 1)
return 1
'''


def allow(key, limit=60, seconds=60):
    now = time.time()
    if hasattr(cache, 'client'):
        client = cache.client.get_client(write=True)
        return bool(client.eval(_script, 1, cache.make_key(key), now, seconds, limit, uuid.uuid4().hex))
    with _lock:
        values = [v for v in cache.get(key, []) if v > now - seconds]
        if len(values) >= limit:
            return False
        cache.set(key, values + [now], seconds + 1)
        return True
