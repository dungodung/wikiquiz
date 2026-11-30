import os
from urllib.parse import quote_plus

TOOLSDB_HOST = "tools.db.svc.wikimedia.cloud"


def _flag(name: str, default: str = "0") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


def _db_uri() -> str:
    # Explicit URL wins (handy for local MariaDB or tests).
    explicit = os.environ.get("DATABASE_URL")
    if explicit:
        return explicit
    # TOOL_TOOLSDB_USER/PASSWORD are the read-only envvars Toolforge provisions
    # per tool; prefer them so the credential is never copied by hand.
    toolsdb_user = os.environ.get("TOOL_TOOLSDB_USER")
    user = toolsdb_user or os.environ.get("DB_USER")
    if not user:
        # Local development: SQLite file in the Flask instance folder.
        return "sqlite:///wikiquiz.db"
    password = os.environ.get("TOOL_TOOLSDB_PASSWORD") or os.environ.get("DB_PASSWORD", "")
    host = os.environ.get("DB_HOST") or (TOOLSDB_HOST if toolsdb_user else "127.0.0.1")
    port = os.environ.get("DB_PORT", "3306")
    name = os.environ.get("DB_NAME") or (f"{toolsdb_user}__wikiquiz" if toolsdb_user else "wikiquiz")
    return (
        f"mysql+pymysql://{quote_plus(user)}:{quote_plus(password)}@{host}:{port}/{name}"
        "?charset=utf8mb4"
    )


def _engine_options(uri: str) -> dict:
    if uri.startswith("mysql"):
        # ToolsDB drops idle connections; recycle well before that.
        return {"pool_pre_ping": True, "pool_recycle": 280}
    return {}


ON_TOOLFORGE = bool(os.environ.get("TOOL_TOOLSDB_USER"))


class BaseConfig:
    SECRET_KEY = os.environ.get("SECRET_KEY", "")
    SQLALCHEMY_DATABASE_URI = _db_uri()
    SQLALCHEMY_ENGINE_OPTIONS = _engine_options(SQLALCHEMY_DATABASE_URI)
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = ON_TOOLFORGE
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 24 * 30

    WIKIQUIZ_OAUTH_CLIENT_ID = os.environ.get("WIKIQUIZ_OAUTH_CLIENT_ID", "")
    WIKIQUIZ_OAUTH_CLIENT_SECRET = os.environ.get("WIKIQUIZ_OAUTH_CLIENT_SECRET", "")
    WIKIQUIZ_OAUTH_REDIRECT_URI = os.environ.get("WIKIQUIZ_OAUTH_REDIRECT_URI", "")
    WIKIQUIZ_USER_AGENT = os.environ.get(
        "WIKIQUIZ_USER_AGENT",
        "WikiQuiz/0.1 (https://wikiquiz.toolforge.org; https://github.com/dungodung/wikiquiz) python-requests",
    )
    # Comma-separated list of origins allowed to open Socket.IO connections.
    # Empty = same origin only (the Socket.IO default).
    WIKIQUIZ_ALLOWED_ORIGINS = [
        o.strip() for o in os.environ.get("WIKIQUIZ_ALLOWED_ORIGINS", "").split(",") if o.strip()
    ]
    WIKIQUIZ_SOURCE_URL = "https://github.com/dungodung/wikiquiz"

    # Local-only login bypass: lets you log in as any username without OAuth.
    # Refused on Toolforge (see create_app).
    DEV_LOGIN = _flag("DEV_LOGIN")
    CSRF_ENABLED = True
    # Background tasks that auto-close questions when their timer runs out.
    WIKIQUIZ_TIMERS = True
    # When False, Commons lookups are never made (tests).
    WIKIQUIZ_COMMONS_ONLINE = True


class TestConfig(BaseConfig):
    TESTING = True
    SECRET_KEY = "test-secret"
    SQLALCHEMY_DATABASE_URI = os.environ.get("TEST_DATABASE_URI", "sqlite://")
    SQLALCHEMY_ENGINE_OPTIONS: dict = {}
    DEV_LOGIN = True
    CSRF_ENABLED = False
    WIKIQUIZ_TIMERS = False
    WIKIQUIZ_COMMONS_ONLINE = False
    SESSION_COOKIE_SECURE = False
