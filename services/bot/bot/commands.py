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
             "/feedback — написать нам: проблема, идея или компания, которую стоит добавить\n"
             "/stop — отписаться от рассылки\n"
             "/deletedata — удалить мои данные\n"
             "/help — эта справка\n\n"
             "Какие данные я храню: https://kvak.me/privacy")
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
             "/feedback — write to us: a problem, an idea or a company to add\n"
             "/stop — unsubscribe from the digest\n"
             "/deletedata — delete my data\n"
             "/help — this help\n\n"
             "What data I keep: https://kvak.me/privacy")

FEEDBACK_MAX_LEN = 2000
FEEDBACK_PER_HOUR = 5
# plain text (no HTML): a reply to one of these messages is the feedback itself, so they are matched literally
FEEDBACK_PROMPTS = {
    "ru": "✍️ Напишите ответом на это сообщение: что не так, чего не хватает или какую компанию добавить "
          "(название и ссылку на вакансии).",
    "en": "✍️ Reply to this message: what is wrong, what is missing or which company to add "
          "(its name and a link to its jobs).",
}

TEXTS = {
    "ru": {
        "welcome": "🐸 Ква! Вы подписаны на рассылку новых IT-вакансий на Кипре.\n\n" + _USAGE_RU,
        "help": "🐸 Kvak следит за вакансиями IT-компаний на Кипре.\n\n" + _USAGE_RU + "\n/start — подписаться на рассылку",
        "already": "Вы уже подписаны. /stop — отписаться, /help — как пользоваться.",
        "stopped": "Вы отписались от рассылки. Поиск и /companies продолжают работать. /start — подписаться снова.",
        "not_subscribed": "Вы не подписаны. /start — подписаться.",
        "search_usage": "Напишите, что искать: <code>/search python</code>",
        "search_too_short": "Слишком короткий запрос: нужно хотя бы одно слово из двух букв.",
        "feedback_prompt": FEEDBACK_PROMPTS["ru"],
        "feedback_thanks": "Спасибо! Сообщение передано, ответ придёт сюда же 🐸",
        "feedback_too_long": f"Слишком длинно: не больше {FEEDBACK_MAX_LEN} символов.",
        "feedback_rate_limited": "Вы уже отправили несколько сообщений за последний час. Попробуйте чуть позже.",
        "feedback_answer": "💬 Ответ на ваше сообщение:\n\n",
        "deletedata_ask": ("🗑 <b>Удалить ваши данные из Kvak?</b>\n\n"
                           "Удалю подписку этого чата (chat id, имя, username, язык, даты), журнал отправленных "
                           "в него рассылок и все ваши сообщения через /feedback вместе с их копиями у администратора. "
                           "Отменить это нельзя, но подписаться снова можно в любой момент через /start.\n\n"
                           "Подтвердите: /deletedata_confirm"),
        "deletedata_done": ("Готово, данные удалены 🐸\n"
                            "Резервные копии базы хранятся 30 дней, потом удаляются сами. /start — подписаться снова."),
        "deletedata_nothing": "У меня нет данных об этом чате и ваших сообщениях. Ква!",
        "privacy": ("🔒 Храню только то, что нужно для рассылки и ответов на /feedback: chat id, имя, username, язык "
                    "и ваши сообщения. Переходы по ссылкам считаю без привязки к людям.\n\n"
                    "Подробно: https://kvak.me/privacy\n/deletedata — удалить всё"),
    },
    "en": {
        "welcome": "🐸 Ribbit! You are subscribed to new IT jobs in Cyprus.\n\n" + _USAGE_EN,
        "help": "🐸 Kvak watches the jobs of IT companies in Cyprus.\n\n" + _USAGE_EN + "\n/start — subscribe to the digest",
        "already": "You are already subscribed. /stop to unsubscribe, /help for how to use the bot.",
        "stopped": "You have unsubscribed from the digest. Search and /companies still work. /start to subscribe again.",
        "not_subscribed": "You are not subscribed. /start to subscribe.",
        "search_usage": "Tell me what to search for: <code>/search python</code>",
        "search_too_short": "The query is too short: it needs at least one word of two or more letters.",
        "feedback_prompt": FEEDBACK_PROMPTS["en"],
        "feedback_thanks": "Thank you! Your message has been passed on, the reply will come here 🐸",
        "feedback_too_long": f"Too long: {FEEDBACK_MAX_LEN} characters at most.",
        "feedback_rate_limited": "You have sent several messages in the last hour already. Please try again later.",
        "feedback_answer": "💬 A reply to your message:\n\n",
        "deletedata_ask": ("🗑 <b>Delete your data from Kvak?</b>\n\n"
                           "I will delete this chat's subscription (chat id, name, username, language, dates), the log "
                           "of digests sent to it and all your /feedback messages with their copies in the admin chat. "
                           "This cannot be undone, but you can subscribe again any time with /start.\n\n"
                           "To confirm: /deletedata_confirm"),
        "deletedata_done": ("Done, your data is deleted 🐸\n"
                            "Database backups are kept for 30 days and then removed automatically. /start to subscribe again."),
        "deletedata_nothing": "I have no data about this chat or your messages. Ribbit!",
        "privacy": ("🔒 I keep only what the digest and /feedback replies need: chat id, name, username, language "
                    "and your messages. Link clicks are counted without knowing who clicked.\n\n"
                    "Details: https://kvak.me/privacy\n/deletedata to delete everything"),
    },
}
# the bot's command menu; Telegram shows the list that matches the app language (default: English)
COMMANDS = {
    "en": [("start", "Subscribe to new jobs"), ("stop", "Unsubscribe"), ("search", "Search open jobs"),
           ("companies", "Companies I watch"), ("status", "Subscription status"),
           ("feedback", "Report a problem or suggest a company"), ("help", "How to use")],
    "ru": [("start", "Подписаться на новые вакансии"), ("stop", "Отписаться"), ("search", "Поиск по открытым вакансиям"),
           ("companies", "За какими компаниями слежу"), ("status", "Статус подписки"),
           ("feedback", "Сообщить о проблеме или предложить компанию"), ("help", "Как пользоваться")],
}

# the bot's profile: the description is shown in an empty chat before /start (up to 512 characters), the short
# description on the profile page and in shared links (up to 120); set at startup, "" is the default (English)
DESCRIPTIONS = {
    "en": ("🐸 Kvak watches the career pages of dozens of IT companies in Cyprus and sends you new jobs every "
           "30 minutes: an office in Cyprus or remote roles you can take from Cyprus.\n\n"
           "• /start — subscribe to the digest\n"
           "• just type python limassol — search open jobs\n"
           "• /companies — the companies I watch\n\n"
           "Free. Website and market stats: kvak.me"),
    "ru": ("🐸 Kvak следит за карьерными страницами десятков IT-компаний Кипра и каждые полчаса присылает новые "
           "вакансии: офис на Кипре или удалёнка, на которую можно выйти с Кипра.\n\n"
           "• /start — подписка на рассылку\n"
           "• просто напишите python limassol — поиск по открытым вакансиям\n"
           "• /companies — за какими компаниями слежу\n\n"
           "Бесплатно. Сайт и статистика рынка: kvak.me"),
}
SHORT_DESCRIPTIONS = {
    "en": "New IT jobs in Cyprus straight from company career pages. Every 30 minutes, free. kvak.me",
    "ru": "Новые IT-вакансии Кипра прямо с сайтов компаний. Каждые 30 минут, бесплатно. kvak.me",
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


def is_feedback_prompt(text: str | None) -> bool:
    return (text or "").strip() in {p.strip() for p in FEEDBACK_PROMPTS.values()}


_FEEDBACK_REF = re.compile(r"#fb(\d+)\b")


def feedback_ref(text: str | None) -> int | None:
    """The feedback id in an admin copy ('📝 #fb12 · ...'), so a reply to it reaches the author."""
    m = _FEEDBACK_REF.search(text or "")
    return int(m.group(1)) if m else None


def _author(row: Mapping) -> str:
    who = html.escape(row.get("name") or "")
    if row.get("username"):
        who = f"@{html.escape(row['username'])}" + (f" ({who})" if who else "")
    where = "" if row.get("chat_type") == "private" else f", {html.escape(row.get('chat_type') or '')} chat"
    return (who or f"id {row.get('user_id')}") + where


def format_admin_feedback(row: Mapping) -> str:
    """The copy for the admin chat (in Russian: the admin is the owner). It must keep '#fb<id>'."""
    return (f"📝 <b>#fb{row['id']}</b> · {_author(row)} · {row['language']}\n\n{html.escape(row['text'])}\n\n"
            "<i>Ответьте на это сообщение (reply), и бот перешлёт ответ автору.</i>")


def feedback_list_header(count: int, shown: int) -> str:
    if not count:
        return "Неотвеченных сообщений нет 🐸"
    more = f", показываю последние {shown}" if count > shown else ""
    return f"📬 Без ответа: {count}{more}. Ответьте (reply) на любое, чтобы написать автору."


def parse_start_source(payload: str) -> str | None:
    """'/start threads' -> 'threads': the tag of t.me/<bot>?start=<tag>. Telegram allows A-Z a-z 0-9 _ - (up to 64);
    anything else is ignored."""
    tag = payload.strip().split(maxsplit=1)[0] if payload.strip() else ""
    return tag.lower()[:64] if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", tag) else None


def format_admin_stats(subs: Mapping, clicks: Mapping, top: Sequence[Mapping], feedback_open: int,
                       sources: Sequence[Mapping] = ()) -> str:
    """/stats for the admin chat (Russian). subs: active, people, groups, ru, en, new_7d, new_30d, left_7d, left_30d;
    clicks: today, d7, d30 (UTC days); top: company, clicks (30 days); sources: source (None = no tag), active,
    new_30d (subscribed in 30 days, whether still subscribed or not)."""
    lines = [
        "📊 <b>Kvak</b>",
        "",
        f"👥 <b>Подписчики: {subs['active']}</b>",
        f"люди {subs['people']} · группы {subs['groups']}",
        f"ru {subs['ru']} · en {subs['en']}",
        f"за 7 дней: +{subs['new_7d']} / −{subs['left_7d']}",
        f"за 30 дней: +{subs['new_30d']} / −{subs['left_30d']}",
    ]
    if sources:
        lines += ["", "📣 <b>Откуда пришли</b> (подписаны · пришли за 30 дней)"]
        lines += [f"{html.escape(r['source'] or 'без метки')}: {r['active']} · +{r['new_30d']}" for r in sources]
    lines += [
        "",
        "🖱 <b>Переходы на вакансии</b>",
        f"сегодня {clicks['today']} · 7 дней {clicks['d7']} · 30 дней {clicks['d30']}",
    ]
    if top:
        lines.append("топ компаний за 30 дней: " + ", ".join(f"{html.escape(t['company'])} {t['clicks']}" for t in top))
    lines += ["", f"📝 Отзывов без ответа: {feedback_open}" + (" (/feedbacks)" if feedback_open else "")]
    return "\n".join(lines)


def _plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many
