"""DRAFT of ADR-0013: how one trade says what it needs from another.

A proposal to try out, not part of the SDK. The rules are in
``website/docs/decisions/0013-needs.md``, the kinds and units in ``kinds.json``.
"""

import json
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

KINDS = json.loads((Path(__file__).parent / "kinds.json").read_text())


class Need(BaseModel):
    """Mirrors ``need.schema.json``. Fields that are not declared are dropped."""

    model_config = ConfigDict(frozen=True, strict=True)

    trade: str = Field(min_length=1)
    kind: str = Field(pattern=r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
    amount: int | float = Field(allow_inf_nan=False)
    unit: str = Field(min_length=1)
    location: str | None = Field(None, min_length=1, max_length=80)


class NeedsError(ValueError):
    """An answer that cannot be used, or a need that cannot be priced."""


def read_needs(data: dict[str, Any], field: str = "needs", own: Iterable[str] = ()) -> list[Need]:
    """The needs in a question or an answer. ``own`` lists the ``x-`` kinds you agreed on."""
    if field not in data:
        raise NeedsError(f"it does not say {field!r}, so nobody knows whether there are any")
    needs = [Need.model_validate(n) for n in data[field]]
    for need in needs:
        if need.kind in KINDS:
            unit = KINDS[need.kind]["unit"]
            if need.unit != unit:
                raise NeedsError(f"{need.kind} is measured in {unit}, not {need.unit}")
        elif need.kind not in own:
            raise NeedsError(f"unknown kind {need.kind!r}")
    return needs


def add_up(needs: Iterable[Need], kind: str) -> dict[str | None, float]:
    """The total of one kind for each location. Never look at one need alone."""
    totals: dict[str | None, float] = {}
    for need in needs:
        if need.kind == kind:
            totals[need.location] = totals.get(need.location, 0) + need.amount
    return totals


def dump(needs: Iterable[Need]) -> list[dict[str, Any]]:
    return [need.model_dump(exclude_none=True) for need in needs]


def check_answer(
    question: dict[str, Any], answer: dict[str, Any], own: Iterable[str] = ()
) -> list[Need]:
    """What the answer needs from others. Raises when its price cannot be trusted.

    The price has to include every need it was sent, and nothing else.
    """
    asked = Counter(read_needs(question, own=own))
    included = Counter(read_needs(answer, "needsIncluded", own=own))
    if asked != included:
        left_out = ", ".join(n.kind for n in asked - included)
        extra = ", ".join(n.kind for n in included - asked)
        raise NeedsError(
            "its price does not match the question:"
            + (f" left out {left_out}" if left_out else "")
            + (f" added {extra}" if extra else "")
        )
    return read_needs(answer, own=own)


def pass_on(
    answers: Iterable[dict[str, Any]],
    who: Callable[[Need], str] = lambda need: need.trade,
    own: Iterable[str] = (),
) -> dict[str, list[dict[str, Any]]]:
    """Sort everybody's needs by the trade that has to price them.

    ``who`` is the contractor's decision and may differ from ``need.trade``.
    Only the declared fields go on, in a fixed order, so the same needs always
    make the same question.
    """
    found: dict[str, list[Need]] = {}
    for answer in answers:
        for need in read_needs(answer, own=own):
            trade = who(need)
            found.setdefault(trade, []).append(need.model_copy(update={"trade": trade}))
    return {
        trade: dump(sorted(needs, key=lambda n: (n.kind, n.location or "", n.amount)))
        for trade, needs in found.items()
    }
