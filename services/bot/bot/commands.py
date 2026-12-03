"""Pure bot logic: command parsing, search queries and replies (stdlib only, unit-tested)."""
import html
import math
import re
from typing import Mapping, Sequence

from kvak_common.digest import build_digest

_USAGE_RU = ("<b>Как пользоваться</b>\n"
             "🔔 <b>Рассылка.</b> После каждого сканирования (примерно раз в полчаса) присылаю новые вакансии, "
             "если они появились. Только вакансии с офисом на Кипре и удалёнка, на которую можно выйти с Кипра.\n"
             "🔎 <b>Поиск.</b> Напишите мне, что ищете, и я покажу подходящие открытые вакансии: "
             "<code>python</code>, <code>senior frontend</code>, <code>devops limassol</code>, <code>c++</code>. "
             "Ищите по-английски: вакансии почти все на английском. В группе: <code>/search python</code>.\n"
             "🏢 <b>Компании.</b> /companies покажет, за какими компаниями я слежу и сколько у них открыто "
             "подходящих вакансий.\n\n"
             "<b>Команды</b>\n"
             "/search — поиск по вакансиям\n"
             "/companies — список компаний\n"
             "/status — статус подписки\n"
             "/stop — отписаться от рассылки\n"
             "/help — эта справка")
_USAGE_EN = ("<b>How to use</b>\n"
             "🔔 <b>Digest.</b> After every scan (about every 30 minutes) I send the new jobs, if there are any. "
             "Only jobs with an office in Cyprus and remote roles you can take from Cyprus.\n"
             "🔎 <b>Search.</b> Tell me what you are looking for and I will show matching open jobs: "
             "<code>python</code>, <code>senior frontend</code>, <code>devops limassol</code>, <code>c++</code>. "
             "In a group: <code>/search python</code>.\n"
             "🏢 <b>Companies.</b> /companies shows which companies I watch and how many matching jobs they have "
             "open.\n\n"
             "<b>Commands</b>\n"
             "/search — search jobs\n"
             "/companies — the companies I watch\n"
             "/status — subscription status\n"
             "/stop — unsubscribe from the digest\n"
             "/help — this help")

TEXTS = {
    "ru": {
        "welcome": "🐸 Ква! Вы подписаны на рассылку новых IT-вакансий на Кипре.\n\n" + _USAGE_RU,
        "help": "🐸 Kvak следит за вакансиями IT-компаний на Кипре.\n\n" + _USAGE_RU + "\n/start — подписаться на рассылку",
        "already": "Вы уже подписаны. /stop — отписаться, /help — как пользоваться.",
        "stopped": "Вы отписались от рассылки. Поиск и /companies продолжают работать. /start — подписаться снова.",
        "not_subscribed": "Вы не подписаны. /start — подписаться.",
        "search_usage": "Напишите, что искать: <code>/search python</code>",
        "search_too_short": "Слишком короткий запрос: нужно хотя бы одно слово из двух букв.",
    },
    "en": {
        "welcome": "🐸 Ribbit! You are subscribed to new IT jobs in Cyprus.\n\n" + _USAGE_EN,
        "help": "🐸 Kvak watches the jobs of IT companies in Cyprus.\n\n" + _USAGE_EN + "\n/start — subscribe to the digest",
        "already": "You are already subscribed. /stop to unsubscribe, /help for how to use the bot.",
        "stopped": "You have unsubscribed from the digest. Search and /companies still work. /start to subscribe again.",
        "not_subscribed": "You are not subscribed. /start to subscribe.",
        "search_usage": "Tell me what to search for: <code>/search python</code>",
        "search_too_short": "The query is too short: it needs at least one word of two or more letters.",
    },
}
# the bot's command menu; Telegram shows the list that matches the app language (default: English)
COMMANDS = {
    "en": [("start", "Subscribe to new jobs"), ("stop", "Unsubscribe"), ("search", "Search open jobs"),
           ("companies", "Companies I watch"), ("status", "Subscription status"), ("help", "How to use")],
    "ru": [("start", "Подписаться на новые вакансии"), ("stop", "Отписаться"), ("search", "Поиск по открытым вакансиям"),
           ("companies", "За какими компаниями слежу"), ("status", "Статус подписки"), ("help", "Как пользоваться")],
}

# Russian names kept for existing imports
WELCOME, HELP, ALREADY, STOPPED, NOT_SUBSCRIBED, SEARCH_USAGE, SEARCH_TOO_SHORT = (
    TEXTS["ru"][k] for k in ("welcome", "help", "already", "stopped", "not_subscribed", "search_usage",
                             "search_too_short"))


def text(lang: str, key: str) -> str:
    return TEXTS.get(lang, TEXTS["en"])[key]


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


def format_companies(rows: Sequence[Mapping], max_len: int = 3800, lang: str = "ru") -> list[str]:
    """rows: name, careers_url, open_count (relevant open vacancies). One line per company, split at the limit."""
    total = sum(r["open_count"] for r in rows)
    if lang == "ru":
        header = (f"🏢 Слежу за {len(rows)} " + _plural(len(rows), "компанией", "компаниями", "компаниями")
                  + f". Открыто подходящих вакансий: {total}.")
    else:
        header = (f"🏢 Watching {len(rows)} " + ("company" if len(rows) == 1 else "companies")
                  + f". Matching open jobs: {total}.")
    lines = []
    for r in rows:
        name = html.escape(r["name"])
        if r.get("careers_url"):
            name = f'<a href="{html.escape(r["careers_url"], quote=True)}">{name}</a>'
        lines.append(f"• {name}: {r['open_count']}")
    messages, chunk = [], header + "\n"
    for line in lines:
        if len(chunk) + len(line) + 1 > max_len:
            messages.append(chunk.rstrip())
            chunk = ""
        chunk += "\n" + line if chunk else line
    messages.append(chunk.rstrip())
    return messages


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


def format_results(query: str, rows: Sequence[Mapping], total: int, lang: str = "ru") -> list[str]:
    q = html.escape(query.strip())
    ru = lang == "ru"
    if not rows:
        if ru:
            return [f"По запросу «{q}» ничего не нашлось среди открытых вакансий на Кипре и удалёнки. "
                    "Попробуйте другое слово или английское название, например <code>backend</code>."]
        return [f"Nothing found for “{q}” among open jobs in Cyprus and remote. "
                "Try another word, for example <code>backend</code>."]
    if ru:
        header = f"🔎 «{query.strip()}»: {total} " + _plural(total, "вакансия", "вакансии", "вакансий")
    else:
        header = f"🔎 “{query.strip()}”: {total} " + ("job" if total == 1 else "jobs")
    messages = build_digest(rows, header)
    if total > len(rows):
        messages[-1] += (f"\n\nПоказаны {len(rows)} самых подходящих. Уточните запрос, чтобы увидеть остальные." if ru
                         else f"\n\nShowing the {len(rows)} best matches. Narrow the query to see the rest.")
    return messages


def _plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many
