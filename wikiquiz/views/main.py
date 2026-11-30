from flask import Blueprint, g, render_template

from ..extensions import db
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


@bp.route("/healthz")
def healthz():
    return {"ok": True}
