"""Pure bot logic: command parsing, search queries and replies (stdlib only, unit-tested)."""
import html
import math
import re
from typing import Mapping, Sequence

from kvak_common.digest import build_digest

WELCOME = ("🐸 Ква! Вы подписаны на рассылку новых IT-вакансий.\n\n"
           "Присылаю вакансии на Кипре и удалённые, на которые можно выйти с Кипра. "
           "Рассылка приходит после каждого сканирования, если появилось что-то новое.\n\n"
           "Искать среди открытых вакансий: просто напишите, что ищете, например <code>python</code> "
           "или <code>senior frontend</code>.\n"
           "/stop — отписаться")
ALREADY = "Вы уже подписаны. /stop — отписаться."
STOPPED = "Вы отписались от рассылки. /start — подписаться снова."
NOT_SUBSCRIBED = "Вы не подписаны. /start — подписаться."
HELP = ("🐸 Kvak присылает новые IT-вакансии компаний на Кипре: офис на Кипре или удалёнка.\n\n"
        "Поиск: напишите, что ищете, например <code>python</code>, <code>devops limassol</code>, "
        "<code>wargaming</code>. В группе: <code>/search python</code>.\n\n"
        "/start — подписаться на рассылку\n/stop — отписаться\n/status — статус подписки\n"
        "/search — поиск по открытым вакансиям")
SEARCH_USAGE = "Напишите, что искать: <code>/search python</code>"
SEARCH_TOO_SHORT = "Слишком короткий запрос: нужно хотя бы одно слово из двух букв."

SEARCH_LIMIT = 15
MAX_WORDS = 5


def parse_command(text: str | None, bot_username: str | None) -> str | None:
    """'/start', '/Start@KvakBot payload' -> 'start'. None for plain text or a command addressed to another bot."""
    if not text or not text.startswith("/"):
        return None
    head = text.split(maxsplit=1)[0][1:]
    name, _, target = head.partition("@")
    if target and (not bot_username or target.lower() != bot_username.lower()):
        return None
    return name.lower() or None


def command_args(text: str) -> str:
    """'/search senior python' -> 'senior python'."""
    parts = text.split(maxsplit=1)
    return parts[1] if len(parts) > 1 else ""


def parse_query(text: str) -> list[str]:
    """Search words: lowercase, letters/digits plus the symbols of names like c++, c#, .net, node.js; at least 2 chars."""
    words = []
    for w in re.findall(r"[\w+#.\-]+", text.lower()):
        w = w.strip(".-")
        if len(w) >= 2 and w not in words:
            words.append(w)
    return words[:MAX_WORDS]


def like_pattern(word: str) -> str:
    """ILIKE pattern that matches the word literally (user input must not inject % or _)."""
    return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def rank_results(rows: list[dict]) -> list[dict]:
    """Sort search results. rows[i]["hits"][w] says whether word w is in the title/company/department/location
    (otherwise it was found only in the description). A word counts more the rarer it is among the results,
    so for "senior python" a Python Developer beats a Senior Analyst with Python in the description.
    Ties: newer first."""
    if not rows:
        return rows
    n = len(rows)
    df = [sum(1 for r in rows if r["hits"][w]) for w in range(len(rows[0]["hits"]))]
    weights = [math.log((n + 1) / (d + 1)) + 1 for d in df]

    def score(r: dict) -> float:
        return sum(wt for wt, hit in zip(weights, r["hits"]) if hit)

    return sorted(rows, key=lambda r: (score(r), r.get("first_seen_at") or 0), reverse=True)


def format_results(query: str, rows: Sequence[Mapping], total: int) -> list[str]:
    q = html.escape(query.strip())
    if not rows:
        return [f"По запросу «{q}» ничего не нашлось среди открытых вакансий на Кипре и удалёнки. "
                "Попробуйте другое слово или английское название, например <code>backend</code>."]
    header = f"🔎 «{query.strip()}»: {total} " + _plural(total, "вакансия", "вакансии", "вакансий")
    messages = build_digest(rows, header)
    if total > len(rows):
        messages[-1] += f"\n\nПоказаны {len(rows)} самых подходящих. Уточните запрос, чтобы увидеть остальные."
    return messages


def _plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many
