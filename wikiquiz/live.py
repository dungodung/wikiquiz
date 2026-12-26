"""Live game engine and Socket.IO handlers.

The server is authoritative: all state lives in the ``games`` row (plus
players/responses), every transition goes through this module, and after each
change a full, role-specific snapshot is pushed to the host and to every
connected player. Clients only render snapshots, so reconnecting is trivial.

Rooms: ``g<id>-host`` (quizmaster screens) and ``p<player id>`` (one per player).
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict

from flask import current_app, request, session
from flask_socketio import join_room
from sqlalchemy import func

from . import commons
from . import questiontypes as qt
from .extensions import db, socketio
from .i18n import N_, _
from .models import TEAM_JOIN, TEAM_SCORING, Game, Player, Question, Quiz, Response, Team, User, utcnow
from .scoring import points_for, rank_players, rank_teams

GRACE_MS = 500
LEADERBOARD_SIZE = 10
PLAYER_COOKIE = "wq_p{}"


def now_ms() -> int:
    return int(time.time() * 1000)


def player_cookie_name(game_id: int) -> str:
    return PLAYER_COOKIE.format(game_id)


def room_host(game_id: int) -> str:
    return f"g{game_id}-host"


def room_player(player_id: int) -> str:
    return f"p{player_id}"


# --- in-process connection registry (single gunicorn worker) -------------------------

class _Registry:
    def __init__(self):
        self.lock = threading.Lock()
        self.game_locks: dict[int, threading.RLock] = {}
        self.sids: dict[str, tuple[int, str, int | None]] = {}
        self.online: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))
        self.timers: set[tuple[int, int]] = set()

    def game_lock(self, game_id: int) -> threading.RLock:
        with self.lock:
            return self.game_locks.setdefault(game_id, threading.RLock())

    def add(self, sid: str, game_id: int, role: str, player_id: int | None = None):
        with self.lock:
            self.sids[sid] = (game_id, role, player_id)
            if player_id is not None:
                self.online[game_id][player_id] += 1

    def remove(self, sid: str):
        with self.lock:
            entry = self.sids.pop(sid, None)
            if entry and entry[2] is not None:
                counts = self.online[entry[0]]
                counts[entry[2]] -= 1
                if counts[entry[2]] <= 0:
                    del counts[entry[2]]
            return entry

    def get(self, sid: str):
        with self.lock:
            return self.sids.get(sid)

    def online_players(self, game_id: int) -> set[int]:
        with self.lock:
            return set(self.online.get(game_id, {}))

    def claim_timer(self, key: tuple[int, int]) -> bool:
        with self.lock:
            if key in self.timers:
                return False
            self.timers.add(key)
            return True

    def release_timer(self, key: tuple[int, int]):
        with self.lock:
            self.timers.discard(key)


registry = _Registry()


# --- quiz position helpers ---------------------------------------------------------

def playable_sections(quiz: Quiz):
    return [s for s in quiz.sections if s.questions]


def _position(game: Game):
    secs = playable_sections(game.quiz)
    sec = secs[game.section_idx] if 0 <= game.section_idx < len(secs) else None
    q = sec.questions[game.question_idx] if sec and 0 <= game.question_idx < len(sec.questions) else None
    return secs, sec, q


def load_game(game_id: int) -> Game | None:
    return db.session.get(Game, game_id, populate_existing=True)


def _player_ids(game: Game) -> list[int]:
    return [p.id for p in game.players]


# --- transitions (caller holds the game lock) -------------------------------------------

def _enter_section(game: Game, sidx: int):
    game.state = "section_intro"
    game.section_idx = sidx
    game.question_idx = -1
    game.current_question_id = None
    game.question_started_ms = game.question_deadline_ms = None


def _start_question(game: Game, sidx: int, qidx: int):
    secs = playable_sections(game.quiz)
    q = secs[sidx].questions[qidx]
    start = now_ms()
    game.state = "question"
    game.section_idx, game.question_idx = sidx, qidx
    game.current_question_id = q.id
    game.question_started_ms = start
    limit = q.effective_time_limit()
    game.question_deadline_ms = start + limit * 1000 if limit else None


def _finish(game: Game):
    game.state = "finished"
    game.ended_at = utcnow()


def _advance_poll(game: Game, secs, sec):
    """Polls have no section intros and no leaderboards: question, results, next question."""
    st = game.state
    if st == "lobby":
        if secs:
            _start_question(game, 0, 0)
        else:
            _finish(game)
    elif st == "question":
        game.state = "reveal"
    elif st == "reveal":
        if sec and game.question_idx + 1 < len(sec.questions):
            _start_question(game, game.section_idx, game.question_idx + 1)
        elif game.section_idx + 1 < len(secs):
            _start_question(game, game.section_idx + 1, 0)
        else:
            _finish(game)
    else:
        _finish(game)


def advance(game: Game):
    """The quizmaster's "next" button."""
    secs, sec, _q = _position(game)
    st = game.state
    if game.quiz.is_poll:
        _advance_poll(game, secs, sec)
    elif st == "lobby":
        if secs:
            _enter_section(game, 0)
        else:
            _finish(game)
    elif st == "section_intro":
        if sec:
            _start_question(game, game.section_idx, 0)
        else:
            _finish(game)
    elif st == "question":
        game.state = "reveal"
    elif st == "reveal":
        if sec and game.question_idx + 1 < len(sec.questions):
            _start_question(game, game.section_idx, game.question_idx + 1)
        else:
            game.state = "leaderboard"
    elif st == "leaderboard":
        if game.section_idx + 1 < len(secs):
            _enter_section(game, game.section_idx + 1)
        else:
            _finish(game)
    db.session.commit()


def close_question(game: Game) -> bool:
    if game.state != "question":
        return False
    game.state = "reveal"
    db.session.commit()
    return True


def end_game(game: Game):
    if game.state != "finished":
        _finish(game)
        db.session.commit()


def kick(game: Game, player_id: int) -> Player | None:
    player = db.session.get(Player, player_id)
    if player is None or player.game_id != game.id:
        return None
    player.kicked = True
    db.session.commit()
    return player


def _error(msg: str, lang: str, code: str | None = None) -> dict:
    out = {"ok": False, "error": _(msg, lang)}
    if code:
        out["code"] = code
    return out


def submit_answer(game: Game, player: Player, question_id, answer: dict) -> dict:
    """answer: the player's answer as sent by the browser (see questiontypes.parse_answer)."""
    lang = game.quiz.ui_language
    if player.kicked or player.game_id != game.id:
        return _error(N_("You are not in this game."), lang)
    if game.state != "question" or game.current_question_id != question_id:
        return _error(N_("This question is closed."), lang)
    question = db.session.get(Question, question_id)
    return record_answer(game, player, question, answer, game.question_started_ms, game.question_deadline_ms)


def record_answer(game: Game, player: Player, question: Question, answer: dict,
                  started_ms: int, deadline: int | None) -> dict:
    """Check, grade and store an answer to a question that is open for this player."""
    lang = game.quiz.ui_language
    t = now_ms()
    if deadline is not None and t > deadline + GRACE_MS:
        return _error(N_("Time's up!"), lang)
    question_id = question.id
    try:
        value = qt.parse_answer(question, answer)
    except qt.AnswerError as e:
        return _error(str(e), lang)
    previous = db.session.execute(
        db.select(Response).filter_by(player_id=player.id, question_id=question_id)
    ).scalar_one_or_none()
    if qt.qtype(question.type).input in ("words", "longtext"):
        # Several answers per person: each one sent is added to the person's response.
        try:
            value = qt.add_entries(question, previous and qt.response_value(previous), value, t)
        except qt.AnswerError as e:
            return _error(str(e), lang)
        if previous is not None:
            previous.value = value
            db.session.commit()
            return {"ok": True, "value": value}
    elif previous is not None:
        return _error(N_("You already answered."), lang, "already_answered")
    limit = deadline - started_ms if deadline is not None else 0
    elapsed = max(0, t - started_ms)
    if limit:
        elapsed = min(elapsed, limit)
    fraction = None if game.quiz.is_poll else qt.grade(question, value)
    correct = fraction is not None and fraction >= 1
    pts = round(points_for(True, elapsed, limit, question.points) * fraction) if fraction else 0
    options = value.get("options") or []
    db.session.add(Response(player_id=player.id, question_id=question_id,
                            option_id=options[0] if len(options) == 1 else None, value=value,
                            elapsed_ms=elapsed, correct=correct, points=pts))
    player.score += pts
    db.session.commit()
    if qt.qtype(question.type).input in ("words", "longtext"):
        return {"ok": True, "value": value}
    return {"ok": True}


def hide_answer(game: Game, question_id, key) -> bool:
    """The quizmaster removes a word or text from the screen (e.g. something rude)."""
    if game.current_question_id is None or question_id != game.current_question_id:
        return False
    if not isinstance(key, str) or not key[:2] in ("w:", "r:") or len(key) > 200:
        return False
    if key.startswith("w:"):
        key = qt.hidden_key_word(key[2:])
    hidden = dict(game.hidden or {})
    keys = list(hidden.get(str(question_id), []))
    if key not in keys:
        keys.append(key)
    hidden[str(question_id)] = keys
    game.hidden = hidden
    db.session.commit()
    return True


def all_answered(game: Game) -> bool:
    if game.quiz.is_poll:
        # Polls stay open for latecomers until the quizmaster closes them.
        return False
    online = registry.online_players(game.id)
    active = {p.id for p in game.players if not p.kicked and p.id in online}
    if not active or game.current_question_id is None:
        return False
    question = db.session.get(Question, game.current_question_id)
    if qt.qtype(question.type).input in ("words", "longtext") and qt.entry_limit(question) > 1:
        return False  # people may still be sending more answers
    answered = set(db.session.execute(
        db.select(Response.player_id).where(
            Response.question_id == game.current_question_id, Response.player_id.in_(_player_ids(game)))
    ).scalars())
    return active <= answered


# --- teams -----------------------------------------------------------------------

MIN_TEAMS, MAX_TEAMS = 2, 8
TEAM_NAME_MAX = 32
# Default team names; their position is the team's colour (app.css .team-c0 … .team-c7).
TEAM_COLOR_NAMES = (N_("Red"), N_("Blue"), N_("Green"), N_("Yellow"),
                    N_("Purple"), N_("Orange"), N_("Teal"), N_("Pink"))


class TeamError(ValueError):
    pass


def clean_team_names(text: str) -> list[str]:
    """One name per line; blank lines and repeats are dropped."""
    names, seen = [], set()
    for line in (text or "").splitlines():
        name = " ".join(line.split())[:TEAM_NAME_MAX]
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            names.append(name)
    if len(names) < MIN_TEAMS:
        raise TeamError(N_("Teams need at least two names."))
    if len(names) > MAX_TEAMS:
        raise TeamError(N_("At most eight teams."))
    return names


def setup_teams(game: Game, names: list[str], scoring: str, join: str):
    if scoring not in TEAM_SCORING or join not in TEAM_JOIN:
        raise TeamError(N_("Unknown team setting."))
    game.team_scoring = scoring
    game.team_join = join
    game.teams = [Team(position=i, name=n, color=i % len(TEAM_COLOR_NAMES)) for i, n in enumerate(names)]


def assign_team(game: Game) -> Team | None:
    """The team with the fewest players (the first one on a tie). Caller holds the game lock."""
    if not game.team_scoring or not game.teams:
        return None
    sizes = {t.id: 0 for t in game.teams}
    for p in game.players:
        if not p.kicked and p.team_id in sizes:
            sizes[p.team_id] += 1
    return min(game.teams, key=lambda t: (sizes[t.id], t.position))


def team_for(game: Game, team_id) -> Team | None:
    return next((t for t in game.teams if t.id == team_id), None) if game.team_scoring else None


def change_team(game: Game, player: Player, team_id) -> bool:
    """Players may switch teams in the lobby, when they chose their team themselves."""
    team = team_for(game, team_id)
    if team is None or game.team_join != "choose" or game.state != "lobby" or player.kicked:
        return False
    player.team_id = team.id
    db.session.commit()
    return True


def team_ranking(game: Game):
    if not game.team_scoring:
        return []
    scores: dict[int, list[int]] = defaultdict(list)
    for p in game.players:
        if not p.kicked and p.team_id is not None:
            scores[p.team_id].append(p.score)
    rows = [(t.id, t.name, t.position, scores.get(t.id, [])) for t in game.teams]
    return rank_teams(rows, game.team_scoring)


def team_board(game: Game) -> list[dict]:
    colors = {t.id: t.color for t in game.teams}
    return [{"rank": r, "id": tid, "name": name, "score": score, "members": n, "color": colors[tid]}
            for r, tid, name, score, n in team_ranking(game)]


# --- timers ----------------------------------------------------------------------

def ensure_timer(game: Game):
    """Make sure the running question will be closed at its deadline (also after a restart)."""
    if game.state != "question" or game.question_deadline_ms is None or \
            not current_app.config.get("WIKIQUIZ_TIMERS", True):
        return
    key = (game.id, game.current_question_id)
    if not registry.claim_timer(key):
        return
    app = current_app._get_current_object()
    socketio.start_background_task(_timer, app, game.id, game.current_question_id, game.question_deadline_ms)


def _timer(app, game_id: int, question_id: int, deadline_ms: int):
    try:
        delay = (deadline_ms + GRACE_MS - now_ms()) / 1000
        if delay > 0:
            socketio.sleep(delay)
        with app.app_context():
            expire_question(game_id, question_id)
    finally:
        registry.release_timer((game_id, question_id))


def expire_question(game_id: int, question_id: int):
    with registry.game_lock(game_id):
        game = load_game(game_id)
        if game and game.state == "question" and game.current_question_id == question_id:
            close_question(game)
            broadcast(game)


# --- snapshots ---------------------------------------------------------------------

def _image(name: str):
    # Cache only: images are warmed when the game is created; never block the live path on HTTP.
    return commons.get_image(name, refresh=False) if name else None


def ranking(game: Game):
    players = [p for p in game.players if not p.kicked]
    ids = [p.id for p in players]
    times = {}
    if ids:
        times = dict(db.session.execute(
            db.select(Response.player_id, func.sum(Response.elapsed_ms))
            .where(Response.correct.is_(True), Response.player_id.in_(ids))
            .group_by(Response.player_id)
        ).all())
    return rank_players((p.id, p.name, p.score, int(times.get(p.id) or 0)) for p in players)


def base_snapshot(game: Game, ranked) -> dict:
    secs, sec, q = _position(game)
    d = {
        "state": game.state,
        "game_id": game.id,
        "code": game.quiz.join_code,
        "quiz": {"title": game.quiz.title, "description": game.quiz.description, "language": game.quiz.language},
        "server_now": now_ms(),
        "section_count": len(secs),
        "question_total": sum(len(s.questions) for s in secs),
    }
    if game.team_scoring:
        d["teams"] = [{"id": t.id, "name": t.name, "color": t.color} for t in game.teams]
        d["team_scoring"] = game.team_scoring
        d["team_join"] = game.team_join
    if sec and game.state in ("section_intro", "question", "reveal", "leaderboard"):
        d["section"] = {
            "number": game.section_idx + 1,
            "title": sec.title,
            "description": sec.description,
            "image": _image(sec.image),
            "question_count": len(sec.questions),
            "is_last": game.section_idx + 1 >= len(secs),
        }
    if q and game.state in ("question", "reveal"):
        d["question"] = question_payload(
            game, q, sum(len(s.questions) for s in secs[: game.section_idx]) + game.question_idx + 1,
            game.question_idx + 1, game.question_started_ms, game.question_deadline_ms)
        if game.state == "reveal":
            d["reveal"] = reveal_payload(game, q)
    if game.state in ("leaderboard", "finished") and not game.quiz.is_poll:
        d["leaderboard"] = [
            {"rank": r, "name": name, "score": score} for r, _pid, name, score in ranked[:LEADERBOARD_SIZE]
        ]
        if game.team_scoring:
            d["team_board"] = team_board(game)
    return d


def question_payload(game: Game, q: Question, number: int, number_in_section: int,
                     started_ms: int | None, deadline_ms: int | None) -> dict:
    spec = qt.qtype(q.type)
    scored = spec.scored and not game.quiz.is_poll
    return {
        "id": q.id,
        "number": number,
        "number_in_section": number_in_section,
        "type": q.type,
        "input": spec.input,
        "multiple": spec.multiple or bool((q.settings or {}).get("multiple")),
        "scored": scored,
        "settings": qt.public_settings(q.type, q.settings),
        "text": q.text,
        "image": _image(q.image),
        "points": q.points if scored else 0,
        # "Type the answer" options are the accepted answers: never sent before the reveal.
        "options": [] if spec.input == "text" else
        [{"id": o.id, "text": o.text} for o in qt.display_options(q, f"{game.id}-{q.id}")],
        "started_ms": started_ms,
        "deadline_ms": deadline_ms,
    }


def reveal_payload(game: Game, q: Question) -> dict:
    scored = qt.qtype(q.type).scored and not game.quiz.is_poll
    results = question_results(game, q)
    key = qt.answer_key(q) if scored else {}
    right = key.get("options") or []
    return {
        "correct_option_id": right[0] if len(right) == 1 else None,
        "correct_option_ids": right,
        "counts": results.get("counts", {}),
        "key": key,
        "results": results,
    }


def question_results(game: Game, q: Question) -> dict:
    responses = db.session.execute(
        db.select(Response).where(Response.question_id == q.id, Response.player_id.in_(_active_player_ids(game)))
    ).scalars().all()
    return qt.summarize(q, responses, set((game.hidden or {}).get(str(q.id), [])))


def game_results(game: Game) -> list[dict]:
    """Every question of a game with its results (for the results page)."""
    out = []
    n = 0
    for sec in playable_sections(game.quiz):
        for q in sec.questions:
            n += 1
            spec = qt.qtype(q.type)
            scored = spec.scored and not game.quiz.is_poll
            out.append({
                "question": {
                    "id": q.id, "number": n, "type": q.type, "input": spec.input, "scored": scored, "text": q.text,
                    "settings": qt.public_settings(q.type, q.settings),
                    "options": [{"id": o.id, "text": o.text} for o in q.options],
                },
                "results": question_results(game, q),
                "key": qt.answer_key(q) if scored else {},
            })
    return out


def _active_player_ids(game: Game) -> list[int]:
    # Answers of removed players disappear from the results too.
    return [p.id for p in game.players if not p.kicked]


NEXT_LABELS = {
    "lobby": N_("Start quiz"),
    "section_intro": N_("Show first question"),
    "question": N_("End answering"),
}
POLL_LABELS = {
    "lobby": N_("Start poll"),
    "question": N_("Close voting"),
}


def host_snapshot(game: Game, base: dict) -> dict:
    d = dict(base)
    online = registry.online_players(game.id)
    d["players"] = [
        {"id": p.id, "name": p.name, "score": p.score, "online": p.id in online, "team_id": p.team_id}
        for p in game.players if not p.kicked
    ]
    secs, sec, q = _position(game)
    if q and game.state in ("question", "reveal"):
        d["answered"] = db.session.execute(
            db.select(func.count(Response.id))
            .where(Response.question_id == q.id, Response.player_id.in_(_player_ids(game)))
        ).scalar()
        if game.state == "question" and not d["question"]["scored"]:
            # Opinion questions: the screen shows the answers as they come in.
            d["live_results"] = question_results(game, q)
    if game.quiz.is_poll:
        if game.state == "reveal":
            more = (sec and game.question_idx + 1 < len(sec.questions)) or game.section_idx + 1 < len(secs)
            label = N_("Next question") if more else N_("Finish")
        else:
            label = POLL_LABELS.get(game.state)
    elif game.state == "reveal":
        more = sec and game.question_idx + 1 < len(sec.questions)
        label = N_("Next question") if more else N_("Show leaderboard")
    elif game.state == "leaderboard":
        label = N_("Next section") if game.section_idx + 1 < len(secs) else N_("Final results")
    else:
        label = NEXT_LABELS.get(game.state)
    d["next_label"] = _(label, game.quiz.ui_language) if label else None
    return d


def player_snapshot(game: Game, base: dict, player: Player, ranked, response: Response | None) -> dict:
    if player.kicked:
        return {"state": "kicked", "game_id": game.id}
    d = dict(base)
    rank = next((r for r, pid, _n, _s in ranked if pid == player.id), None)
    score = player.score
    if game.state == "question":
        # Don't leak whether the locked-in answer was right before the reveal.
        rank = None
        if response is not None:
            score -= response.points
    d["me"] = {"id": player.id, "name": player.name, "score": score, "rank": rank, "players": len(ranked)}
    team = team_for(game, player.team_id)
    if team is not None:
        d["me"]["team"] = {"id": team.id, "name": team.name, "color": team.color}
        if game.state in ("leaderboard", "finished"):
            row = next((r for r in d.get("team_board", []) if r["id"] == team.id), None)
            d["me"]["team"].update(rank=row and row["rank"], score=row and row["score"],
                                   teams=len(d.get("team_board", [])))
    if response is not None and game.state in ("question", "reveal"):
        mine = {"option_id": response.option_id, "value": qt.response_value(response)}
        if game.state == "reveal" and d["question"]["scored"]:
            mine.update(correct=response.correct, points=response.points)
        d["my_answer"] = mine
    return d


def _responses_for_current(game: Game) -> dict[int, Response]:
    if game.state not in ("question", "reveal") or game.current_question_id is None:
        return {}
    rows = db.session.execute(
        db.select(Response).where(
            Response.question_id == game.current_question_id, Response.player_id.in_(_player_ids(game)))
    ).scalars()
    return {r.player_id: r for r in rows}


def broadcast(game: Game):
    """Push fresh snapshots to the host room and every connected player."""
    ranked = ranking(game)
    base = base_snapshot(game, ranked)
    socketio.emit("state", host_snapshot(game, base), to=room_host(game.id))
    responses = _responses_for_current(game)
    online = registry.online_players(game.id)
    for p in game.players:
        if p.id in online:
            socketio.emit("state", player_snapshot(game, base, p, ranked, responses.get(p.id)), to=room_player(p.id))


def notify_host(game: Game):
    ranked = ranking(game)
    socketio.emit("state", host_snapshot(game, base_snapshot(game, ranked)), to=room_host(game.id))


def _send_player(game: Game, player: Player):
    ranked = ranking(game)
    base = base_snapshot(game, ranked)
    response = _responses_for_current(game).get(player.id)
    socketio.emit("state", player_snapshot(game, base, player, ranked, response), to=room_player(player.id))


# --- Socket.IO handlers ----------------------------------------------------------------

def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def on_connect(auth=None):
    auth = auth if isinstance(auth, dict) else {}
    game_id = _int(auth.get("game_id"))
    game = db.session.get(Game, game_id) if game_id else None
    if game is None:
        return False
    role = auth.get("role")
    if role == "host":
        uid = session.get("user_id")
        user = db.session.get(User, uid) if uid else None
        if not game.quiz.can_edit(user):
            return False
        join_room(room_host(game.id))
        registry.add(request.sid, game.id, "host")
        ensure_timer(game)
        notify_host(game)
        return None
    if role == "player":
        token = request.cookies.get(player_cookie_name(game.id), "")
        player = db.session.execute(db.select(Player).filter_by(token=token, game_id=game.id)).scalar_one_or_none() if token else None
        if player is None:
            return False
        join_room(room_player(player.id))
        registry.add(request.sid, game.id, "player", player.id)
        ensure_timer(game)
        _send_player(game, player)
        notify_host(game)
        return None
    return False


def on_disconnect(*_args):
    entry = registry.remove(request.sid)
    if entry and entry[1] == "player":
        game = db.session.get(Game, entry[0])
        if game:
            notify_host(game)


def _host_game():
    entry = registry.get(request.sid)
    if not entry or entry[1] != "host":
        return None
    return entry[0]


def _game_lang(game_id) -> str:
    game = db.session.get(Game, game_id) if game_id else None
    return game.quiz.ui_language if game else "en"


def _host_action(action, data=None):
    game_id = _host_game()
    if game_id is None:
        return _error(N_("Not the quizmaster."), "en")
    with registry.game_lock(game_id):
        game = load_game(game_id)
        if game is None or game.state == "finished":
            return _error(N_("This game has ended."), _game_lang(game_id))
        if action == "next":
            expected = (data or {}).get("from")
            if expected and expected != game.state:
                # Double click / stale screen: ignore, just resync.
                broadcast(game)
                return {"ok": True}
            advance(game)
        elif action == "close":
            close_question(game)
        elif action == "end":
            end_game(game)
        elif action == "hide":
            data = data or {}
            hide_answer(game, _int(data.get("question_id")), data.get("key"))
        elif action == "kick":
            player = kick(game, _int((data or {}).get("player_id")))
            if player:
                socketio.emit("state", {"state": "kicked", "game_id": game.id}, to=room_player(player.id))
        ensure_timer(game)
        broadcast(game)
    return {"ok": True}


def on_host_next(data=None):
    return _host_action("next", data)


def on_host_close(data=None):
    return _host_action("close", data)


def on_host_end(data=None):
    return _host_action("end", data)


def on_host_kick(data=None):
    return _host_action("kick", data)


def on_host_hide(data=None):
    return _host_action("hide", data)


def on_player_answer(data=None):
    entry = registry.get(request.sid)
    if not entry or entry[1] != "player":
        return _error(N_("Not connected as a player."), "en")
    game_id, _role, player_id = entry
    data = data if isinstance(data, dict) else {}
    with registry.game_lock(game_id):
        game = load_game(game_id)
        player = db.session.get(Player, player_id, populate_existing=True)
        if game is None or player is None:
            return _error(N_("Game not found."), _game_lang(game_id))
        answer = data.get("answer") if isinstance(data.get("answer"), dict) else {"option_id": _int(data.get("option_id"))}
        result = submit_answer(game, player, _int(data.get("question_id")), answer)
        if result["ok"]:
            if all_answered(game):
                close_question(game)
                broadcast(game)
            else:
                _send_player(game, player)
                notify_host(game)
    return result


def on_player_team(data=None):
    entry = registry.get(request.sid)
    if not entry or entry[1] != "player":
        return _error(N_("Not connected as a player."), "en")
    game_id, _role, player_id = entry
    data = data if isinstance(data, dict) else {}
    with registry.game_lock(game_id):
        game = load_game(game_id)
        player = db.session.get(Player, player_id, populate_existing=True)
        if game is None or player is None:
            return _error(N_("Game not found."), _game_lang(game_id))
        if not change_team(game, player, _int(data.get("team_id"))):
            return _error(N_("You can't change teams now."), game.quiz.ui_language)
        _send_player(game, player)
        notify_host(game)
    return {"ok": True}


def init_app(app):
    # Registered per app (Flask-SocketIO only queues decorator handlers before init_app).
    socketio.on_event("connect", on_connect)
    socketio.on_event("disconnect", on_disconnect)
    socketio.on_event("host:next", on_host_next)
    socketio.on_event("host:close", on_host_close)
    socketio.on_event("host:end", on_host_end)
    socketio.on_event("host:kick", on_host_kick)
    socketio.on_event("host:hide", on_host_hide)
    socketio.on_event("player:answer", on_player_answer)
    socketio.on_event("player:team", on_player_team)
