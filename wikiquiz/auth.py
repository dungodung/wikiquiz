from functools import wraps
from urllib.parse import urlparse

import requests
from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from . import oauth_client
from .extensions import db
from .i18n import _
from .models import User, utcnow

bp = Blueprint("auth", __name__)


def load_current_user():
    uid = session.get("user_id")
    g.user = db.session.get(User, uid) if uid else None


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            return redirect(url_for("auth.login", next=request.full_path))
        return view(*args, **kwargs)

    return wrapped


def _safe_next(target: str | None) -> str:
    if not target:
        return url_for("main.index")
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc or not target.startswith("/") or target.startswith("//"):
        return url_for("main.index")
    return target.rstrip("?") or url_for("main.index")


def _redirect_uri() -> str:
    return current_app.config["WIKIQUIZ_OAUTH_REDIRECT_URI"] or url_for("auth.callback", _external=True)


def upsert_user(wiki_id: str, username: str) -> User:
    user = db.session.execute(db.select(User).filter_by(wiki_id=wiki_id)).scalar_one_or_none()
    if user is None:
        user = User(wiki_id=wiki_id, username=username)
        db.session.add(user)
    user.username = username  # follow renames
    user.last_login_at = utcnow()
    db.session.commit()
    return user


def _log_in(user: User):
    csrf = session.get("_csrf")
    session.clear()
    if csrf:
        session["_csrf"] = csrf
    session["user_id"] = user.id
    session.permanent = True


@bp.route("/login")
def login():
    nxt = _safe_next(request.args.get("next"))
    if current_app.config["DEV_LOGIN"]:
        return render_template("dev_login.html", next=nxt)
    client_id = current_app.config["WIKIQUIZ_OAUTH_CLIENT_ID"]
    if not client_id:
        abort(503, description=_("OAuth is not configured on this server."))
    state = oauth_client.new_state()
    session["oauth_state"] = state
    session["login_next"] = nxt
    return redirect(oauth_client.build_authorize_url(client_id, _redirect_uri(), state))


@bp.post("/login/dev")
def dev_login():
    if not current_app.config["DEV_LOGIN"]:
        abort(404)
    username = " ".join(request.form.get("username", "").split())[:255]
    if not username:
        flash(_("Enter a username."), "error")
        return redirect(url_for("auth.login"))
    user = upsert_user(f"dev-{username.lower()}", username)
    _log_in(user)
    return redirect(_safe_next(request.form.get("next")))


@bp.route("/oauth/callback")
def callback():
    if request.args.get("error"):
        flash(_("Login was cancelled or refused."), "error")
        return redirect(url_for("main.index"))
    state = session.pop("oauth_state", None)
    nxt = session.pop("login_next", None)
    if not state or state != request.args.get("state"):
        abort(400, description=_("Login state mismatch. Please try logging in again."))
    code = request.args.get("code")
    if not code:
        abort(400, description=_("Missing authorization code."))
    cfg = current_app.config
    ua = cfg["WIKIQUIZ_USER_AGENT"]
    try:
        token = oauth_client.exchange_code_for_token(
            cfg["WIKIQUIZ_OAUTH_CLIENT_ID"], cfg["WIKIQUIZ_OAUTH_CLIENT_SECRET"], _redirect_uri(), code, ua
        )
        profile = oauth_client.fetch_profile(token["access_token"], ua)
    except (requests.RequestException, KeyError, ValueError):
        current_app.logger.exception("OAuth login failed")
        flash(_("Could not complete login with Wikimedia. Please try again."), "error")
        return redirect(url_for("main.index"))
    user = upsert_user(str(profile["sub"]), profile["username"])
    _log_in(user)
    return redirect(_safe_next(nxt))


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("main.index"))
