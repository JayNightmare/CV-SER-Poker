# * No-limit Texas Hold'em table state for a dealer-run game

"""
The dealer records every human action; the AI seat (always index 0, the dealer's position) is played by the dealer following the AI's commands. Seat order in ``players`` is clockwise starting from the AI.
"""

from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import Optional

from .evaluator import describe, evaluate


class Phase(str, Enum):
    SETUP = "SETUP"
    HOLE = "HOLE"
    BETTING = "BETTING"
    BOARD = "BOARD"
    SHOWDOWN = "SHOWDOWN"
    HAND_OVER = "HAND_OVER"


class Street(IntEnum):
    PREFLOP = 0
    FLOP = 1
    TURN = 2
    RIVER = 3


STREET_NAMES = ("Preflop", "Flop", "Turn", "River")


class Act(str, Enum):
    FOLD = "FOLD"
    CHECK = "CHECK"
    CALL = "CALL"
    BET = "BET"
    RAISE = "RAISE"
    ALL_IN = "ALL_IN"
    SMALL_BLIND = "SMALL_BLIND"
    BIG_BLIND = "BIG_BLIND"


@dataclass
class Player:
    pid: int
    name: str
    stack: int
    is_ai: bool = False
    camera_slot: Optional[int] = None
    camera_pos: int = 0
    camera_manual: bool = False
    sitting_out: bool = False
    leaving: bool = False
    hole: list = field(default_factory=list)
    in_hand: bool = False
    folded: bool = False
    all_in: bool = False
    street_bet: int = 0
    total_bet: int = 0
    acted: bool = False
    can_raise: bool = True

    @property
    def live(self) -> bool:
        return self.in_hand and not self.folded

    @property
    def can_act(self) -> bool:
        return self.live and not self.all_in


@dataclass
class ActionRecord:
    hand_no: int
    street: int
    pid: int
    action: Act
    put_in: int
    street_bet: int
    pot_after: int
    read: Optional[float] = None
    decision_seconds: Optional[float] = None


@dataclass
class Pot:
    amount: int
    eligible: list


@dataclass
class PotResult:
    amount: int
    eligible: list
    winners: list
    shares: dict
    hand_name: str = ""


@dataclass
class Legal:
    to_call: int
    can_check: bool
    can_raise: bool
    min_raise_to: int
    max_raise_to: int
    is_bet: bool


class Table:
    def __init__(
        self,
        small_blind: int = 5,
        big_blind: int = 10,
        chip_unit: int = 5,
        ai_name: str = "AI",
        ai_stack: int = 1000,
    ):
        self.small_blind = small_blind
        self.big_blind = big_blind
        self.chip_unit = chip_unit
        self.players: list[Player] = [Player(0, ai_name, ai_stack, is_ai=True)]
        self._next_pid = 1
        self.phase = Phase.SETUP
        self.street = Street.PREFLOP
        self.board: list[int] = []
        self.current_bet = 0
        self.min_raise = big_blind
        self.to_act: Optional[int] = None
        self.button: Optional[int] = None
        self._button_index = 0
        self.sb_pid: Optional[int] = None
        self.bb_pid: Optional[int] = None
        self.hand_no = 0
        self.history: list[ActionRecord] = []
        self.results: list[PotResult] = []

    # ---- seating -------------------------------------------------------

    @property
    def ai(self) -> Player:
        return self.players[0]

    def player(self, pid: int) -> Player:
        for player in self.players:
            if player.pid == pid:
                return player
        raise KeyError(pid)

    def index_of(self, pid: int) -> int:
        return next(i for i, p in enumerate(self.players) if p.pid == pid)

    @property
    def hand_active(self) -> bool:
        return self.phase not in (Phase.SETUP, Phase.HAND_OVER)

    def add_player(self, name: str, stack: int) -> Player:
        self._check_amount(stack)
        player = Player(self._next_pid, name, stack)
        self._next_pid += 1
        self.players.append(player)
        return player

    def remove_player(self, pid: int) -> None:
        player = self.player(pid)
        if player.is_ai:
            raise ValueError("The AI seat cannot be removed")
        if not (self.hand_active and player.in_hand):
            self.players.remove(player)
            return
        # Chips already committed stay in the pot, so the seat leaves after the hand.
        player.leaving = True
        if not player.live:
            return
        was_turn = self.phase == Phase.BETTING and self.to_act == pid
        self._fold_out(player)
        if was_turn:
            self._after_change(previous_index=self.index_of(pid))
        else:
            live = [p for p in self.players if p.live]
            if len(live) == 1:
                self._award({live[0].pid: 0})

    def move_player(self, pid: int, delta: int) -> None:
        if self.hand_active:
            raise ValueError("Seats can only be rearranged between hands")
        index = self.index_of(pid)
        target = index + delta
        if index == 0 or not 1 <= target < len(self.players):
            return
        self.players[index], self.players[target] = (
            self.players[target],
            self.players[index],
        )

    def set_stack(self, pid: int, stack: int) -> None:
        if self.hand_active:
            raise ValueError("Stacks can only be edited between hands")
        self._check_amount(stack)
        player = self.player(pid)
        player.stack = stack
        player.sitting_out = stack == 0

    def _check_amount(self, amount: int) -> None:
        if amount < 0 or amount % self.chip_unit:
            raise ValueError(
                f"Amount must be a non-negative multiple of {self.chip_unit}"
            )

    # ---- hand flow -----------------------------------------------------

    def seated(self) -> list[Player]:
        return [p for p in self.players if p.stack > 0 and not p.sitting_out]

    def start_hand(self) -> None:
        if self.hand_active:
            raise ValueError("Finish the current hand first")
        for player in self.players:
            if player.stack == 0:
                player.sitting_out = True
        seated = self.seated()
        if len(seated) < 2:
            raise ValueError("At least two players with chips are needed")
        self.hand_no += 1
        self.board = []
        self.street = Street.PREFLOP
        self.history = []
        self.results = []
        self.current_bet = 0
        self.min_raise = self.big_blind
        for player in self.players:
            player.hole = []
            player.in_hand = player in seated
            player.folded = player.all_in = player.acted = False
            player.can_raise = True
            player.street_bet = player.total_bet = 0

        self.button = self._next_seated_pid()
        order = self._clockwise_from(self.button)
        if len(seated) == 2:
            sb, bb = order[0], order[1]
        else:
            sb, bb = order[1], order[2]
        self.sb_pid, self.bb_pid = sb.pid, bb.pid
        self._post(sb, self.small_blind, Act.SMALL_BLIND)
        self._post(bb, self.big_blind, Act.BIG_BLIND)
        self.current_bet = self.big_blind
        self.phase = Phase.HOLE if self.ai.in_hand else Phase.BETTING
        if self.phase == Phase.BETTING:
            self._begin_betting()

    def set_ai_hole(self, cards: list[int]) -> None:
        if self.phase != Phase.HOLE:
            raise ValueError("Not waiting for the AI's hole cards")
        if len(cards) != 2 or len(set(cards)) != 2:
            raise ValueError("Enter two different cards")
        self.ai.hole = list(cards)
        self.phase = Phase.BETTING
        self._begin_betting()

    def board_cards_needed(self) -> int:
        if self.phase != Phase.BOARD:
            return 0
        return 3 if self.street == Street.PREFLOP else 1

    def deal_board(self, cards: list[int]) -> None:
        needed = self.board_cards_needed()
        if not needed:
            raise ValueError("Not waiting for board cards")
        if len(cards) != needed:
            raise ValueError(f"Enter exactly {needed} board card(s)")
        used = set(self.board) | set(self.ai.hole)
        if len(set(cards)) != len(cards) or used & set(cards):
            raise ValueError("Board cards must be unique and not in the AI's hand")
        self.board.extend(cards)
        self.street = Street(self.street + 1)
        if sum(1 for p in self.players if p.can_act) >= 2:
            self.phase = Phase.BETTING
            self._begin_betting()
        else:
            self._end_street()

    def legal(self) -> Legal:
        player = self.player(self.to_act)
        to_call = min(self.current_bet - player.street_bet, player.stack)
        max_to = player.street_bet + player.stack
        floor = (
            self.current_bet + self.min_raise if self.current_bet else self.big_blind
        )
        others_can_act = any(p.can_act and p.pid != player.pid for p in self.players)
        can_raise = player.can_raise and player.stack > to_call and others_can_act
        return Legal(
            to_call=to_call,
            can_check=to_call == 0,
            can_raise=can_raise,
            min_raise_to=min(floor, max_to),
            max_raise_to=max_to,
            is_bet=self.current_bet == 0,
        )

    def act(
        self,
        action: Act,
        raise_to: Optional[int] = None,
        read: Optional[float] = None,
        decision_seconds: Optional[float] = None,
    ) -> ActionRecord:
        if self.phase != Phase.BETTING or self.to_act is None:
            raise ValueError("No player is due to act")
        player = self.player(self.to_act)
        legal = self.legal()
        if action == Act.ALL_IN:
            if player.stack <= legal.to_call or not legal.can_raise:
                action = Act.CALL
            else:
                action, raise_to = (
                    Act.BET if legal.is_bet else Act.RAISE
                ), legal.max_raise_to

        put_in = 0
        if action == Act.FOLD:
            player.folded = True
        elif action == Act.CHECK:
            if not legal.can_check:
                raise ValueError(f"{player.name} cannot check, {legal.to_call} to call")
        elif action == Act.CALL:
            if legal.to_call == 0:
                action = Act.CHECK
            put_in = self._put(player, legal.to_call)
        elif action in (Act.BET, Act.RAISE):
            if not legal.can_raise:
                raise ValueError(f"{player.name} cannot raise here")
            if raise_to is None:
                raise ValueError("A bet or raise needs an amount")
            if raise_to > legal.max_raise_to:
                raise ValueError(
                    f"{player.name} only has {legal.max_raise_to} in total"
                )
            is_all_in = raise_to == legal.max_raise_to
            if raise_to < legal.min_raise_to and not is_all_in:
                raise ValueError(f"Minimum is {legal.min_raise_to}")
            if raise_to % self.chip_unit and not is_all_in:
                raise ValueError(f"Amount must be a multiple of {self.chip_unit}")
            action = Act.BET if legal.is_bet else Act.RAISE
            increase = raise_to - self.current_bet
            put_in = self._put(player, raise_to - player.street_bet)
            full_raise = increase >= self.min_raise
            if full_raise:
                self.min_raise = increase
            for other in self.players:
                if other is player or not other.can_act:
                    continue
                if full_raise:
                    other.can_raise = True
                elif other.acted:
                    other.can_raise = False
                other.acted = False
            self.current_bet = max(self.current_bet, raise_to)
        else:
            raise ValueError(f"Unsupported action {action}")

        player.acted = True
        record = ActionRecord(
            self.hand_no,
            int(self.street),
            player.pid,
            action,
            put_in,
            player.street_bet,
            self.pot_total(),
            read,
            decision_seconds,
        )
        self.history.append(record)
        self._after_change(previous_index=self.index_of(player.pid))
        return record

    def showdown_contenders(self) -> list[Player]:
        """Live players in a pot that more than one player can win."""
        contested = set()
        for pot in self.pots():
            if len(pot.eligible) > 1:
                contested.update(pot.eligible)
        return [p for p in self.players if p.pid in contested]

    def showdown(self, shown: dict) -> list[PotResult]:
        """Resolve pots; ``shown`` maps pid to two cards, or None for a muck."""
        if self.phase != Phase.SHOWDOWN:
            raise ValueError("Not at showdown")
        hands = {}
        seen = set(self.board)
        for player in self.showdown_contenders():
            cards = player.hole if player.is_ai else shown.get(player.pid)
            if not cards:
                continue
            if len(cards) != 2 or seen & set(cards) or len(set(cards)) != 2:
                raise ValueError(f"Invalid or duplicate cards for {player.name}")
            seen.update(cards)
            player.hole = list(cards)
            hands[player.pid] = evaluate([*cards, *self.board])
        self._award(hands)
        return self.results

    # ---- internals -----------------------------------------------------

    def pot_total(self) -> int:
        return sum(p.total_bet for p in self.players)

    def pots(self) -> list[Pot]:
        contributions = {p.pid: p.total_bet for p in self.players if p.total_bet}
        live = [p.pid for p in self.players if p.live]
        levels = sorted(
            {contributions.get(pid, 0) for pid in live if contributions.get(pid, 0)}
        )
        pots: list[Pot] = []
        previous = 0
        for level in levels:
            amount = sum(
                min(c, level) - min(c, previous) for c in contributions.values()
            )
            eligible = [pid for pid in live if contributions.get(pid, 0) >= level]
            if pots and pots[-1].eligible == eligible:
                pots[-1].amount += amount
            else:
                pots.append(Pot(amount, eligible))
            previous = level
        excess = sum(max(0, c - previous) for c in contributions.values())
        if excess:
            if pots:
                pots[-1].amount += excess
            else:
                pots.append(Pot(excess, live))
        return pots

    def _post(self, player: Player, amount: int, kind: Act) -> None:
        put_in = self._put(player, min(amount, player.stack))
        self.history.append(
            ActionRecord(
                self.hand_no,
                int(self.street),
                player.pid,
                kind,
                put_in,
                player.street_bet,
                self.pot_total(),
            )
        )

    def _put(self, player: Player, amount: int) -> int:
        amount = min(amount, player.stack)
        player.stack -= amount
        player.street_bet += amount
        player.total_bet += amount
        if player.stack == 0:
            player.all_in = True
        return amount

    def _clockwise_from(self, pid: int) -> list[Player]:
        start = self.index_of(pid)
        ordered = self.players[start:] + self.players[:start]
        return [p for p in ordered if p.in_hand]

    def _next_seated_pid(self) -> int:
        """Button moves one seat clockwise (or starts with the AI's seat)."""
        count = len(self.players)
        if self.button is None:
            start, offsets = 0, range(0, count)
        elif any(p.pid == self.button for p in self.players):
            start, offsets = self.index_of(self.button), range(1, count + 1)
        else:
            start, offsets = min(self._button_index, count - 1), range(0, count)
        for offset in offsets:
            candidate = self.players[(start + offset) % count]
            if candidate.in_hand:
                self._button_index = (start + offset) % count
                return candidate.pid
        raise ValueError("No seated players")

    def _index_or_zero(self, pid: Optional[int]) -> int:
        for index, player in enumerate(self.players):
            if player.pid == pid:
                return index
        return 0

    def _first_to_act_after(self, index: int) -> Optional[int]:
        count = len(self.players)
        for offset in range(1, count + 1):
            candidate = self.players[(index + offset) % count]
            if candidate.can_act and (
                not candidate.acted or candidate.street_bet < self.current_bet
            ):
                return candidate.pid
        return None

    def _begin_betting(self) -> None:
        anchor = self.bb_pid if self.street == Street.PREFLOP else self.button
        self.to_act = self._first_to_act_after(self._index_or_zero(anchor))
        if self.to_act is None:
            self._end_street()

    def _after_change(self, previous_index: Optional[int]) -> None:
        live = [p for p in self.players if p.live]
        if len(live) == 1:
            self._award({live[0].pid: 0})
            return
        if self.phase != Phase.BETTING:
            return
        start = previous_index if previous_index is not None else 0
        next_pid = self._first_to_act_after(start)
        if next_pid is None:
            self._end_street()
        else:
            self.to_act = next_pid

    def _end_street(self) -> None:
        self.to_act = None
        self.current_bet = 0
        self.min_raise = self.big_blind
        for player in self.players:
            player.street_bet = 0
            player.acted = False
            player.can_raise = True
        self.phase = Phase.SHOWDOWN if self.street == Street.RIVER else Phase.BOARD
        if self.phase == Phase.SHOWDOWN and len(self.showdown_contenders()) <= 1:
            self._award({p.pid: 0 for p in self.players if p.live})

    def _fold_out(self, player: Player) -> None:
        player.folded = True
        self.history.append(
            ActionRecord(
                self.hand_no,
                int(self.street),
                player.pid,
                Act.FOLD,
                0,
                player.street_bet,
                self.pot_total(),
            )
        )

    def _award(self, scores: dict) -> None:
        self.results = []
        button_index = self.index_of(self.button) if self.button is not None else 0
        clockwise = self.players[button_index + 1 :] + self.players[: button_index + 1]
        for pot in self.pots():
            contenders = [pid for pid in pot.eligible if pid in scores]
            if not contenders:
                contenders = list(pot.eligible)
            best = max(scores.get(pid, 0) for pid in contenders)
            winners = [
                p.pid
                for p in clockwise
                if p.pid in contenders and scores.get(p.pid, 0) == best
            ]
            units, remainder = divmod(pot.amount // self.chip_unit, len(winners))
            shares = {}
            for index, pid in enumerate(winners):
                shares[pid] = (units + (1 if index < remainder else 0)) * self.chip_unit
            odd = pot.amount % self.chip_unit
            if odd:
                shares[winners[0]] += odd
            for pid, share in shares.items():
                self.player(pid).stack += share
            hand_name = describe(best) if len(pot.eligible) > 1 and best else ""
            self.results.append(
                PotResult(pot.amount, pot.eligible, winners, shares, hand_name)
            )
        for player in self.players:
            player.total_bet = 0
            player.street_bet = 0
        self.players = [p for p in self.players if not p.leaving]
        self.to_act = None
        self.phase = Phase.HAND_OVER
