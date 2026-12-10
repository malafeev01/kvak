"""Telegram digest formatting (stdlib only)."""
import html
import re
from typing import Iterable, Mapping

TELEGRAM_LIMIT = 4096


SHOWN_PLACES = 2
_CYPRUS = re.compile(r"cyprus|limassol|nicosia|larnaca|paphos|famagusta", re.I)


def short_location(location: str) -> str:
    """A long ';'-list (a remote job open in 15 countries) is cut to the first places, Cyprus ones first:
    'United Kingdom; Brazil; Ireland; Cyprus' -> 'Cyprus, United Kingdom +2'."""
    parts = [p.strip() for p in location.split(";") if p.strip()]
    if len(parts) <= SHOWN_PLACES + 1:
        return location
    ordered = [p for p in parts if _CYPRUS.search(p)] + [p for p in parts if not _CYPRUS.search(p)]
    return f"{', '.join(ordered[:SHOWN_PLACES])} +{len(parts) - SHOWN_PLACES}"


def format_line(row: Mapping) -> str:
    line = (f'• <b>{html.escape(row["company"])}</b>: '
            f'<a href="{html.escape(row.get("link") or row["url"], quote=True)}">{html.escape(row["title"])}</a>')
    if row.get("location"):
        line += f' ({html.escape(short_location(row["location"]))})'
    if row.get("work_mode"):
        line += f' [{html.escape(row["work_mode"])}]'
    return line


def build_digest(rows: Iterable[Mapping], header: str, max_len: int = 3800) -> list[str]:
    """Split vacancies into messages that fit the Telegram limit (never cutting a line)."""
    messages: list[str] = []
    chunk = html.escape(header)
    for row in rows:
        line = format_line(row)
        if len(chunk) + len(line) + 1 > max_len:
            messages.append(chunk)
            chunk = ""
        chunk = f"{chunk}\n{line}" if chunk else line
    if chunk:
        messages.append(chunk)
    return messages
