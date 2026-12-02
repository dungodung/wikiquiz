from flask import Blueprint, abort, g, jsonify, request

from .. import commons, quizdata
from ..auth import login_required
from ..extensions import db
from ..i18n import _
from ..models import User
from .helpers import editing_locked, get_quiz

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.get("/quiz/<int:quiz_id>")
@login_required
def get_quiz_data(quiz_id):
    quiz = get_quiz(quiz_id)
    data = quizdata.to_dict(quiz)
    return jsonify(quiz=data, problems=quizdata.problems(data))


@bp.put("/quiz/<int:quiz_id>")
@login_required
def save_quiz(quiz_id):
    quiz = get_quiz(quiz_id)
    if editing_locked(quiz):
        return jsonify(ok=False, error=_("This quiz is being played right now; it can't be edited until the game ends.")), 409
    try:
        data = quizdata.clean(request.get_json(silent=True))
    except quizdata.QuizDataError as e:
        return jsonify(ok=False, error=str(e)), 400
    id_map = quizdata.apply(quiz, data)
    db.session.commit()
    return jsonify(ok=True, id_map=id_map, problems=quizdata.problems(data))


@bp.get("/commons")
@login_required
def commons_lookup():
    name = commons.normalize_filename(request.args.get("file", ""))
    if not name:
        abort(400)
    return jsonify(file=name, image=commons.get_image(name))


@bp.get("/users")
@login_required
def users():
    """Registered users whose name contains q (case-insensitive); prefix matches first."""
    q = " ".join(request.args.get("q", "").replace("_", " ").split())[:255]
    if not q:
        return jsonify(users=[])
    starts = db.case((User.username.istartswith(q, autoescape=True), 0), else_=1)
    rows = (
        db.session.execute(
            db.select(User.username)
            .where(User.username.icontains(q, autoescape=True))
            .where(User.id != g.user.id)
            .order_by(starts, User.username)
            .limit(20)
        )
        .scalars()
        .all()
    )
    return jsonify(users=rows)
