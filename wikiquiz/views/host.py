from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from .. import commons, live, quizdata, selfpaced
from ..auth import login_required
from ..extensions import db
from ..i18n import _
from ..models import Game
from .helpers import get_quiz

bp = Blueprint("host", __name__)


@bp.get("/quiz/<int:quiz_id>/host")
@login_required
def host(quiz_id):
    quiz = get_quiz(quiz_id)
    for gm in quiz.games:
        selfpaced.close_if_expired(gm)
    game = quiz.active_game()
    if game is None:
        problems = quizdata.problems(quizdata.to_dict(quiz))
        past = [gm for gm in reversed(quiz.games) if gm.state == "finished"]
        return render_template("host_start.html", quiz=quiz, problems=problems, past=past,
                               teams=_team_defaults(quiz, past), durations=selfpaced.DURATIONS)
    if game.is_self_paced:
        return render_template("host_self.html", quiz=quiz, game=game,
                               join_url=url_for("play.join", code=quiz.join_code, _external=True))
    # The projector screen speaks the quiz's language.
    g.lang = quiz.ui_language
    return render_template(
        "host.html", quiz=quiz, game=game, join_url=url_for("play.join", code=quiz.join_code, _external=True)
    )


def _team_defaults(quiz, past):
    """The team form starts from the last game played in teams, else four colour names."""
    last = next((gm for gm in past if gm.team_scoring), None)
    if last is not None:
        return {"on": False, "names": "\n".join(t.name for t in last.teams),
                "scoring": last.team_scoring, "join": last.team_join}
    return {"on": False, "names": "\n".join(_(n) for n in live.TEAM_COLOR_NAMES[:4]),
            "scoring": "average", "join": "choose"}


@bp.post("/quiz/<int:quiz_id>/host/new")
@login_required
def new_game(quiz_id):
    quiz = get_quiz(quiz_id)
    if quiz.active_game() is None:
        data = quizdata.to_dict(quiz)
        if quizdata.problems(data):
            flash(_("Fix the problems in the quiz before hosting it."), "error")
            return redirect(url_for("host.host", quiz_id=quiz.id))
        # Not linked to the quiz until the team settings are valid (linking adds it to the session).
        game = Game(host=g.user)
        if not quiz.is_poll and request.form.get("teams"):
            try:
                live.setup_teams(game, live.clean_team_names(request.form.get("team_names", "")),
                                 request.form.get("team_scoring", "average"), request.form.get("team_join", "choose"))
            except live.TeamError as e:
                flash(_(str(e)), "error")
                return redirect(url_for("host.host", quiz_id=quiz.id))
        commons.warm_cache(quizdata.image_names(quizdata.clean(data)))
        game.quiz = quiz
        db.session.add(game)
        db.session.commit()
    return redirect(url_for("host.host", quiz_id=quiz.id))


@bp.post("/quiz/<int:quiz_id>/host/self")
@login_required
def new_self_paced(quiz_id):
    """Share a link that players take at their own pace, with no one hosting."""
    quiz = get_quiz(quiz_id)
    if quiz.active_game() is None:
        data = quizdata.to_dict(quiz)
        if quizdata.problems(data):
            flash(_("Fix the problems in the quiz before hosting it."), "error")
            return redirect(url_for("host.host", quiz_id=quiz.id))
        try:
            days = int(request.form.get("days", "7"))
        except ValueError:
            days = 7
        if days not in selfpaced.DURATIONS:
            days = 7
        commons.warm_cache(quizdata.image_names(quizdata.clean(data)))
        game = Game(host=g.user)
        selfpaced.open_game(game, days)
        game.quiz = quiz
        db.session.add(game)
        db.session.commit()
    return redirect(url_for("host.host", quiz_id=quiz.id))


def _self_game(game_id) -> Game:
    game = db.session.get(Game, game_id)
    if game is None or not game.is_self_paced:
        abort(404)
    get_quiz(game.quiz_id)  # permission check
    selfpaced.close_if_expired(game)
    return game


@bp.get("/game/<int:game_id>/progress")
@login_required
def self_progress(game_id):
    return jsonify(selfpaced.progress(_self_game(game_id)))


@bp.post("/game/<int:game_id>/close")
@login_required
def close_self_paced(game_id):
    game = _self_game(game_id)
    with live.registry.game_lock(game.id):
        selfpaced.close(game)
    return redirect(url_for("host.results", game_id=game.id))


@bp.post("/game/<int:game_id>/remove/<int:player_id>")
@login_required
def remove_player(game_id, player_id):
    game = _self_game(game_id)
    with live.registry.game_lock(game.id):
        live.kick(game, player_id)
    return jsonify(ok=True)


@bp.get("/game/<int:game_id>/results")
@login_required
def results(game_id):
    game = db.session.get(Game, game_id)
    if game is None:
        abort(404)
    get_quiz(game.quiz_id)  # permission check
    return render_template("results.html", game=game, quiz=game.quiz, ranked=live.ranking(game),
                           teams=live.team_board(game) if game.team_scoring else [],
                           questions=live.game_results(game))
