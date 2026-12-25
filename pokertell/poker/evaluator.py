# * Fast-enough pure Python 5-7 card Texas Hold'em evaluator

"""
`evaluate` returns an int where higher is better: the hand category sits in bits 20+ and up to five tie-break ranks occupy 4 bits each below it.
"""

CATEGORY_NAMES = (
    "High card",
    "Pair",
    "Two pair",
    "Trips",
    "Straight",
    "Flush",
    "Full house",
    "Quads",
    "Straight flush",
)

_POPCOUNT = [bin(mask).count("1") for mask in range(1 << 13)]
_RANKS_DESC = [
    tuple(r for r in range(12, -1, -1) if mask >> r & 1) for mask in range(1 << 13)
]


def _straight_high(mask: int) -> int:
    for high in range(12, 3, -1):
        run = 0b11111 << (high - 4)
        if mask & run == run:
            return high
    wheel = (1 << 12) | 0b1111
    return 3 if mask & wheel == wheel else -1


_STRAIGHT_HIGH = [_straight_high(mask) for mask in range(1 << 13)]


def _code(ranks) -> int:
    value = 0
    for index, rank in enumerate(ranks[:5]):
        value |= rank << (16 - 4 * index)
    return value


def evaluate(cards) -> int:
    counts = [0] * 13
    suits = [0, 0, 0, 0]
    mask = 0
    for card in cards:
        rank = card >> 2
        counts[rank] += 1
        suits[card & 3] |= 1 << rank
        mask |= 1 << rank

    flush_score = -1
    for suit_mask in suits:
        if _POPCOUNT[suit_mask] >= 5:
            high = _STRAIGHT_HIGH[suit_mask]
            if high >= 0:
                return (8 << 20) | (high << 16)
            flush_score = (5 << 20) | _code(_RANKS_DESC[suit_mask])
            break

    quads, trips, pairs, singles = [], [], [], []
    for rank in range(12, -1, -1):
        count = counts[rank]
        if count == 4:
            quads.append(rank)
        elif count == 3:
            trips.append(rank)
        elif count == 2:
            pairs.append(rank)
        elif count == 1:
            singles.append(rank)

    if quads:
        kicker = max([r for r in _RANKS_DESC[mask] if r != quads[0]], default=0)
        return (7 << 20) | _code((quads[0], kicker))
    if trips and (len(trips) > 1 or pairs):
        pair = max(trips[1] if len(trips) > 1 else -1, pairs[0] if pairs else -1)
        return (6 << 20) | _code((trips[0], pair))
    if flush_score >= 0:
        return flush_score
    high = _STRAIGHT_HIGH[mask]
    if high >= 0:
        return (4 << 20) | (high << 16)
    if trips:
        kickers = [r for r in _RANKS_DESC[mask] if r != trips[0]][:2]
        return (3 << 20) | _code((trips[0], *kickers))
    if len(pairs) >= 2:
        kicker = max([r for r in _RANKS_DESC[mask] if r not in pairs[:2]], default=0)
        return (2 << 20) | _code((pairs[0], pairs[1], kicker))
    if pairs:
        kickers = [r for r in _RANKS_DESC[mask] if r != pairs[0]][:3]
        return (1 << 20) | _code((pairs[0], *kickers))
    return _code(_RANKS_DESC[mask])


def category(score: int) -> int:
    return score >> 20


def describe(score: int) -> str:
    return CATEGORY_NAMES[category(score)]
