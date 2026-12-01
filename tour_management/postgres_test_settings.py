"""Optional PostgreSQL settings for row-lock/concurrency regression tests."""

import os

from .test_settings import *  # noqa: F403

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("TOUR_TEST_PG_DB", "tour_guide"),
        "USER": os.getenv("TOUR_TEST_PG_USER", "postgres"),
        "PASSWORD": os.getenv("TOUR_TEST_PG_PASSWORD", ""),
        "HOST": os.getenv("TOUR_TEST_PG_HOST", "localhost"),
        "PORT": os.getenv("TOUR_TEST_PG_PORT", "5432"),
        "OPTIONS": {"options": "-c lock_timeout=5000 -c statement_timeout=15000"},
    }
}
