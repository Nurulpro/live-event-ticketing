import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only")
os.environ["PAYMENT_WEBHOOK_SECRET"] = "whsec_fullstack_test"  # published in Appendix C of the brief

from .settings import *  # noqa: E402, F403
from .settings import DATABASES, REST_FRAMEWORK  # noqa: E402

# Parallel tests use one real connection per thread, so no pool in between.
DATABASES["default"]["OPTIONS"] = {}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
CELERY_TASK_ALWAYS_EAGER = True
AFTER_COMMIT_IN_BACKGROUND = False
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": {"login": None}}
