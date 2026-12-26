"""Self-paced games: a link that players take at their own pace, with no quizmaster.

The game row stays in the "open" state until the quizmaster closes it or its
closing time passes. Each player has their own place in the quiz
(``Player.position``, an index into ``questions(game)``) and their own question
clock (``Player.question_started_ms``), both kept on the server, so reloading
the page neither restarts the timer nor skips a question.

For one question a player is either answering it ("question") or looking at
its answer ("reveal"), until they ask for the next one. After the last one
they are "finished"; once the game is closed everyone sees the final results.

Players talk to it over plain HTTP (views/play.py), not Socket.IO: a link that
stays open for days should not hold a server thread per open phone.
"""

from __future__ import annotations

from datetime import timedelta

from . import live
from . import questiontypes as qt
from .extensions import db
from .i18n import N_
from .models import Game, Player, Response, utcnow

# Choices offered for how long a link stays open, in days (0 = until closed by hand).
DURATIONS = (1, 3, 7, 14, 30, 0)
MULTI = ("words", "longtext")


def open_game(game: Game, days: int):
    game.mode = "self"
    game.state = "open"
    game.closes_at = utcnow() + timedelta(days=days) if days else None


def close_if_expired(game: Game | None) -> bool:
    """Close a game whose time is up (closing is lazy: it happens on the next visit)."""
    if game is not None and game.state != "finished" and game.is_over:
        close(game)
        return True
    return False


def close(game: Game):
    if game.state != "finished":
        game.state = "finished"
        game.ended_at = utcnow() if game.closes_at is None or utcnow() < game.closes_at else game.closes_at
        db.session.commit()


def questions(game: Game):
    """[(section number, section, number in section, question)] in playing order."""
    out = []
    for si, sec in enumerate(live.playable_sections(game.quiz)):
        for qi, q in enumerate(sec.questions):
            out.append((si + 1, sec, qi + 1, q))
    return out


def _deadline(question, started_ms: int | None) -> int | None:
    limit = question.effective_time_limit()
    return started_ms + limit * 1000 if started_ms is not None and limit else None


def _response(player: Player, question) -> Response | None:
    return db.session.execute(
        db.select(Response).filter_by(player_id=player.id, question_id=question.id)
    ).scalar_one_or_none()


def _phase(game: Game, player: Player, items) -> str:
    """'question', 'reveal' or 'finished' for this player (starts their clock on a new question)."""
    if player.finished_at is not None or player.position >= len(items):
        return "finished"
    q = items[player.position][3]
    if player.question_started_ms is None:
        player.question_started_ms = live.now_ms()
        db.session.commit()
    deadline = _deadline(q, player.question_started_ms)
    timed_out = deadline is not None and live.now_ms() > deadline + live.GRACE_MS
    response = _response(player, q)
    if qt.qtype(q.type).input in MULTI:
        full = response is not None and qt.entry_count(qt.response_value(response)) >= qt.entry_limit(q)
        return "reveal" if timed_out or full else "question"
    return "reveal" if timed_out or response is not None else "question"


def snapshot(game: Game, player: Player) -> dict:
    """What the player's phone shows, in the same shape as a live player snapshot."""
    items = questions(game)
    closed = game.state == "finished"
    phase = "finished" if closed else _phase(game, player, items)
    ranked = live.ranking(game)
    rank = next((r for r, pid, _n, _s in ranked if pid == player.id), None)
    d = {
        "state": phase,
        "mode": "self",
        "game_id": game.id,
        "code": game.quiz.join_code,
        "quiz": {"title": game.quiz.title, "description": game.quiz.description, "language": game.quiz.language},
        "server_now": live.now_ms(),
        "section_count": len({si for si, *_ in items}),
        "question_total": len(items),
        "self": {
            "closed": closed,
            "closes_at": game.closes_at.isoformat() + "Z" if game.closes_at else None,
            "done": player.finished_at is not None or player.position >= len(items),
        },
        "me": {"id": player.id, "name": player.name, "score": player.score, "players": len(ranked),
               "rank": rank if phase == "finished" else None},
    }
    if phase in ("question", "reveal"):
        si, sec, qi, q = items[player.position]
        d["section"] = {"number": si, "title": sec.title, "description": sec.description,
                        "image": live._image(sec.image), "question_count": len(sec.questions),
                        "is_last": si == d["section_count"]}
        d["question"] = live.question_payload(game, q, player.position + 1, qi, player.question_started_ms,
                                              _deadline(q, player.question_started_ms))
        response = _response(player, q)
        if response is not None:
            mine = {"option_id": response.option_id, "value": qt.response_value(response)}
            if phase == "reveal" and d["question"]["scored"]:
                mine.update(correct=response.correct, points=response.points)
            d["my_answer"] = mine
        if phase == "question" and response is not None and d["question"]["scored"]:
            d["me"]["score"] -= response.points  # not revealed yet
        if phase == "reveal":
            d["reveal"] = live.reveal_payload(game, q)
    if phase == "finished" and not game.quiz.is_poll:
        d["leaderboard"] = [{"rank": r, "name": name, "score": score}
                            for r, _pid, name, score in ranked[:live.LEADERBOARD_SIZE]]
    return d


def answer(game: Game, player: Player, question_id, value) -> dict:
    lang = game.quiz.ui_language
    if game.state == "finished" or player.kicked or player.game_id != game.id:
        return live._error(N_("This quiz is closed."), lang)
    items = questions(game)
    if _phase(game, player, items) != "question" or items[player.position][3].id != question_id:
        return live._error(N_("This question is closed."), lang)
    q = items[player.position][3]
    if not isinstance(value, dict):
        value = {}
    return live.record_answer(game, player, q, value, player.question_started_ms,
                              _deadline(q, player.question_started_ms))


def next_question(game: Game, player: Player, question_id) -> dict:
    """Move on (also skips a question that was not answered). Ignored if the screen was stale."""
    if game.state == "finished" or player.kicked:
        return live._error(N_("This quiz is closed."), game.quiz.ui_language)
    items = questions(game)
    if player.position < len(items) and items[player.position][3].id == question_id:
        player.position += 1
        player.question_started_ms = None
        if player.position >= len(items):
            player.finished_at = utcnow()
        db.session.commit()
    return {"ok": True}


def progress(game: Game) -> dict:
    """For the quizmaster's page: everyone's progress and the standings so far."""
    total = len(questions(game))
    ranked = live.ranking(game)
    rank = {pid: r for r, pid, _n, _s in ranked}
    players = [p for p in game.players if not p.kicked]
    rows = [{
        "id": p.id, "name": p.name, "score": p.score, "rank": rank.get(p.id),
        "done": p.finished_at is not None or p.position >= total,
        "position": min(p.position, total),
    } for p in players]
    rows.sort(key=lambda r: (r["rank"] or 0, r["name"].casefold()))
    return {
        "state": game.state,
        "question_total": total,
        "closes_at": game.closes_at.isoformat() + "Z" if game.closes_at else None,
        "players": rows,
        "finished": sum(1 for r in rows if r["done"]),
    }
