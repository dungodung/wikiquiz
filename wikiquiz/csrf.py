"""Minimal session-bound CSRF protection for forms and fetch() calls."""

import hmac
import secrets

from flask import abort, current_app, request, session

from .i18n import _

UNSAFE = ("POST", "PUT", "PATCH", "DELETE")


def get_token() -> str:
    tok = session.get("_csrf")
    if not tok:
        tok = session["_csrf"] = secrets.token_urlsafe(32)
    return tok


def init_app(app):
    @app.before_request
    def _check_csrf():
        if request.method not in UNSAFE or not current_app.config.get("CSRF_ENABLED", True):
            return
        sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token") or ""
        expected = session.get("_csrf", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, description=_("Invalid or missing CSRF token. Reload the page and try again."))

    app.jinja_env.globals["csrf_token"] = get_token
