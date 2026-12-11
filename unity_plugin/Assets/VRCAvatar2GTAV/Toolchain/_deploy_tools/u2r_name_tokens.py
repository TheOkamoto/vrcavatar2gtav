"""Finding a word inside Unity names (materials, meshes, bones) without its false friends.

Names have no reliable word breaks (`hairpin`, `Earring`, `kemomimi`), so words are searched as substrings; this table
removes the longer words that contain one by accident: `pin` is not in Pink, `ear` not in Swimwear, `brow` not in Brown.
"""

from __future__ import annotations

import re
from typing import Iterable

FALSE_FRIENDS = {
    "bang": ("bangle",),
    "bob": ("bobbin",),
    "bra": ("braid", "brace"),
    "brow": ("brown",),
    "ear": ("wear", "gear", "rear", "tear", "heart", "near", "pearl", "year", "clear", "search"),
    "eye": ("eyelet",),
    "hat": ("that", "what", "chat"),
    "lash": ("flash", "splash", "slash"),
    "pin": ("pink",),
    "ring": ("string", "spring"),
    "shin": ("shinano", "shiny", "shine", "shirt"),
    "top": ("stop",),
}
# these also hide inside a word (underwear, drawstring); the others only count where a word starts, so that
# `BunnyEar` is not `year` and `DogEars` is not `gear`
ANYWHERE = frozenset(("wear", "string", "spring"))


def _words(name: str) -> str:
    """`BunnyEarL_0` -> ` bunny ear l 0 ` (a leading space marks where each word starts)."""
    split = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", str(name or ""))
    return "".join(f" {part}" for part in re.split(r"[\W_]+", split.lower()) if part)


def has_token(name: str, tokens: Iterable[str]) -> bool:
    """True when one of `tokens` is in `name` (case ignored) outside the words that merely contain its letters.

    A token that itself spans a break (`_l`, `un_hat`) is looked up in the name as written.
    """
    low = str(name or "").lower()
    for token in tokens:
        if token not in low:
            continue
        friends = FALSE_FRIENDS.get(token)
        if not friends:
            return True
        text = _words(name)
        for friend in friends:
            text = text.replace(friend if friend in ANYWHERE else f" {friend}", " ")
        if token in text:
            return True
    return False
