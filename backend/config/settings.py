"""Django settings for the offline School Result Management System.

Configuration is resolved from (in order):
1. SCHOOLRESULT_CONFIG environment variable (path to configuration.json)
2. %PROGRAMDATA%\\SchoolResult\\configuration.json (installed deployment)
3. backend/configuration.local.json (development override)
4. Built-in development defaults
"""
import json
import os
import secrets
import sys
from pathlib import Path

from config.branding import DATA_DIR_NAME, PRODUCT_NAME, PRODUCT_SHORT

FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    APP_HOME = Path(sys.executable).resolve().parent
    RESOURCE_ROOT = Path(getattr(sys, "_MEIPASS", str(APP_HOME)))
    BASE_DIR = RESOURCE_ROOT
    PROJECT_ROOT = APP_HOME
else:
    BASE_DIR = Path(__file__).resolve().parent.parent      # .../SchoolResult/backend
    PROJECT_ROOT = BASE_DIR.parent                          # .../SchoolResult
    APP_HOME = PROJECT_ROOT
    RESOURCE_ROOT = PROJECT_ROOT
FRONTEND_DIR = RESOURCE_ROOT / "frontend"
TEMPLATES_DIR = FRONTEND_DIR / "templates"
STATIC_SRC_DIR = FRONTEND_DIR / "static"


def _program_data() -> Path:
    return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / DATA_DIR_NAME


def _load_config() -> dict:
    candidates = [
        os.environ.get("SCHOOLRESULT_CONFIG"),
        str(_program_data() / "configuration.json"),
        str(PROJECT_ROOT / "backend" / "configuration.local.json"),
        str(APP_HOME / "configuration.local.json"),
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            try:
                with open(candidate, encoding="utf-8") as handle:
                    return json.load(handle)
            except (OSError, json.JSONDecodeError):
                continue
    return {}


CONFIG = _load_config()
DATA_DIR = Path(
    CONFIG.get("data_dir")
    or (_program_data() if FROZEN else PROJECT_ROOT / "storage")
)
DATA_DIR.mkdir(parents=True, exist_ok=True)
for _sub in ("media", "generated_reports", "backups", "logs", "staticfiles", "tmp"):
    (DATA_DIR / _sub).mkdir(parents=True, exist_ok=True)

SECRET_KEY = CONFIG.get("secret_key") or os.environ.get("SCHOOLRESULT_SECRET_KEY") or (
    "dev-only-insecure-key-" + "change-in-installer-0x9f2"
)
DEBUG = bool(CONFIG.get("debug", os.environ.get("SCHOOLRESULT_DEBUG") == "1"))

ALLOWED_HOSTS = ["*"]  # LAN server; access control is enforced by firewall + auth

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    # Project apps
    "accounts",
    "school",
    "academics",
    "students",
    "teachers",
    "assessments",
    "scoring",
    "results",
    "reports",
    "analytics",
    "audit",
    "backups",
    "api",
    "mobile",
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
    "school.middleware.SetupWizardMiddleware",
    "school.middleware.NoCacheForAuthenticatedMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [TEMPLATES_DIR],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "school.context_processors.school_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

_db = CONFIG.get("database", {})
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("SCHOOLRESULT_DB_NAME", _db.get("name", "schoolresult")),
        "USER": os.environ.get("SCHOOLRESULT_DB_USER", _db.get("user", "schooladmin")),
        "PASSWORD": os.environ.get("SCHOOLRESULT_DB_PASSWORD", _db.get("password", "schooladmin_dev_pw")),
        "HOST": os.environ.get("SCHOOLRESULT_DB_HOST", _db.get("host", "127.0.0.1")),
        "PORT": os.environ.get("SCHOOLRESULT_DB_PORT", str(_db.get("port", 5544))),
        "CONN_MAX_AGE": 60,
    }
}

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = DATA_DIR / "staticfiles"
STATICFILES_DIRS = [STATIC_SRC_DIR]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

MEDIA_URL = "/media/"
MEDIA_ROOT = DATA_DIR / "media"
GENERATED_REPORTS_ROOT = DATA_DIR / "generated_reports"
BACKUP_ROOT = DATA_DIR / "backups"
BACKUP_KEEP = int(os.environ.get("SCHOOLRESULT_BACKUP_KEEP", CONFIG.get("backup_keep", 30)))
PG_BIN = CONFIG.get("pg_bin") or os.environ.get("SCHOOLRESULT_PG_BIN", "")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login/"

SESSION_COOKIE_AGE = 60 * 60 * 12
SESSION_SAVE_EVERY_REQUEST = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False  # the PWA reads the token for fetch() calls
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
DATA_UPLOAD_MAX_MEMORY_SIZE = 8 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 8 * 1024 * 1024

USE_HTTPS = bool(CONFIG.get("https", os.environ.get("SCHOOLRESULT_HTTPS") == "1"))
if USE_HTTPS:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

SERVER = {
    "host": CONFIG.get("server", {}).get("host", "0.0.0.0"),
    "port": int(CONFIG.get("server", {}).get("port", 8000)),
    "https_port": int(CONFIG.get("server", {}).get("https_port", 8443)),
    "lan_hostname": CONFIG.get("server", {}).get("lan_hostname", "schoolresult.local"),
}
PUBLIC_BASE_URL = CONFIG.get("server", {}).get("public_url", "")
CERT_DIR = Path(CONFIG.get("cert_dir") or (_program_data() / "certs"))
HTTPS_CERT = CERT_DIR / "server.crt"
HTTPS_KEY = CERT_DIR / "server.key"

LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_WINDOW_MINUTES = 10

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {"format": "{levelname} {asctime} {name} {message}", "style": "{"},
    },
    "handlers": {
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(DATA_DIR / "logs" / "app.log"),
            "maxBytes": 5 * 1024 * 1024,
            "backupCount": 5,
            "formatter": "verbose",
        },
        "console": {"class": "logging.StreamHandler", "formatter": "verbose"},
    },
    "root": {"handlers": ["file"] + (["console"] if DEBUG else []), "level": "INFO"},
}

APP_VERSION = "1.2.2"
APP_NAME = PRODUCT_NAME
APP_SHORT_NAME = PRODUCT_SHORT


def _ensure_dev_secret() -> None:
    """Warn loudly if a production deployment is using the fallback key."""
    if not CONFIG.get("secret_key") and not DEBUG:
        import logging

        logging.getLogger(__name__).warning(
            "No configuration.json secret_key found; using insecure development key."
        )


_ensure_dev_secret()
