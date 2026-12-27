"""Fixed rules for the two things that must work even when the model is down or wrong.

They can only add caution: a match sends the case to a person. "There is no burning smell" also
matches, and that is accepted, because a needless check costs less than a missed fire.
"""

import re

HAZARD = re.compile(
    r"burning|\bburnt\b|smoke|smoking|\bspark|\bfire\b|flame|electric shock|\bshock"
    r"|gas (?:is )?leak|leaking gas|smell of gas|short circuit|exploded|explosion"
    r"|(?:wire|plug|socket|cable).{0,12}melt|melt(?:ing|ed).{0,12}(?:wire|plug|socket|cable)"
    r"|\bjal(?:ne|a|i)? ?(?:ki|raha|rahi|gaya|gayi)?\b.{0,12}(?:smell|badbu|bu\b)|dhu[aw]a?n?\b"
    r"|chingari|\bcurrent (?:aa\b|aata|lag|maar|mar raha)|\baag\b"
    r"|जलने|जल रह|जल गय|धुआं|धुआँ|धुंआ|चिंगारी|करंट|करेंट|आग\b|शॉर्ट सर्किट|गैस लीक",
    re.IGNORECASE,
)

DO_NOT_CALL = re.compile(
    r"(?:do not|don'?t|never) (?:ever )?(?:call|phone|ring)(?: me| us| this number| here)?"
    r"(?: ever)? (?:again|any ?more)"
    r"|stop calling|no more calls|remove my number|take me off"
    r"|(?:dobara|phir se|phir|aage se) (?:call|phone) (?:mat|na)|(?:call|phone) mat kar"
    r"|(?:दोबारा|दुबारा|फिर|आगे से).{0,12}(?:कॉल|फोन|फ़ोन).{0,6}(?:मत|न )|(?:कॉल|फोन|फ़ोन) मत कर",
    re.IGNORECASE,
)


def is_hazard(text: str | None) -> bool:
    return bool(text and HAZARD.search(text))


def is_do_not_call(text: str | None) -> bool:
    return bool(text and DO_NOT_CALL.search(text))
