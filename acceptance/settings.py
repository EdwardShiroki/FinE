"""FinE settings for isolated child processes."""

import os

from fine_project.settings import *

SECRET_KEY = os.environ["FINE_AT_SECRET"]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["FINE_AT_DB"],
        "USER": os.environ["FINE_AT_ROLE"],
        "PASSWORD": os.environ["FINE_AT_PASSWORD"],
        "HOST": os.environ["FINE_AT_PG"],
    }
}
CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": os.environ["FINE_AT_REDIS_URL"],
        "KEY_PREFIX": os.environ["FINE_AT_CACHE_PREFIX"],
        "TIMEOUT": None,
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            "SOCKET_CONNECT_TIMEOUT": 2,
            "SOCKET_TIMEOUT": 2,
        },
    }
}
MEDIA_ROOT = os.environ["FINE_AT_MEDIA"]
STATIC_ROOT = os.environ["FINE_AT_STATIC"]
ALLOWED_HOSTS = ["127.0.0.1"]
CSRF_TRUSTED_ORIGINS = []
YANDEX_MAPS_API_KEY = "acceptance-maps"
YANDEX_GEOCODER_API_KEY = "acceptance-geocoder"
YANDEX_GEOCODER_REFERER = "https://127.0.0.1/"
SESSION_COOKIE_SECURE = os.environ.get("FINE_AT_SECURE") == "1"
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
