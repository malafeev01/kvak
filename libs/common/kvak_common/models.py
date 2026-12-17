"""Domain models shared by all services (stdlib only)."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

SUPPORTED_ATS = ("greenhouse", "lever", "ashby", "workable", "recruitee",
                 "teamtailor", "bamboohr", "smartrecruiters", "comeet", "pinpoint", "rippling", "hibob", "zohorecruit", "custom")
ATS_REGIONS = ("global", "eu")
WORK_MODES = ("remote", "hybrid", "onsite")

_WS = re.compile(r"\s+")


def normalize_ws(text: Optional[str]) -> str:
    return _WS.sub(" ", text or "").strip()


@dataclass(frozen=True)
class Company:
    id: int
    name: str
    ats_type: str
    ats_region: str
    board_token: str


@dataclass(frozen=True)
class Vacancy:
    """Normalized vacancy, the output of every ATS adapter."""

    external_id: str
    title: str
    url: str
    location: Optional[str] = None
    work_mode: Optional[str] = None
    department: Optional[str] = None
    description: Optional[str] = None
    posted_at: Optional[datetime] = None  # intentionally not part of the content hash

    def content_hash(self) -> str:
        """Hash of everything that makes a new *version* of a vacancy.

        Whitespace is normalised so cosmetic re-formatting does not create versions.
        """
        parts = [self.title, self.location, self.work_mode, self.department, self.description]
        raw = "\x1f".join(normalize_ws(p) for p in parts)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ExistingVacancy:
    """What we already know about a vacancy (row from the database)."""

    id: int
    external_id: str
    content_hash: str
    closed: bool
    missed_runs: int
