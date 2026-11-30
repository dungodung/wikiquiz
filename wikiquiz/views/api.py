from flask import Blueprint, abort, g, jsonify, request

from .. import commons, quizdata
from ..auth import login_required
from ..extensions import db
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
        return jsonify(ok=False, error="This quiz is being played right now; it can't be edited until the game ends."), 409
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
    q = " ".join(request.args.get("q", "").replace("_", " ").split())
    if len(q) < 1:
        return jsonify(users=[])
    rows = (
        db.session.execute(
            db.select(User.username)
            .where(User.username.like(q.replace("\\", "").replace("%", "").replace("_", "") + "%"))
            .where(User.id != g.user.id)
            .order_by(User.username)
            .limit(10)
        )
        .scalars()
        .all()
    )
    return jsonify(users=rows)
