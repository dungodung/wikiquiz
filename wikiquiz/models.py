from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .extensions import db


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


@event.listens_for(Engine, "connect")
def _sqlite_foreign_keys(dbapi_connection, _record):
    # SQLite only enforces ON DELETE CASCADE with this pragma on.
    if type(dbapi_connection).__module__.startswith("sqlite3"):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


QUIZ_KINDS = ("quiz", "poll")


class User(db.Model):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Wikimedia central user id (the OAuth profile "sub"); "dev-<name>" for dev logins.
    wiki_id: Mapped[str] = mapped_column(String(64), unique=True)
    username: Mapped[str] = mapped_column(String(255), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_login_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Interface preferences (see i18n.LANGUAGES and i18n.THEMES).
    language: Mapped[str] = mapped_column(String(16), default="en", server_default="en")
    theme: Mapped[str] = mapped_column(String(8), default="auto", server_default="auto")

    quizzes: Mapped[list[Quiz]] = relationship(back_populates="owner", cascade="all, delete-orphan")


class Quiz(db.Model):
    __tablename__ = "quizzes"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(255), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    join_code: Mapped[str] = mapped_column(String(16), unique=True)
    # "quiz" (scored, with a leaderboard) or "poll" (anonymous, results only).
    kind: Mapped[str] = mapped_column(String(8), default="quiz", server_default="quiz")
    # Seconds; 0 = no time limit (the quizmaster closes the question).
    default_time_limit: Mapped[int] = mapped_column(Integer, default=20)
    # Language the quiz is written in (i18n.QUIZ_LANGUAGES). If WikiQuiz has an
    # interface in that language, players and the projector screen use it.
    language: Mapped[str] = mapped_column(String(16), default="en", server_default="en")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    owner: Mapped[User] = relationship(back_populates="quizzes")
    sections: Mapped[list[Section]] = relationship(
        back_populates="quiz", cascade="all, delete-orphan", order_by="Section.position"
    )
    shares: Mapped[list[QuizShare]] = relationship(back_populates="quiz", cascade="all, delete-orphan")
    games: Mapped[list[Game]] = relationship(
        back_populates="quiz", cascade="all, delete-orphan", order_by="Game.id"
    )

    def can_edit(self, user: User | None) -> bool:
        if user is None:
            return False
        return user.id == self.owner_id or any(s.user_id == user.id for s in self.shares)

    def is_owner(self, user: User | None) -> bool:
        return user is not None and user.id == self.owner_id

    @property
    def question_count(self) -> int:
        return sum(len(s.questions) for s in self.sections)

    @property
    def ui_language(self) -> str:
        from .i18n import normalize

        return normalize(self.language)

    @property
    def is_poll(self) -> bool:
        return self.kind == "poll"

    def active_game(self) -> Game | None:
        for g in reversed(self.games):
            if not g.is_over:
                return g
        return None


class QuizShare(db.Model):
    __tablename__ = "quiz_shares"
    __table_args__ = (UniqueConstraint("quiz_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey("quizzes.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    quiz: Mapped[Quiz] = relationship(back_populates="shares")
    user: Mapped[User] = relationship()


class Section(db.Model):
    __tablename__ = "sections"

    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey("quizzes.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(255), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    image: Mapped[str] = mapped_column(String(255), default="")

    quiz: Mapped[Quiz] = relationship(back_populates="sections")
    questions: Mapped[list[Question]] = relationship(
        back_populates="section", cascade="all, delete-orphan", order_by="Question.position"
    )


class Question(db.Model):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    # A key of questiontypes.TYPES.
    type: Mapped[str] = mapped_column(String(32), default="single_choice")
    text: Mapped[str] = mapped_column(Text, default="")
    image: Mapped[str] = mapped_column(String(255), default="")
    # Type-specific settings (questiontypes.clean_settings); None = defaults.
    settings: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # None = use the quiz's default_time_limit; 0 = no time limit.
    time_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    points: Mapped[int] = mapped_column(Integer, default=1000)

    section: Mapped[Section] = relationship(back_populates="questions")
    options: Mapped[list[AnswerOption]] = relationship(
        back_populates="question", cascade="all, delete-orphan", order_by="AnswerOption.position"
    )
    responses: Mapped[list[Response]] = relationship(
        back_populates="question", cascade="all, delete-orphan", passive_deletes=True
    )

    def effective_time_limit(self) -> int:
        """Seconds; 0 = no time limit."""
        return self.time_limit if self.time_limit is not None else self.section.quiz.default_time_limit

    def correct_option(self) -> AnswerOption | None:
        return next((o for o in self.options if o.is_correct), None)


class AnswerOption(db.Model):
    __tablename__ = "answer_options"

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text, default="")
    is_correct: Mapped[bool] = mapped_column(Boolean, default=False)

    question: Mapped[Question] = relationship(back_populates="options")


# "open" is the one state of a self-paced game: each player has their own position.
GAME_STATES = ("lobby", "section_intro", "question", "reveal", "leaderboard", "open", "finished")
GAME_MODES = ("live", "self")


class Game(db.Model):
    """One live run of a quiz."""

    __tablename__ = "games"

    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey("quizzes.id", ondelete="CASCADE"), index=True)
    host_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    state: Mapped[str] = mapped_column(String(20), default="lobby")
    # "live" (the quizmaster runs it on a screen) or "self" (a link players take at their own pace).
    mode: Mapped[str] = mapped_column(String(8), default="live", server_default="live")
    # Self-paced: when the link stops taking answers (None = until the quizmaster closes it).
    closes_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Indexes into live.playable_sections(quiz) and that section's questions.
    section_idx: Mapped[int] = mapped_column(Integer, default=-1)
    question_idx: Mapped[int] = mapped_column(Integer, default=-1)
    current_question_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    question_started_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # None while a question with no time limit is open.
    question_deadline_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Answers the quizmaster hid from the screen: {"<question id>": [questiontypes.hidden_key_*]}.
    hidden: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Teams (quizzes only): None = no teams; "average" or "sum" = how a team's score is counted.
    team_scoring: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # "choose" = players pick their team when joining; "auto" = assigned to keep teams even.
    team_join: Mapped[str] = mapped_column(String(8), default="choose", server_default="choose")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    quiz: Mapped[Quiz] = relationship(back_populates="games")
    host: Mapped[User | None] = relationship()

    @property
    def is_self_paced(self) -> bool:
        return self.mode == "self"

    @property
    def is_over(self) -> bool:
        """Finished, or a self-paced game past its closing time (closed for real on the next visit)."""
        return self.state == "finished" or (
            self.closes_at is not None and self.state != "finished" and utcnow() >= self.closes_at)
    players: Mapped[list[Player]] = relationship(
        back_populates="game", cascade="all, delete-orphan", order_by="Player.id"
    )
    teams: Mapped[list[Team]] = relationship(
        back_populates="game", cascade="all, delete-orphan", order_by="Team.position"
    )


TEAM_SCORING = ("average", "sum")
TEAM_JOIN = ("choose", "auto")


class Team(db.Model):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(primary_key=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(32))
    # Index into the team colour palette (app.css .team-c0 … .team-c7).
    color: Mapped[int] = mapped_column(Integer, default=0)

    game: Mapped[Game] = relationship(back_populates="teams")
    players: Mapped[list[Player]] = relationship(back_populates="team", order_by="Player.id")


class Player(db.Model):
    __tablename__ = "players"
    __table_args__ = (UniqueConstraint("game_id", "name_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(32))
    name_key: Mapped[str] = mapped_column(String(32))
    token: Mapped[str] = mapped_column(String(64), unique=True, default=lambda: secrets.token_urlsafe(32))
    score: Mapped[int] = mapped_column(Integer, default=0)
    kicked: Mapped[bool] = mapped_column(Boolean, default=False)
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    team_id: Mapped[int | None] = mapped_column(
        ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Self-paced games: the player's own place in the quiz (index into the list of all
    # questions) and when their current question started; finished_at once they are through.
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    question_started_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    game: Mapped[Game] = relationship(back_populates="players")
    team: Mapped[Team | None] = relationship(back_populates="players")
    responses: Mapped[list[Response]] = relationship(
        back_populates="player", cascade="all, delete-orphan", passive_deletes=True
    )


class Response(db.Model):
    __tablename__ = "responses"
    __table_args__ = (UniqueConstraint("player_id", "question_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    # The chosen option of a single-answer choice question (kept for simple counting).
    option_id: Mapped[int | None] = mapped_column(
        ForeignKey("answer_options.id", ondelete="SET NULL"), nullable=True
    )
    # The answer, shaped by the question type's input (see questiontypes).
    value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    correct: Mapped[bool] = mapped_column(Boolean, default=False)
    points: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    player: Mapped[Player] = relationship(back_populates="responses")
    question: Mapped[Question] = relationship(back_populates="responses")


class CommonsImage(db.Model):
    """Cached Commons imageinfo (thumbnail URL and attribution)."""

    __tablename__ = "commons_images"

    filename: Mapped[str] = mapped_column(String(255), primary_key=True)
    exists: Mapped[bool] = mapped_column(Boolean, default=True)
    thumb_url: Mapped[str] = mapped_column(String(1024), default="")
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    artist: Mapped[str] = mapped_column(String(512), default="")
    license: Mapped[str] = mapped_column(String(128), default="")
    descr_url: Mapped[str] = mapped_column(String(1024), default="")
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
