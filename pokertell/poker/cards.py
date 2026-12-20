"""Card encoding: a card is an int ``rank * 4 + suit`` (rank 0 = deuce, 12 = ace)."""

RANKS = "23456789TJQKA"
SUITS = "cdhs"
SUIT_SYMBOLS = {"c": "♣", "d": "♦", "h": "♥", "s": "♠"}
DECK = tuple(range(52))


def parse_card(text: str) -> int:
    text = text.strip()
    if text[:2] == "10":
        text = "T" + text[2:]
    if len(text) != 2:
        raise ValueError(f"Invalid card: {text!r}")
    rank, suit = text[0].upper(), text[1].lower()
    if rank not in RANKS or suit not in SUITS:
        raise ValueError(f"Invalid card: {text!r}")
    return RANKS.index(rank) * 4 + SUITS.index(suit)


def parse_cards(text_or_list) -> list[int]:
    items = text_or_list.split() if isinstance(text_or_list, str) else text_or_list
    cards = [item if isinstance(item, int) else parse_card(item) for item in items]
    if len(set(cards)) != len(cards):
        raise ValueError("Duplicate card")
    return cards


def card_str(card: int) -> str:
    return RANKS[card >> 2] + SUITS[card & 3]


def card_pretty(card: int) -> str:
    rank = RANKS[card >> 2]
    return ("10" if rank == "T" else rank) + SUIT_SYMBOLS[SUITS[card & 3]]


def is_red(card: int) -> bool:
    return SUITS[card & 3] in "dh"
