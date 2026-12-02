"""Pure diff between what is stored and what the ATS returned now (stdlib only).

The worker decides *what happened*; this module contains no I/O, so it is fully unit-testable.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional, Sequence

from .models import ExistingVacancy, Vacancy


@dataclass(frozen=True)
class Change:
    existing: ExistingVacancy
    fetched: Vacancy
    content_changed: bool


@dataclass
class ReconcileResult:
    new: list[Vacancy] = field(default_factory=list)
    changed: list[Change] = field(default_factory=list)       # was open, content differs
    reopened: list[Change] = field(default_factory=list)      # was closed, seen again
    unchanged: list[Change] = field(default_factory=list)
    missed: list[ExistingVacancy] = field(default_factory=list)    # absent, not closed yet
    to_close: list[ExistingVacancy] = field(default_factory=list)  # absent long enough

    @property
    def fetched_count(self) -> int:
        return len(self.new) + len(self.changed) + len(self.reopened) + len(self.unchanged)


def reconcile(existing: Iterable[ExistingVacancy], fetched: Sequence[Vacancy],
              miss_threshold: int = 2) -> ReconcileResult:
    """Compare stored vacancies with a fresh, *complete and successful* ATS response."""
    seen: dict[str, Vacancy] = {}
    for v in fetched:                       # ATS may return duplicates: keep the first
        seen.setdefault(v.external_id, v)
    known = {e.external_id: e for e in existing}

    res = ReconcileResult()
    for ext_id, v in seen.items():
        e = known.get(ext_id)
        if e is None:
            res.new.append(v)
            continue
        content_changed = e.content_hash != v.content_hash()
        if e.closed:
            res.reopened.append(Change(e, v, content_changed))
        elif content_changed:
            res.changed.append(Change(e, v, True))
        else:
            res.unchanged.append(Change(e, v, False))

    for ext_id, e in known.items():
        if ext_id in seen or e.closed:
            continue
        if e.missed_runs + 1 >= miss_threshold:
            res.to_close.append(e)
        else:
            res.missed.append(e)
    return res


def suspicious_reason(fetched_count: int, last_count: int, streak: int = 0, *,
                      drop_ratio: float = 0.5, min_baseline: int = 4,
                      max_streak: int = 2) -> Optional[str]:
    """Detect responses that look like a broken parser/ATS outage, not a real change.

    Returns a reason string if the result must NOT be applied, otherwise None.
    A result that stays 'suspicious' for `max_streak` runs in a row is accepted
    (the company may really have closed most of its vacancies).
    """
    if streak >= max_streak:
        return None
    if fetched_count == 0 and last_count > 0:
        return f"empty response (previous run: {last_count})"
    if last_count >= min_baseline and fetched_count < last_count * (1 - drop_ratio):
        return f"drop from {last_count} to {fetched_count}"
    return None
