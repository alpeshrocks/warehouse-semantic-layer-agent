"""Look for test material in what the builder was shown.

The recorded prompts are compared with the questions, the reference SQL and the hand-made
views in runs of words. Definitions the company gave the builder on purpose are allowed.
"""

import re
from collections.abc import Iterable

WINDOW = 5


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_]+", text.casefold())


def runs(text: str, size: int = WINDOW) -> set[tuple[str, ...]]:
    found = words(text)
    return {tuple(found[i : i + size]) for i in range(len(found) - size + 1)}


def leaks(shown: Iterable[str], secrets: Iterable[str], allowed: Iterable[str] = ()) -> set[str]:
    """Five-word runs of a secret that occur in a prompt and were not given on purpose."""
    seen = set().union(*(runs(text) for text in shown))
    fine = set().union(*(runs(text) for text in allowed))
    secret = set().union(*(runs(text) for text in secrets))
    return {" ".join(run) for run in (seen & secret) - fine}
