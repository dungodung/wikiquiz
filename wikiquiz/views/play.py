import io
import secrets

import segno
from flask import Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, url_for

from .. import live
from ..codes import normalize_code
from ..extensions import db
from ..i18n import _
from ..models import Player, Quiz

bp = Blueprint("play", __name__)

MAX_NAME = 32


def _quiz_by_code(code: str) -> Quiz:
    quiz = db.session.execute(db.select(Quiz).filter_by(join_code=normalize_code(code))).scalar_one_or_none()
    if quiz is None:
        abort(404, description=_("There is no quiz with that code. Check the code and try again."))
    # Players see everything in the quiz's language.
    g.lang = quiz.ui_language
    return quiz


def _current_player(game):
    token = request.cookies.get(live.player_cookie_name(game.id))
    if not token:
        return None
    return db.session.execute(db.select(Player).filter_by(token=token, game_id=game.id)).scalar_one_or_none()


@bp.get("/j")
def join_by_code():
    code = normalize_code(request.args.get("code", ""))
    if not code:
        return redirect(url_for("main.index"))
    return redirect(url_for("play.join", code=code))


@bp.get("/j/<code>")
def join(code):
    quiz = _quiz_by_code(code)
    if code != quiz.join_code:
        return redirect(url_for("play.join", code=quiz.join_code))
    game = quiz.active_game()
    if game is None:
        return render_template("play_wait.html", quiz=quiz)
    player = _current_player(game)
    if player is None:
        return render_template("play_join.html", quiz=quiz, game=game, name="", team_id=None)
    if player.kicked:
        return render_template("play_kicked.html", quiz=quiz)
    return render_template("play.html", quiz=quiz, game=game, player=player)


@bp.post("/j/<code>")
def join_post(code):
    quiz = _quiz_by_code(code)
    game = quiz.active_game()
    if game is None:
        return redirect(url_for("play.join", code=quiz.join_code))
    if _current_player(game) is not None:
        return redirect(url_for("play.join", code=quiz.join_code))
    name = " ".join(request.form.get("name", "").split())[:MAX_NAME]
    error = None
    if quiz.is_poll:
        # Poll answers are anonymous: participants get a random internal name.
        name = "~" + secrets.token_hex(6)
    elif not name:
        error = _("Pick a name.")
    else:
        key = name.casefold()[:MAX_NAME]
        taken = db.session.execute(db.select(Player.id).filter_by(game_id=game.id, name_key=key)).first()
        if taken:
            error = _("Someone is already playing as “{name}”. Pick another name.", name=name)
    team_id = None
    if game.team_scoring and not quiz.is_poll and game.team_join == "choose":
        try:
            team_id = int(request.form.get("team", ""))
        except ValueError:
            team_id = None
        if not error and live.team_for(game, team_id) is None:
            error = _("Pick a team.")
    if error:
        flash(error, "error")
        return render_template("play_join.html", quiz=quiz, game=game, name=name, team_id=team_id), 400
    with live.registry.game_lock(game.id):
        if game.team_scoring and not quiz.is_poll and game.team_join == "auto":
            db.session.expire(game, ["players"])  # count everyone who joined meanwhile
            team_id = live.assign_team(game).id
        player = Player(game=game, name=name, name_key=name.casefold()[:MAX_NAME], team_id=team_id)
        db.session.add(player)
        db.session.commit()
        live.notify_host(game)
    resp = redirect(url_for("play.join", code=quiz.join_code))
    resp.set_cookie(
        live.player_cookie_name(game.id), player.token, max_age=60 * 60 * 24 * 2, httponly=True,
        samesite="Lax", secure=current_app.config.get("SESSION_COOKIE_SECURE", False),
    )
    return resp


@bp.get("/j/<code>/qr.svg")
def qr(code):
    quiz = _quiz_by_code(code)
    url = url_for("play.join", code=quiz.join_code, _external=True)
    buf = io.BytesIO()
    # save() (unlike svg_inline) emits a standalone SVG with xmlns, needed for <img src>.
    segno.make(url, error="m").save(buf, kind="svg", scale=10, border=2, dark="#000", light="#fff")
    return Response(buf.getvalue(), mimetype="image/svg+xml", headers={"Cache-Control": "public, max-age=3600"})
