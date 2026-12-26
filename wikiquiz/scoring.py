"""Scoring: correct answers earn between 100% (instant) and 50% (at the buzzer) of the question's points."""

MIN_FRACTION = 0.5


def points_for(correct: bool, elapsed_ms: int, limit_ms: int, base: int) -> int:
    if not correct or base <= 0:
        return 0
    frac = 0.0 if limit_ms <= 0 else min(max(elapsed_ms / limit_ms, 0.0), 1.0)
    return round(base * (1 - (1 - MIN_FRACTION) * frac))


def rank_players(rows):
    """rows: iterable of (player_id, name, score, correct_time_ms).

    Sorted by score desc, then total time spent on correct answers asc, then name.
    Returns [(rank, player_id, name, score)] with shared ranks for exact ties.
    """
    ordered = sorted(rows, key=lambda r: (-r[2], r[3], r[1].casefold()))
    out = []
    prev_key, prev_rank = None, 0
    for i, (pid, name, score, t) in enumerate(ordered, 1):
        key = (score, t)
        rank = prev_rank if key == prev_key else i
        out.append((rank, pid, name, score))
        prev_key, prev_rank = key, rank
    return out


def rank_teams(rows, scoring: str = "average"):
    """rows: iterable of (team_id, name, position, [member scores]).

    A team's score is its members' average (fair for uneven teams) or their sum.
    Teams without members are left out. Returns [(rank, team_id, name, score, members)].
    """
    scored = []
    for tid, name, pos, scores in rows:
        if not scores:
            continue
        total = sum(scores)
        score = total if scoring == "sum" else round(total / len(scores))
        scored.append((score, pos, tid, name, len(scores)))
    scored.sort(key=lambda r: (-r[0], r[1]))
    out = []
    prev_score, prev_rank = None, 0
    for i, (score, _pos, tid, name, n) in enumerate(scored, 1):
        rank = prev_rank if score == prev_score else i
        out.append((rank, tid, name, score, n))
        prev_score, prev_rank = score, rank
    return out
