from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from .. import commons, quizdata
from ..auth import login_required
from ..extensions import db
from ..models import Quiz, QuizShare, User
from .helpers import get_quiz, unique_join_code

bp = Blueprint("quizzes", __name__, url_prefix="/quiz")


def create_quiz(owner: User, data: dict) -> Quiz:
    quiz = Quiz(owner=owner, join_code=unique_join_code())
    db.session.add(quiz)
    quizdata.apply(quiz, data)
    db.session.commit()
    return quiz


@bp.post("/new")
@login_required
def new():
    title = " ".join(request.form.get("title", "").split())[: quizdata.MAX_TITLE] or "Untitled quiz"
    quiz = create_quiz(g.user, quizdata.blank_quiz_data(title))
    return redirect(url_for("quizzes.edit", quiz_id=quiz.id))


@bp.get("/<int:quiz_id>/edit")
@login_required
def edit(quiz_id):
    quiz = get_quiz(quiz_id)
    return render_template("edit.html", quiz=quiz, data=quizdata.to_dict(quiz))


@bp.post("/<int:quiz_id>/duplicate")
@login_required
def duplicate(quiz_id):
    quiz = get_quiz(quiz_id)
    data = quizdata.strip_ids(quizdata.to_dict(quiz))
    data["title"] = f"{data['title']} (copy)"[: quizdata.MAX_TITLE]
    copy = create_quiz(g.user, data)
    flash("Quiz duplicated.", "success")
    return redirect(url_for("quizzes.edit", quiz_id=copy.id))


@bp.post("/<int:quiz_id>/delete")
@login_required
def delete(quiz_id):
    quiz = get_quiz(quiz_id, owner=True)
    title = quiz.title
    db.session.delete(quiz)
    db.session.commit()
    flash(f"Deleted “{title}”.", "success")
    return redirect(url_for("main.index"))


@bp.route("/<int:quiz_id>/share", methods=["GET", "POST"])
@login_required
def share(quiz_id):
    quiz = get_quiz(quiz_id, owner=True)
    if request.method == "POST":
        username = " ".join(request.form.get("username", "").replace("_", " ").split())
        user = db.session.execute(db.select(User).filter_by(username=username)).scalar_one_or_none()
        if user is None:
            flash(f"No WikiQuiz user named “{username}”. They need to log in to WikiQuiz once first.", "error")
        elif user.id == quiz.owner_id:
            flash("You already own this quiz.", "error")
        elif any(s.user_id == user.id for s in quiz.shares):
            flash(f"Already shared with {user.username}.", "warning")
        else:
            quiz.shares.append(QuizShare(user=user))
            db.session.commit()
            flash(f"Shared with {user.username}. They can now edit and host this quiz.", "success")
        return redirect(url_for("quizzes.share", quiz_id=quiz.id))
    return render_template("share.html", quiz=quiz)


@bp.post("/<int:quiz_id>/share/<int:user_id>/remove")
@login_required
def unshare(quiz_id, user_id):
    quiz = get_quiz(quiz_id, owner=True)
    for s in list(quiz.shares):
        if s.user_id == user_id:
            quiz.shares.remove(s)
    db.session.commit()
    flash("Sharing removed.", "success")
    return redirect(url_for("quizzes.share", quiz_id=quiz.id))


@bp.route("/import", methods=["GET", "POST"])
@login_required
def import_gdoc():
    from ..gdoc_import import ImportFailed, fetch_doc_html, parse_gdoc_html

    url = request.form.get("url", "").strip() if request.method == "POST" else ""
    if request.method == "GET" or not url:
        return render_template("import.html", url=url, result=None)
    try:
        html = fetch_doc_html(url, current_app.config["WIKIQUIZ_USER_AGENT"])
        result = parse_gdoc_html(html)
    except ImportFailed as e:
        flash(str(e), "error")
        return render_template("import.html", url=url, result=None)
    problems = quizdata.problems(result.data)
    if request.form.get("action") == "create":
        quiz = create_quiz(g.user, result.data)
        commons.warm_cache(quizdata.image_names(result.data))
        flash(f"Imported “{quiz.title}” with {quiz.question_count} questions.", "success")
        return redirect(url_for("quizzes.edit", quiz_id=quiz.id))
    return render_template("import.html", url=url, result=result, problems=problems)
