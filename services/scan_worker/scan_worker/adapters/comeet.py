from __future__ import annotations

import re
from typing import Any

from kvak_common.models import Company, Vacancy
from kvak_common.text import html_to_text

from .base import (AdapterError, BaseAdapter, PermanentAdapterError, check_status, guess_work_mode, parse_dt,
                   response_json)

API = "https://www.comeet.co/careers-api/2.0/company/{uid}/positions?token={token}&details=true"
_TOKEN = re.compile(r"^(?P<uid>[0-9A-Fa-f]{2}\.[0-9A-Fa-f]{3})_(?P<token>[0-9A-Fa-f]{16,64})$")
_MODES = {"remote": "remote", "hybrid": "hybrid", "on-site": "onsite", "onsite": "onsite"}


class ComeetAdapter(BaseAdapter):
    """https://www.comeet.co/careers-api/2.0/company/{uid}/positions?token={token}&details=true

    board_token is "<company uid>_<token>", e.g. "A1.00F_1AF6BCA1AF27A1A35E86B6BC50D0". Both are public:
    every career site that embeds Comeet ships them to the browser (look for comeet_uid / comeet_token,
    COMEET.init({"company-uid": ..., token: ...}) or a careers-api URL in the page or its scripts).
    details=true returns the description sections in the same request, so one request per scan.
    A wrong uid or token answers 400, which is permanent.
    """

    ats_type = "comeet"

    @staticmethod
    def split_token(token: Any) -> tuple[str, str]:
        m = _TOKEN.match(token) if isinstance(token, str) else None
        if not m:
            raise PermanentAdapterError(f"invalid Comeet board token {token!r}: expected '<uid>_<token>', "
                                        "e.g. 'A1.00F_1AF6BCA1AF27A1A35E86B6BC50D0'")
        return m["uid"].upper(), m["token"].upper()

    def candidate_urls(self, company: Company) -> list[str]:
        uid, token = self.split_token(company.board_token)
        return [API.format(uid=uid, token=token)]

    async def fetch(self, client, company: Company) -> list[Vacancy]:
        url = self.candidate_urls(company)[0]
        resp = await client.get(url)
        if resp.status_code == 400:
            raise PermanentAdapterError("Comeet answered 400: wrong company uid or token")
        check_status(resp, url)
        return self.parse(response_json(resp, url))

    def parse(self, payload: Any) -> list[Vacancy]:
        if not isinstance(payload, list):
            raise AdapterError("unexpected Comeet payload: not a list of positions")
        result = []
        for p in payload:
            if not isinstance(p, dict) or p.get("is_internal"):
                continue
            uid, title = str(p.get("uid") or ""), (p.get("name") or "").strip()
            url = p.get("url_active_page") or p.get("url_detected_page") or p.get("url_comeet_hosted_page")
            if not uid or not title or not url:
                continue
            loc = p.get("location") if isinstance(p.get("location"), dict) else {}
            location = (loc.get("name") or "").strip() or ", ".join(
                x for x in (loc.get("city"), loc.get("country")) if x) or None
            mode = _MODES.get(str(p.get("workplace_type") or "").lower())
            if mode is None:
                mode = "remote" if loc.get("is_remote") else guess_work_mode(location, title)
            parts = []
            for section in p.get("details") or []:
                text = html_to_text((section or {}).get("value"))
                if text:
                    parts.append(f"{section.get('name')}\n{text}" if section.get("name") else text)
            result.append(Vacancy(
                external_id=uid, title=title, url=url, location=location, work_mode=mode,
                department=(p.get("department") or "").strip() or None,
                description="\n\n".join(parts) or None,
                posted_at=parse_dt(p.get("time_updated")),
            ))
        return result
