import random

import pytest

from pokertell.poker.ai import (
    Mood,
    OpponentView,
    Situation,
    decide,
    situation_from_table,
)
from pokertell.poker.cards import parse_cards
from pokertell.poker.chips import breakdown
from pokertell.poker.equity import OpponentRange, equity
from pokertell.poker.evaluator import CATEGORY_NAMES, category, evaluate
from pokertell.poker.table import Act, Phase, Street, Table


def cat(text):
    return CATEGORY_NAMES[category(evaluate(parse_cards(text)))].lower()


@pytest.mark.parametrize(
    "hand, expected",
    [
        ("Ah Kh Qh Jh 10h 2c 3d", "straight flush"),
        ("Ah 2c 3d 4s 5h 9c Kd", "straight"),
        ("9h 9c 9d 4s 4h 2c Kd", "full house"),
        ("2h 7h 9h Jh Kh Ac Ad", "flush"),
        ("Ac Ad Kc Kd Qs Qh 2c", "two pair"),
    ],
)
def test_categories(hand, expected):
    assert cat(hand) == expected


def test_kicker_and_wheel_ordering():
    assert evaluate(parse_cards("Ah Ad Kc 7s 4d")) > evaluate(
        parse_cards("Ah Ad Qc 7s 4d")
    )
    assert evaluate(parse_cards("2c 3d 4h 5s 6c")) > evaluate(
        parse_cards("Ac 2d 3h 4s 5c")
    )


def test_equity_aces_vs_random():
    result = equity(
        parse_cards("As Ah"),
        [],
        [OpponentRange()],
        iterations=4000,
        time_budget=5,
        rng=random.Random(1),
    )
    assert 0.82 < result.equity < 0.88


def test_chip_breakdown():
    assert breakdown(185, [5, 10, 20, 50, 100]) == [
        (100, 1),
        (50, 1),
        (20, 1),
        (10, 1),
        (5, 1),
    ]


def make_table(n=3, stack=1000):
    table = Table(ai_stack=stack)
    for i in range(1, n):
        table.add_player(f"P{i}", stack)
    return table


def test_three_handed_blinds_and_order():
    table = make_table(3)
    table.start_hand()
    assert table.button == 0 and table.sb_pid == 1 and table.bb_pid == 2
    table.set_ai_hole(parse_cards("As Kd"))
    assert table.to_act == 0
    table.act(Act.CALL)
    table.act(Act.CALL)
    assert table.to_act == 2  # BB option
    table.act(Act.CHECK)
    assert table.phase == Phase.BOARD
    table.deal_board(parse_cards("2c 7d 9h"))
    assert table.to_act == 1


def test_heads_up_button_is_small_blind():
    table = make_table(2)
    table.start_hand()
    assert table.sb_pid == table.button == 0
    table.set_ai_hole(parse_cards("As Kd"))
    assert table.to_act == 0
    table.act(Act.CALL)
    table.act(Act.CHECK)
    table.deal_board(parse_cards("2c 7d 9h"))
    assert table.to_act == 1


def test_fold_out_awards_pot():
    table = make_table(3)
    table.start_hand()
    table.set_ai_hole(parse_cards("As Kd"))
    table.act(Act.RAISE, raise_to=30)
    table.act(Act.FOLD)
    table.act(Act.FOLD)
    assert table.phase == Phase.HAND_OVER
    assert table.ai.stack == 1015


def test_short_all_in_does_not_reopen():
    table = Table(ai_stack=1000)
    table.add_player("A", 1000)
    table.add_player("B", 45)
    table.start_hand()  # button AI, SB A, BB B
    table.set_ai_hole(parse_cards("As Kd"))
    table.act(Act.RAISE, raise_to=30)
    table.act(Act.CALL)
    table.act(Act.ALL_IN)  # B to 45: raise of 15 < min raise 20
    assert table.to_act == 0
    assert not table.legal().can_raise
    table.act(Act.CALL)
    assert table.legal().can_raise is False
    table.act(Act.CALL)
    assert table.phase == Phase.BOARD


def test_side_pots_and_showdown():
    table = Table(ai_stack=1000)
    table.add_player("A", 100)
    table.add_player("B", 1000)
    table.start_hand()
    table.set_ai_hole(parse_cards("As Ad"))
    table.act(Act.RAISE, raise_to=300)
    table.act(Act.ALL_IN)
    table.act(Act.CALL)
    for cards in ("2c 7d 9h", "Jc", "3s"):
        table.deal_board(parse_cards(cards))
        if table.phase == Phase.BETTING:
            table.act(Act.CHECK)
            table.act(Act.CHECK)
    assert table.phase == Phase.SHOWDOWN
    pots = table.pots()
    assert [p.amount for p in pots] == [300, 400]
    results = table.showdown({1: parse_cards("Kc Kd"), 2: parse_cards("Qc Qd")})
    assert table.ai.stack == 1000 - 300 + 700
    assert results[0].winners == [0]


def test_split_pot_odd_chips():
    table = Table(ai_stack=1000)
    table.add_player("A", 1000)
    table.add_player("B", 1000)
    table.start_hand()
    table.set_ai_hole(parse_cards("2s 3s"))
    table.act(Act.CALL)
    table.act(Act.CALL)
    table.act(Act.CHECK)
    table.deal_board(parse_cards("Ac Kd Qh"))
    for _ in range(3):
        table.act(Act.CHECK)
    table.deal_board(parse_cards("Jc"))
    for _ in range(3):
        table.act(Act.CHECK)
    table.deal_board(parse_cards("10d"))
    for _ in range(3):
        table.act(Act.CHECK)
    table.showdown({1: parse_cards("4c 5c"), 2: parse_cards("6c 7c")})
    assert sum(p.stack for p in table.players) == 3000
    assert {p.stack for p in table.players} <= {1000, 995, 1005}


def test_remove_player_on_turn_moves_action():
    table = make_table(4)
    table.start_hand()  # button 0, SB 1, BB 2, UTG 3
    table.set_ai_hole(parse_cards("As Kd"))
    assert table.to_act == 3
    table.remove_player(3)
    assert table.to_act == 0
    table.act(Act.FOLD)
    table.act(Act.FOLD)
    assert table.phase == Phase.HAND_OVER
    assert len(table.players) == 3


def test_button_rotates():
    table = make_table(3)
    buttons = []
    for _ in range(3):
        table.start_hand()
        buttons.append(table.button)
        table.set_ai_hole(parse_cards("As Kd"))
        while table.phase == Phase.BETTING:
            table.act(Act.FOLD)
    assert buttons == [0, 1, 2]


def situation(hole, board, to_call, pot, opponents=1, current_bet=None):
    current_bet = to_call if current_bet is None else current_bet
    return Situation(
        hole=parse_cards(hole),
        board=parse_cards(board),
        street=Street.FLOP,
        pot=pot,
        to_call=to_call,
        current_bet=current_bet,
        street_bet=0,
        min_raise_to=max(10, current_bet * 2),
        max_raise_to=1000,
        can_raise=True,
        big_blind=10,
        chip_unit=5,
        opponents=[
            OpponentView(
                i, f"P{i}", preflop="call", aggressive_this_street=bool(to_call)
            )
            for i in range(1, opponents + 1)
        ],
    )


def test_dud_hand_folds_to_a_bet():
    for mood in Mood:
        decision = decide(
            situation("5c 7d", "Ah Ks 3c", to_call=60, pot=120),
            mood,
            rng=random.Random(2),
            time_budget=2,
        )
        assert decision.action == Act.FOLD, mood


def test_dud_hand_never_value_bets():
    decision = decide(
        situation("5c 7d", "Ah Ks 3c", to_call=0, pot=60, opponents=3),
        Mood.CONSERVATIVE,
        rng=random.Random(2),
        time_budget=2,
    )
    assert decision.action == Act.CHECK


def test_nuts_raise():
    decision = decide(
        situation("Ah Ad", "As Ac Kd", to_call=40, pot=100),
        Mood.NEUTRAL,
        rng=random.Random(3),
        time_budget=2,
    )
    assert decision.action in (Act.RAISE, Act.ALL_IN)
    assert decision.raise_to % 5 == 0


def test_situation_from_live_table():
    table = make_table(3)
    table.start_hand()
    table.set_ai_hole(parse_cards("As Ad"))
    s = situation_from_table(table, {1: (0.8, 1.0)})
    assert s.to_call == 10 and s.pot == 15
    decision = decide(s, Mood.NEUTRAL, rng=random.Random(4), time_budget=1)
    assert decision.action == Act.RAISE and decision.raise_to == 30
    table.act(decision.action, decision.raise_to)
