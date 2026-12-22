from flask import Blueprint, abort, flash, g, redirect, render_template, url_for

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
        return render_template("host_start.html", quiz=quiz, problems=problems, past=past)
    # The projector screen speaks the quiz's language.
    g.lang = quiz.ui_language
    return render_template(
        "host.html", quiz=quiz, game=game, join_url=url_for("play.join", code=quiz.join_code, _external=True)
    )


@bp.post("/quiz/<int:quiz_id>/host/new")
@login_required
def new_game(quiz_id):
    quiz = get_quiz(quiz_id)
    if quiz.active_game() is None:
        data = quizdata.to_dict(quiz)
        if quizdata.problems(data):
            flash(_("Fix the problems in the quiz before hosting it."), "error")
            return redirect(url_for("host.host", quiz_id=quiz.id))
        commons.warm_cache(quizdata.image_names(quizdata.clean(data)))
        db.session.add(Game(quiz=quiz, host=g.user))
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
                           questions=live.game_results(game))
