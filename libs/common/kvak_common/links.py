"""Tracked vacancy links (stdlib only): https://kvak.me/j/<vacancy id>?u=<url>&s=<signature>.

CloudFront sends /j/* to a small Lambda (infra/lambda/redirect.py) that checks the signature, adds a click to a
per-day counter and redirects to the vacancy. The HMAC signature (secret: SSM /kvak/prod/LINK_SECRET) makes sure the
domain cannot be used as an open redirect. Without a secret the original URL is used, so nothing breaks locally.
"""
import base64
import hashlib
import hmac
from typing import Optional
from urllib.parse import urlencode

DEFAULT_BASE = "https://kvak.me"


def sign(secret: str, vacancy_id: int, url: str) -> str:
    """Must match infra/lambda/redirect.py."""
    digest = hmac.new(secret.encode(), f"{vacancy_id}\n{url}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest)[:22].decode()


def tracked_url(vacancy_id: Optional[int], url: str, secret: Optional[str], base: str = DEFAULT_BASE) -> str:
    if not secret or not vacancy_id or not url.startswith(("https://", "http://")):
        return url
    return f"{base.rstrip('/')}/j/{vacancy_id}?" + urlencode({"u": url, "s": sign(secret, vacancy_id, url)})


def add_links(rows: list[dict], secret: Optional[str], base: str = DEFAULT_BASE) -> list[dict]:
    """Sets row["link"] (used by digest.format_line) from row["vacancy_id"] and row["url"]."""
    for r in rows:
        r["link"] = tracked_url(r.get("vacancy_id"), r["url"], secret, base)
    return rows
