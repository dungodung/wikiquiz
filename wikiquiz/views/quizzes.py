from dataclasses import asdict

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from .. import commons, i18n, questiontypes, quizdata
from ..auth import login_required
from ..extensions import db
from ..i18n import _, _n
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
    kind = "poll" if request.form.get("kind") == "poll" else "quiz"
    title = " ".join(request.form.get("title", "").split())[: quizdata.MAX_TITLE] or (
        _("Untitled poll") if kind == "poll" else _("Untitled quiz"))
    quiz = create_quiz(g.user, quizdata.blank_quiz_data(title, language=g.lang, kind=kind))
    return redirect(url_for("quizzes.edit", quiz_id=quiz.id))


@bp.get("/<int:quiz_id>/edit")
@login_required
def edit(quiz_id):
    quiz = get_quiz(quiz_id)
    languages = [[code, name, code in i18n.LANGUAGES] for code, name in i18n.QUIZ_LANGUAGES.items()]
    types = {k: asdict(v) for k, v in questiontypes.TYPES.items()}
    return render_template("edit.html", quiz=quiz, data=quizdata.to_dict(quiz), quiz_languages=languages,
                           question_types=types)


@bp.post("/<int:quiz_id>/duplicate")
@login_required
def duplicate(quiz_id):
    quiz = get_quiz(quiz_id)
    data = quizdata.strip_ids(quizdata.to_dict(quiz))
    data["title"] = _("{title} (copy)", title=data["title"])[: quizdata.MAX_TITLE]
    copy = create_quiz(g.user, data)
    flash(_("Quiz duplicated."), "success")
    return redirect(url_for("quizzes.edit", quiz_id=copy.id))


@bp.post("/<int:quiz_id>/delete")
@login_required
def delete(quiz_id):
    quiz = get_quiz(quiz_id, owner=True)
    title = quiz.title
    db.session.delete(quiz)
    db.session.commit()
    flash(_("Deleted “{title}”.", title=title), "success")
    return redirect(url_for("main.index"))


@bp.route("/<int:quiz_id>/share", methods=["GET", "POST"])
@login_required
def share(quiz_id):
    quiz = get_quiz(quiz_id, owner=True)
    if request.method == "POST":
        username = " ".join(request.form.get("username", "").replace("_", " ").split())
        user = db.session.execute(db.select(User).filter_by(username=username)).scalar_one_or_none()
        if user is None:
            flash(_("No WikiQuiz user named “{username}”. They need to log in to WikiQuiz once first.", username=username), "error")
        elif user.id == quiz.owner_id:
            flash(_("You already own this quiz."), "error")
        elif any(s.user_id == user.id for s in quiz.shares):
            flash(_("Already shared with {user}.", user=user.username), "warning")
        else:
            quiz.shares.append(QuizShare(user=user))
            db.session.commit()
            flash(_("Shared with {user}. They can now edit and host this quiz.", user=user.username), "success")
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
    flash(_("Sharing removed."), "success")
    return redirect(url_for("quizzes.share", quiz_id=quiz.id))


@bp.route("/import", methods=["GET", "POST"])
@login_required
def import_gdoc():
    from ..gdoc_import import ImportFailed, fetch_doc_html, parse_gdoc_html

    url = request.form.get("url", "").strip() if request.method == "POST" else ""
    kind = "poll" if (request.values.get("kind") == "poll") else "quiz"
    page = dict(url=url, kind=kind, labels=questiontypes.LABELS)
    if request.method == "GET" or not url:
        return render_template("import.html", result=None, **page)
    try:
        html = fetch_doc_html(url, current_app.config["WIKIQUIZ_USER_AGENT"])
        result = parse_gdoc_html(html, kind)
    except ImportFailed as e:
        flash(str(e), "error")
        return render_template("import.html", result=None, **page)
    result.data["language"] = g.lang
    problems = quizdata.problems(result.data)
    if request.form.get("action") == "create":
        quiz = create_quiz(g.user, result.data)
        commons.warm_cache(quizdata.image_names(result.data))
        flash(_n("Imported “{title}” with {n} question.", "Imported “{title}” with {n} questions.", quiz.question_count, title=quiz.title), "success")
        return redirect(url_for("quizzes.edit", quiz_id=quiz.id))
    return render_template("import.html", result=result, problems=problems, **page)


@bp.get("/import/help")
def import_help():
    """How to write a Google Doc for the importer, with an example for every question type."""
    return render_template("help_import.html", labels=questiontypes.LABELS)
