from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import commons, live, quizdata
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
    game = quiz.active_game()
    if game is None:
        problems = quizdata.problems(quizdata.to_dict(quiz))
        past = [gm for gm in reversed(quiz.games) if gm.state == "finished"]
        return render_template("host_start.html", quiz=quiz, problems=problems, past=past,
                               teams=_team_defaults(quiz, past))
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
