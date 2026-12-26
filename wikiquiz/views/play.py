import io
import secrets

import segno
from flask import (Blueprint, Response, abort, current_app, flash, g, jsonify, redirect, render_template, request,
                   url_for)

from .. import live, selfpaced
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


def _game_for(quiz):
    """The quiz's running game; after a self-paced link closes, its players still see their results."""
    for gm in quiz.games:
        selfpaced.close_if_expired(gm)
    game = quiz.active_game()
    if game is None and quiz.games:
        last = quiz.games[-1]
        if last.is_self_paced and _current_player(last) is not None:
            return last
    return game


@bp.get("/j/<code>")
def join(code):
    quiz = _quiz_by_code(code)
    if code != quiz.join_code:
        return redirect(url_for("play.join", code=quiz.join_code))
    game = _game_for(quiz)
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
    game = _game_for(quiz)
    if game is None or game.state == "finished":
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
    # A self-paced link can stay open for weeks; players come back to see the final results.
    days = 45 if game.is_self_paced else 2
    resp.set_cookie(
        live.player_cookie_name(game.id), player.token, max_age=60 * 60 * 24 * days, httponly=True,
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


# --- self-paced games (plain HTTP; see selfpaced.py) ---------------------------------------

def _self_player(code):
    quiz = _quiz_by_code(code)
    game = _game_for(quiz)
    if game is None or not game.is_self_paced:
        abort(404)
    player = _current_player(game)
    if player is None:
        abort(403)
    return game, player


def _json_body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@bp.get("/j/<code>/s/state")
def self_state(code):
    game, player = _self_player(code)
    if player.kicked:
        return jsonify(state="kicked", game_id=game.id)
    with live.registry.game_lock(game.id):
        return jsonify(selfpaced.snapshot(game, player))


@bp.post("/j/<code>/s/answer")
def self_answer(code):
    game, player = _self_player(code)
    data = _json_body()
    with live.registry.game_lock(game.id):
        return jsonify(selfpaced.answer(game, player, _int(data.get("question_id")), data.get("answer")))


@bp.post("/j/<code>/s/next")
def self_next(code):
    game, player = _self_player(code)
    with live.registry.game_lock(game.id):
        return jsonify(selfpaced.next_question(game, player, _int(_json_body().get("question_id"))))
