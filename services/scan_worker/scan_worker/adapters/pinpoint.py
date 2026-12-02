from __future__ import annotations

from typing import Any

from kvak_common.models import Company, Vacancy
from kvak_common.text import html_to_text

from .base import AdapterError, BaseAdapter, guess_work_mode, host_from_token

_MODES = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite", "on_site": "onsite", "office": "onsite"}
# sections of a posting that make up the description, in page order (benefits are company boilerplate: skipped)
_SECTIONS = (("description", None), ("key_responsibilities", "key_responsibilities_header"),
             ("skills_knowledge_expertise", "skills_knowledge_expertise_header"))


def _location(loc: Any) -> str | None:
    """{"city": "Limassol", "name": "Cyprus", ...} -> "Limassol, Cyprus" ("name" is the country or a free label)."""
    if not isinstance(loc, dict):
        return None
    parts = []
    for key in ("city", "name"):
        v = (loc.get(key) or "").strip()
        if v and v.lower() not in (p.lower() for p in parts):
            parts.append(v)
    return ", ".join(parts) or None


class PinpointAdapter(BaseAdapter):
    """https://{company}.pinpointhq.com/postings.json   (board_token: subdomain or custom career domain)

    One request returns every open posting with its full text; there is no publication date.
    """

    ats_type = "pinpoint"

    def candidate_urls(self, company: Company) -> list[str]:
        host = host_from_token(company.board_token, "pinpointhq.com")
        return [f"https://{host}/postings.json"]

    def parse(self, payload: Any) -> list[Vacancy]:
        postings = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(postings, list):
            raise AdapterError("unexpected Pinpoint payload: no 'data' list")
        result = []
        for p in postings:
            title = (p.get("title") or "").strip()
            url = p.get("url")
            if not title or p.get("id") is None or not url:
                continue
            location = _location(p.get("location"))
            mode = _MODES.get((p.get("workplace_type") or "").lower()) or guess_work_mode(location, title)
            job = p.get("job") if isinstance(p.get("job"), dict) else {}
            department = (job.get("department") or {}).get("name") if isinstance(job.get("department"), dict) else None
            parts = []
            for field, header_field in _SECTIONS:
                text = html_to_text(p.get(field))
                if text:
                    header = (p.get(header_field) or "").strip() if header_field else ""
                    parts.append(f"{header}\n{text}" if header else text)
            result.append(Vacancy(
                external_id=str(p["id"]), title=title, url=url, location=location, work_mode=mode,
                department=department or None, description="\n\n".join(parts) or None, posted_at=None,
            ))
        return result
