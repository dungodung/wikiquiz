from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import i18n
from ..auth import login_required
from ..extensions import db
from ..i18n import _
from ..models import Quiz, QuizShare

bp = Blueprint("main", __name__)


@bp.route("/")
def index():
    quizzes = []
    if g.user:
        shared_ids = db.select(QuizShare.quiz_id).filter_by(user_id=g.user.id)
        quizzes = (
            db.session.execute(
                db.select(Quiz)
                .where((Quiz.owner_id == g.user.id) | Quiz.id.in_(shared_ids))
                .order_by(Quiz.updated_at.desc())
            )
            .scalars()
            .all()
        )
    return render_template("index.html", quizzes=quizzes)


@bp.route("/preferences", methods=["GET", "POST"])
@login_required
def preferences():
    if request.method == "POST":
        lang = request.form.get("language", "")
        theme = request.form.get("theme", "")
        if lang in i18n.LANGUAGES:
            g.user.language = g.lang = lang
        if theme in i18n.THEMES:
            g.user.theme = g.theme = theme
        db.session.commit()
        flash(_("Preferences saved."), "success")
        return redirect(url_for("main.preferences"))
    return render_template("preferences.html")


@bp.route("/healthz")
def healthz():
    return {"ok": True}
