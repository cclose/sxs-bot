"""Strategies for forming balanced roulette teams."""
from decimal import Decimal, localcontext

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
    """Fill tank, healer and damage slots, then optimize power among candidates.

    Profiles contain class role, preferred roles, and parsed power. All queued
    players are candidates; anyone not selected remains in the queue.
    """
    count = len(players) // team_size
    if not count:
        return []
    powers = [profiles[p][2] for p in players if profiles[p][2] is not None]
    # Preserve every decimal digit when adding even very large or precise values.
    precision = max(28, max((p.adjusted() for p in powers), default=0)
                    - min((p.as_tuple().exponent for p in powers), default=0)
                    + len(str(team_size)) + 2)
    best_groups = best_score = None
    for _ in range(200):
        bins = {'tank': [], 'healer': [], 'damage': [], 'unknown': []}
        for player in players:
            role = profiles[player][0]
            bucket = 'damage' if role in ('fighter', 'mage') else role
            bins[bucket if bucket in bins else 'unknown'].append(player)
        for bucket in bins.values():
            rng.shuffle(bucket)
        groups = [[] for _ in range(count)]
        order = list(range(count))
        # A team of one cannot accommodate both; randomize which role comes first.
        support_roles = ['tank', 'healer']
        if team_size == 1:
            rng.shuffle(support_roles)
        for role in support_roles:
            rng.shuffle(order)
            for index in order:
                if len(groups[index]) < team_size and bins[role]:
                    groups[index].append(bins[role].pop())
        rng.shuffle(order)
        for index in order:
            while len(groups[index]) < team_size and bins['damage']:
                groups[index].append(bins['damage'].pop())
        remaining = [player for bucket in bins.values() for player in bucket]
        rng.shuffle(remaining)
        for index in order:
            while len(groups[index]) < team_size:
                groups[index].append(remaining.pop())
        with localcontext() as context:
            context.prec = precision
            totals = [sum((profiles[p][2] or Decimal(0) for p in group), Decimal(0)) for group in groups]
            power_difference = max(totals) - min(totals)
        coverage = sum(len(set().union(*(profiles[p][1] for p in group))) for group in groups)
        score = (power_difference, -coverage)
        if best_score is None or score < best_score:
            best_groups, best_score = groups, score
    for group in best_groups:
        rng.shuffle(group)
    return best_groups
