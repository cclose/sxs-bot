"""Strategies for forming balanced roulette teams."""
from decimal import Decimal

from .models import DomainError
from .power import parse_power


def player_power(value):
    if value is None or value == '':
        return None
    try:
        return parse_power(value)[0]
    except DomainError:
        return None


def balance_teams(players, profiles, team_size, rng):
    """Try shuffled arrangements and favor even known power, then role variety."""
    known = [p for p in players if profiles[p][2] is not None]
    unknown = [p for p in players if profiles[p][2] is None]
    team_count = len(players) // team_size
    best_groups = None
    best_score = None
    for _ in range(200):
        rng.shuffle(known)
        rng.shuffle(unknown)
        groups = [[] for _ in range(team_count)]
        # Spread known players across teams before filling remaining slots.
        for index, player in enumerate(known):
            groups[index % team_count].append(player)
        for player in unknown:
            candidates = [group for group in groups if len(group) < team_size]
            def overlap(group):
                roles = set().union(*(profiles[p][1] for p in group))
                classes = {profiles[p][0] for p in group}
                return (len(roles & profiles[player][1]), profiles[player][0] in classes and bool(profiles[player][0]))
            min(candidates, key=overlap).append(player)
        totals = [sum((profiles[p][2] or Decimal(0) for p in group), Decimal(0)) for group in groups]
        coverage = sum(len(set().union(*(profiles[p][1] for p in group))) for group in groups)
        classes = sum(len({profiles[p][0] for p in group if profiles[p][0]}) for group in groups)
        score = (max(totals) - min(totals), -coverage, -classes)
        if best_score is None or score < best_score:
            best_groups, best_score = groups, score
    return best_groups
