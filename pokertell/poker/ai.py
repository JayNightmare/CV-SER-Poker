# * AI decision policy: equity vs pot odds, shaped by mood and opponent reads

import random
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from .chips import round_to_unit
from .equity import OpponentRange, equity
from .table import Act, Phase, Street, Table


class Mood(str, Enum):
    CONSERVATIVE = "CONSERVATIVE"
    NEUTRAL = "NEUTRAL"
    AGGRESSIVE = "AGGRESSIVE"


@dataclass(frozen=True)
class MoodProfile:
    margin: float
    value_k: float
    read_weight: float
    bet_fraction: float
    bluff_rate: float
    bluff_edge: float


PROFILES = {
    Mood.CONSERVATIVE: MoodProfile(0.05, 0.35, 0.5, 0.5, 0.0, 0.0),
    Mood.NEUTRAL: MoodProfile(0.02, 0.25, 1.0, 0.66, 0.3, 1.15),
    Mood.AGGRESSIVE: MoodProfile(-0.02, 0.18, 1.3, 0.75, 0.65, 0.9),
}

BASELINE_READ = 0.12  # matches telemetry.tells.NEUTRAL


@dataclass
class OpponentView:
    pid: int
    name: str
    preflop: str = "none"
    aggressive_postflop: bool = False
    aggressive_this_street: bool = False
    all_in: bool = False
    read: float = BASELINE_READ
    confidence: float = 0.0


@dataclass
class Situation:
    hole: list
    board: list
    street: int
    pot: int
    to_call: int
    current_bet: int
    street_bet: int
    min_raise_to: int
    max_raise_to: int
    can_raise: bool
    big_blind: int
    chip_unit: int
    opponents: list = field(default_factory=list)


@dataclass
class Decision:
    action: Act
    raise_to: Optional[int]
    put_in: int
    equity: float
    required: float
    reasons: list

    @property
    def label(self) -> str:
        if self.action in (Act.FOLD, Act.CHECK):
            return self.action.value
        if self.action == Act.CALL:
            return f"CALL {self.put_in}"
        if self.action == Act.ALL_IN:
            return f"ALL IN {self.put_in}"
        verb = "BET" if self.action == Act.BET else "RAISE TO"
        return f"{verb} {self.raise_to}"


def situation_from_table(table: Table, reads: dict) -> Situation:
    """``reads`` maps pid to ``(read, confidence)``."""
    if table.phase != Phase.BETTING or table.to_act != table.ai.pid:
        raise ValueError("It is not the AI's turn")
    legal = table.legal()
    opponents = []
    for player in table.players:
        if player.is_ai or not player.live:
            continue
        actions = [r for r in table.history if r.pid == player.pid]
        pre = [r.action for r in actions if r.street == Street.PREFLOP]
        if Act.RAISE in pre or Act.BET in pre:
            preflop = "raise"
        elif Act.CALL in pre:
            preflop = "call"
        elif Act.CHECK in pre or Act.BIG_BLIND in pre:
            preflop = "check"
        else:
            preflop = "none"
        aggressive = {r.street for r in actions if r.action in (Act.BET, Act.RAISE)}
        read, confidence = reads.get(player.pid, (BASELINE_READ, 0.0))
        opponents.append(
            OpponentView(
                pid=player.pid,
                name=player.name,
                preflop=preflop,
                aggressive_postflop=any(s > Street.PREFLOP for s in aggressive),
                aggressive_this_street=int(table.street) in aggressive,
                all_in=player.all_in,
                read=read,
                confidence=confidence,
            )
        )
    ai = table.ai
    return Situation(
        hole=list(ai.hole),
        board=list(table.board),
        street=int(table.street),
        pot=table.pot_total(),
        to_call=legal.to_call,
        current_bet=table.current_bet,
        street_bet=ai.street_bet,
        min_raise_to=legal.min_raise_to,
        max_raise_to=legal.max_raise_to,
        can_raise=legal.can_raise,
        big_blind=table.big_blind,
        chip_unit=table.chip_unit,
        opponents=opponents,
    )


def opponent_range(view: OpponentView, profile: MoodProfile) -> OpponentRange:
    floor = {"raise": 0.55, "call": 0.3, "check": 0.0, "none": 0.15}[view.preflop]
    if view.all_in:
        floor = max(floor, 0.6)
    connect = (
        0.7 if view.aggressive_this_street else 0.5 if view.aggressive_postflop else 0.0
    )
    # Stress above a player's own baseline widens the range we expect; calm tightens it.
    shift = (view.read - BASELINE_READ) * view.confidence * profile.read_weight
    factor = min(1.4, max(0.4, 1 - 1.2 * shift))
    return OpponentRange(min(0.85, floor * factor), min(0.9, connect * factor))


def fold_probability(view: OpponentView) -> float:
    if view.all_in:
        return 0.0
    probability = 0.4
    if view.aggressive_this_street:
        probability -= 0.25
    elif view.preflop in ("check", "none") and not view.aggressive_postflop:
        probability += 0.15
    probability += (view.read - BASELINE_READ) * view.confidence * 0.4
    return min(0.85, max(0.05, probability))


def decide(
    situation: Situation,
    mood: Mood = Mood.NEUTRAL,
    rng: Optional[random.Random] = None,
    iterations: int = 3000,
    time_budget: float = 0.6,
) -> Decision:
    rng = rng or random.Random()
    profile = PROFILES[mood]
    s = situation
    ranges = [opponent_range(view, profile) for view in s.opponents]
    result = equity(
        s.hole, s.board, ranges, iterations=iterations, time_budget=time_budget, rng=rng
    )
    eq = result.equity
    count = max(1, len(s.opponents))
    fair = 1 / (count + 1)
    value_line = fair + (1 - fair) * profile.value_k
    raise_line = value_line + 0.07
    required = s.to_call / (s.pot + s.to_call) if s.to_call else 0.0

    reasons = [f"Equity {eq:.0%} vs {count} opponent{'s' if count > 1 else ''}"]
    if s.to_call:
        reasons.append(f"Needs {required + profile.margin:.0%} to call {s.to_call}")
    for view in s.opponents:
        if view.confidence >= 0.5 and view.read - BASELINE_READ >= 0.25:
            reasons.append(f"{view.name} reads stressed ({view.read:.0%})")

    fold_equity = 1.0
    for view in s.opponents:
        fold_equity *= fold_probability(view)

    def sized(fraction: float) -> int:
        if s.street == Street.PREFLOP:
            target = (
                s.current_bet * 3 if s.current_bet > s.big_blind else s.big_blind * 3
            )
            limpers = sum(
                1
                for v in s.opponents
                if v.preflop == "call" and s.current_bet <= s.big_blind
            )
            target += limpers * s.big_blind
        else:
            target = s.current_bet + max(
                s.min_raise_to - s.current_bet, fraction * (s.pot + s.to_call)
            )
        target = round_to_unit(target, s.chip_unit)
        target = min(s.max_raise_to, max(s.min_raise_to, target))
        if target >= 0.7 * s.max_raise_to and eq >= value_line:
            target = s.max_raise_to
        return target

    def aggressive(fraction: float, why: str) -> Decision:
        raise_to = sized(fraction)
        put_in = raise_to - s.street_bet
        if raise_to == s.max_raise_to:
            action = Act.ALL_IN
        else:
            action = Act.BET if s.current_bet == 0 else Act.RAISE
        reasons.append(why)
        return Decision(action, raise_to, put_in, eq, required, reasons)

    def passive(action: Act, why: str) -> Decision:
        put_in = s.to_call if action == Act.CALL else 0
        reasons.append(why)
        return Decision(action, None, put_in, eq, required, reasons)

    short_stack = s.max_raise_to - s.street_bet <= s.pot
    if s.to_call == 0:
        if s.can_raise and eq >= value_line:
            fraction = 1.0 if short_stack else profile.bet_fraction
            return aggressive(fraction, "Betting for value")
        bet_size = max(s.big_blind, profile.bet_fraction * 0.75 * s.pot)
        breakeven = bet_size / (s.pot + bet_size)
        semi_bluff = s.street in (Street.FLOP, Street.TURN) and eq >= fair * 0.8
        if (
            s.can_raise
            and profile.bluff_rate
            and s.street > Street.PREFLOP
            and fold_equity * (1.25 if semi_bluff else 1.0)
            > breakeven * profile.bluff_edge
            and rng.random() < profile.bluff_rate
        ):
            return aggressive(
                profile.bet_fraction * 0.75,
                (
                    "Semi-bluff into a weak-looking field"
                    if semi_bluff
                    else "Bluff: opponents look likely to fold"
                ),
            )
        return passive(Act.CHECK, "Checking: not enough to bet")

    if eq < required + profile.margin:
        return passive(Act.FOLD, "Folding: equity below pot odds")
    if s.can_raise and eq >= raise_line:
        return aggressive(profile.bet_fraction, "Raising for value")
    if (
        s.can_raise
        and mood == Mood.AGGRESSIVE
        and s.street in (Street.FLOP, Street.TURN)
        and eq >= fair
        and fold_equity > 0.35
        and rng.random() < profile.bluff_rate * 0.5
    ):
        return aggressive(profile.bet_fraction, "Pressure raise with equity")
    if s.to_call >= s.max_raise_to - s.street_bet:
        reasons.append("Call puts the AI all in")
    return passive(Act.CALL, "Calling: price is right")
