# * Monte Carlo equity against opponents with action- and tell-shaped ranges

import random
import time
from dataclasses import dataclass
from itertools import combinations

from .cards import DECK
from .evaluator import category, evaluate


def chen_score(card_a: int, card_b: int) -> float:
    high, low = sorted((card_a >> 2, card_b >> 2), reverse=True)
    suited = (card_a & 3) == (card_b & 3)
    points = {12: 10.0, 11: 8.0, 10: 7.0, 9: 6.0}.get(high, (high + 2) / 2)
    if high == low:
        return max(5.0, points * 2)
    if suited:
        points += 2
    gap = high - low - 1
    points -= (0, 1, 2, 4)[gap] if gap < 4 else 5
    if gap <= 1 and high < 10:
        points += 1
    return points


def _build_percentiles() -> dict:
    scores = {}
    for a, b in combinations(DECK, 2):
        high, low = sorted((a >> 2, b >> 2), reverse=True)
        key = (high, low, (a & 3) == (b & 3))
        scores.setdefault(key, [chen_score(a, b), 0])[1] += 1
    total = sum(count for _, count in scores.values())
    ordered = sorted(scores.items(), key=lambda item: item[1][0])
    result, below, index = {}, 0, 0
    while index < len(ordered):
        score = ordered[index][1][0]
        group = [item for item in ordered[index:] if item[1][0] == score]
        group_combos = sum(item[1][1] for item in group)
        for key, _ in group:
            result[key] = (below + group_combos / 2) / total
        below += group_combos
        index += len(group)
    return result


_PERCENTILE = _build_percentiles()


def preflop_percentile(card_a: int, card_b: int) -> float:
    """Fraction of starting hands this hand beats (0 = worst, ~1 = aces)."""
    high, low = sorted((card_a >> 2, card_b >> 2), reverse=True)
    return _PERCENTILE[(high, low, (card_a & 3) == (card_b & 3))]


@dataclass
class OpponentRange:
    preflop_floor: float = 0.0
    """Hands below this preflop percentile are excluded from the range."""
    postflop_connect: float = 0.0
    """Probability of discarding sampled hands that missed the board."""


def connects(card_a: int, card_b: int, board) -> bool:
    if len(board) < 3:
        return True
    if category(evaluate([card_a, card_b, *board])) > category(evaluate(board)):
        return True
    for suit in {card_a & 3, card_b & 3}:
        if sum(1 for card in (card_a, card_b, *board) if card & 3 == suit) >= 4:
            return True
    return _straight_draw((card_a, card_b), board)


def _rank_bits(cards) -> int:
    # Bit 0 is a low ace, bits 1-13 are deuce..ace.
    bits = 0
    for card in cards:
        rank = card >> 2
        bits |= 1 << (rank + 1)
        if rank == 12:
            bits |= 1
    return bits


def _straight_draw(hole, board) -> bool:
    all_bits = _rank_bits((*hole, *board))
    hole_bits = _rank_bits(hole)
    for low in range(0, 11):
        run = 0b1111 << low
        if all_bits & run == run and hole_bits & run:
            return True
    return False


@dataclass
class EquityResult:
    equity: float
    win: float
    tie: float
    iterations: int


def equity(
    hero,
    board,
    opponents: list[OpponentRange],
    iterations: int = 3000,
    time_budget: float = 0.6,
    rng: random.Random | None = None,
) -> EquityResult:
    if not opponents:
        return EquityResult(1.0, 1.0, 0.0, 0)
    rng = rng or random.Random()
    rand = rng.random
    dead = set(hero) | set(board)
    base = [card for card in DECK if card not in dead]
    need_board = 5 - len(board)
    started = time.perf_counter()
    total = wins = ties = 0.0
    done = 0
    for done in range(1, iterations + 1):
        avail = base[:]
        size = len(avail)
        used = 0
        hands = []
        for read in opponents:
            for _attempt in range(40):
                i = used + int(rand() * (size - used))
                j = used + int(rand() * (size - used - 1))
                if j >= i:
                    j += 1
                a, b = avail[i], avail[j]
                if (
                    read.preflop_floor > 0
                    and preflop_percentile(a, b) < read.preflop_floor
                ):
                    continue
                if (
                    read.postflop_connect > 0
                    and len(board) >= 3
                    and rand() < read.postflop_connect
                    and not connects(a, b, board)
                ):
                    continue
                break
            avail[i], avail[used] = avail[used], avail[i]
            if j == used:
                j = i
            avail[j], avail[used + 1] = avail[used + 1], avail[j]
            hands.append((a, b))
            used += 2
        runout = list(board)
        for _ in range(need_board):
            k = used + int(rand() * (size - used))
            avail[k], avail[used] = avail[used], avail[k]
            runout.append(avail[used])
            used += 1
        hero_score = evaluate([*hero, *runout])
        best_opp = max(evaluate([a, b, *runout]) for a, b in hands)
        if hero_score > best_opp:
            wins += 1
            total += 1
        elif hero_score == best_opp:
            tied = 1 + sum(
                1 for a, b in hands if evaluate([a, b, *runout]) == hero_score
            )
            ties += 1
            total += 1 / tied
        if done % 128 == 0 and time.perf_counter() - started > time_budget:
            break
    return EquityResult(total / done, wins / done, ties / done, done)
