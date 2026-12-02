import os

from flask import Flask, g, render_template
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from . import csrf, i18n
from .i18n import N_, _
from .config import ON_TOOLFORGE, BaseConfig
from .extensions import db, migrate, socketio

__version__ = "0.1.0"


def create_app(config_object=None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_object or BaseConfig)
    os.makedirs(app.instance_path, exist_ok=True)

    if ON_TOOLFORGE and app.config["DEV_LOGIN"]:
        raise RuntimeError("DEV_LOGIN must never be enabled on Toolforge.")
    if not app.config["SECRET_KEY"]:
        if ON_TOOLFORGE:
            raise RuntimeError("SECRET_KEY must be set (toolforge envvars create SECRET_KEY ...).")
        app.config["SECRET_KEY"] = "dev-only-insecure-key"

    db.init_app(app)
    migrate.init_app(app, db, render_as_batch=True)
    socketio.init_app(
        app,
        async_mode="threading",
        cors_allowed_origins=app.config["WIKIQUIZ_ALLOWED_ORIGINS"] or None,
        ping_interval=20,
        ping_timeout=30,
    )
    # Wrap *after* Socket.IO so its endpoint also sees the forwarded scheme/host
    # (needed for the same-origin check behind the Toolforge proxy).
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    csrf.init_app(app)
    i18n.init_app(app)

    from . import auth, live
    from .views import api, host, main, play, quizzes

    app.before_request(auth.load_current_user)
    app.before_request(_load_preferences)
    for bp in (auth.bp, main.bp, quizzes.bp, api.bp, host.bp, play.bp):
        app.register_blueprint(bp)
    live.init_app(app)

    @app.context_processor
    def _globals():
        return {
            "current_user": g.get("user"),
            "source_url": app.config["WIKIQUIZ_SOURCE_URL"],
            "version": __version__,
            "lang": g.get("lang", i18n.DEFAULT),
            "theme": g.get("theme", "auto"),
        }

    @app.errorhandler(HTTPException)
    def _http_error(err):
        name, default_description = ERROR_TEXTS.get(err.code, (err.name, err.description))
        # Keep a specific description passed to abort(); replace Werkzeug's generic one.
        generic = err.description == type(err).description
        return render_template(
            "error.html",
            code=err.code,
            name=_(name),
            description=_(default_description) if generic else err.description,
        ), err.code

    return app


ERROR_TEXTS = {
    400: (N_("Bad request"), N_("Something was wrong with that request. Go back and try again.")),
    403: (N_("Forbidden"), N_("You don't have permission to do that.")),
    404: (N_("Not found"), N_("There is nothing here. Check the address and try again.")),
    405: (N_("Method not allowed"), N_("That action isn't possible on this page.")),
    500: (N_("Server error"), N_("Something went wrong on our side. Please try again in a moment.")),
    503: (N_("Service unavailable"), N_("This part of WikiQuiz is not available right now.")),
}


def _load_preferences():
    """Interface language and theme for this request (anonymous visitors get the defaults)."""
    user = g.get("user")
    g.lang = i18n.normalize(user.language if user else None)
    g.theme = user.theme if user and user.theme in i18n.THEMES else "auto"
