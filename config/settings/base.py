from pathlib import Path

import environ
from celery.schedules import crontab

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

# SECRET_KEY, DEBUG and ALLOWED_HOSTS are defined in dev.py / prod.py.

ADMIN_URL = env("ADMIN_URL", default="admin/")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "accounts",
    "audit",
    "classification",
    "documents",
    "processing",
    "extraction",
    "workflows",
    "notifications",
    "analytics",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "notifications.context_processors.unread_count",
            ],
        },
    },
]

DATABASES = {
    "default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "accounts:login"
PASSWORD_RESET_TIMEOUT = 60 * 60 * 3  # 3 hours

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

# Uploaded documents live here. There is deliberately NO MEDIA_URL route:
# documents are only served through authorization-checked views.
MEDIA_ROOT = env("MEDIA_ROOT", default="") or str(BASE_DIR / "private_media")
FILE_UPLOAD_PERMISSIONS = 0o640

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

X_FRAME_OPTIONS = "SAMEORIGIN"  # document preview is framed by our own pages

# Email
vars().update(env.email_url("EMAIL_URL", default="consolemail://"))
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="ADPS <noreply@example.com>")
NOTIFICATION_EMAIL_ENABLED = env.bool("NOTIFICATION_EMAIL_ENABLED", default=False)

# Client IP detection (rate limiting, audit). 0 = use REMOTE_ADDR.
TRUSTED_PROXY_COUNT = env.int("TRUSTED_PROXY_COUNT", default=0)

# ---------------------------------------------------------------------------
# Celery
# ---------------------------------------------------------------------------
REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", default=False)
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SOFT_TIME_LIMIT = 840
CELERY_TASK_TIME_LIMIT = 900
CELERY_TIMEZONE = TIME_ZONE
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BEAT_SCHEDULE = {
    "run-scheduled-workflows": {
        "task": "workflows.tasks.run_scheduled_workflows",
        "schedule": 60.0,
    },
    "run-due-followups": {
        "task": "workflows.tasks.run_due_followups",
        "schedule": 60.0,
    },
    "cleanup-stale-jobs": {
        "task": "processing.tasks.cleanup_stale_jobs",
        "schedule": 600.0,
    },
    "check-contract-expirations": {
        "task": "notifications.tasks.check_contract_expirations",
        "schedule": crontab(hour=6, minute=0),
    },
}

# ---------------------------------------------------------------------------
# ADPS application settings
# ---------------------------------------------------------------------------
MAX_UPLOAD_SIZE_MB = env.int("MAX_UPLOAD_SIZE_MB", default=20)
MAX_UPLOAD_SIZE = MAX_UPLOAD_SIZE_MB * 1024 * 1024
MAX_FILES_PER_UPLOAD = env.int("MAX_FILES_PER_UPLOAD", default=10)
MAX_PDF_PAGES = env.int("MAX_PDF_PAGES", default=200)
MAX_IMAGE_PIXELS = env.int("MAX_IMAGE_PIXELS", default=60_000_000)
MAX_ZIP_UNCOMPRESSED_MB = env.int("MAX_ZIP_UNCOMPRESSED_MB", default=200)
MAX_SPREADSHEET_ROWS = env.int("MAX_SPREADSHEET_ROWS", default=5000)
MAX_STORED_TEXT_CHARS = env.int("MAX_STORED_TEXT_CHARS", default=2_000_000)
MIN_TEXT_CHARS_PER_PAGE = env.int("MIN_TEXT_CHARS_PER_PAGE", default=25)
PROCESSING_TIME_BUDGET = env.int("PROCESSING_TIME_BUDGET", default=600)  # seconds
STALE_JOB_MINUTES = env.int("STALE_JOB_MINUTES", default=30)
OCR_QUEUE_PDF_SIZE_MB = env.int("OCR_QUEUE_PDF_SIZE_MB", default=2)

OCR_ENABLED = env.bool("OCR_ENABLED", default=True)
TESSERACT_CMD = env("TESSERACT_CMD", default="")
OCR_LANGUAGE = env("OCR_LANGUAGE", default="eng")
OCR_DPI = env.int("OCR_DPI", default=200)
OCR_MAX_PAGES = env.int("OCR_MAX_PAGES", default=50)
OCR_PAGE_TIMEOUT = env.int("OCR_PAGE_TIMEOUT", default=60)
OCR_MIN_CONFIDENCE = env.float("OCR_MIN_CONFIDENCE", default=60.0)

CLASSIFIER_BACKEND = env(
    "CLASSIFIER_BACKEND", default="classification.services.classifier.RuleBasedClassifier"
)
EXTRACTION_DAY_FIRST = env.bool("EXTRACTION_DAY_FIRST", default=True)

# Optional AI/LLM extraction. Disabled unless LLM_PROVIDER, LLM_API_KEY and LLM_MODEL are set.
LLM_PROVIDER = env("LLM_PROVIDER", default="")  # "anthropic" | "openai"
LLM_API_KEY = env("LLM_API_KEY", default="")
LLM_MODEL = env("LLM_MODEL", default="")
LLM_BASE_URL = env("LLM_BASE_URL", default="")
LLM_TIMEOUT = env.int("LLM_TIMEOUT", default=60)
LLM_MIN_CONFIDENCE = env.float("LLM_MIN_CONFIDENCE", default=0.75)

ALLOW_USER_WORKFLOWS = env.bool("ALLOW_USER_WORKFLOWS", default=True)
CONTRACT_EXPIRY_WARNING_DAYS = env.int("CONTRACT_EXPIRY_WARNING_DAYS", default=30)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"}
    },
    "root": {"handlers": ["console"], "level": "INFO"},
}
