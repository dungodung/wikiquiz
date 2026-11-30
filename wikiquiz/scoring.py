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
