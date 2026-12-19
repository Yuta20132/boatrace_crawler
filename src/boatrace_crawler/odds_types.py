from typing import Literal

Bet = Literal[
    "trifecta", "trio", "exacta", "quinella", "quinella_place", "win", "place"
]
PAGES: dict[str, tuple[Bet, ...]] = {
    "odds3t": ("trifecta",),
    "odds3f": ("trio",),
    "odds2tf": ("exacta", "quinella"),
    "oddsk": ("quinella_place",),
    "oddstf": ("win", "place"),
}
