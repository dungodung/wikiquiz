from flask import abort, g

from ..codes import new_join_code
from ..extensions import db
from ..i18n import _
from ..models import Quiz


def get_quiz(quiz_id: int, *, owner: bool = False) -> Quiz:
    """Load a quiz the current user may edit (or must own); 404 otherwise."""
    quiz = db.session.get(Quiz, quiz_id)
    if quiz is None or not quiz.can_edit(g.get("user")):
        abort(404)
    if owner and not quiz.is_owner(g.user):
        abort(403, description=_("Only the quiz owner can do that."))
    return quiz


def unique_join_code() -> str:
    while True:
        code = new_join_code()
        if not db.session.execute(db.select(Quiz.id).filter_by(join_code=code)).first():
            return code


def editing_locked(quiz: Quiz) -> bool:
    """A quiz can't be edited while a game of it is past the lobby."""
    game = quiz.active_game()
    return game is not None and game.state != "lobby"
