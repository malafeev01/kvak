"""Telegram bot: anyone can /start to subscribe to the digest and /stop to unsubscribe, and search open vacancies.

Long polling (getUpdates), so no public URL is needed. Run exactly one replica: Telegram rejects a second
concurrent getUpdates with 409 Conflict.
"""
import asyncio
import logging
import signal

import httpx

from kvak_common.config import get_settings
from kvak_common.db import create_pool
from kvak_common.i18n import lang_of
from kvak_common.logging_setup import setup_logging
from kvak_common.relevance import is_relevant
from kvak_common.telegram import ChatUnavailable, TelegramClient, TelegramError

from .commands import (COMMANDS, SEARCH_LIMIT, command_args, format_companies, format_results, like_pattern,
                       parse_command, parse_query, rank_results, text)

log = logging.getLogger("bot")


async def subscribe(pool, chat: dict, lang: str = "ru") -> bool:
    """Returns False if the chat was already subscribed. The digest goes out in `lang`."""
    title = chat.get("title") or chat.get("first_name")
    row = await pool.fetchrow(
        """INSERT INTO subscribers (chat_id, chat_type, username, title, language) VALUES ($1, $2, $3, $4, $5)
           ON CONFLICT (chat_id) DO UPDATE SET
               chat_type = EXCLUDED.chat_type, username = EXCLUDED.username, title = EXCLUDED.title,
               language = EXCLUDED.language, active = true, unsubscribed_at = NULL,
               subscribed_at = CASE WHEN subscribers.active THEN subscribers.subscribed_at ELSE now() END
           RETURNING (xmax = 0) AS inserted,
                     (SELECT active FROM subscribers s WHERE s.chat_id = $1) AS was_active""",
        chat["id"], chat.get("type", "private"), chat.get("username"), title, lang)
    return row["inserted"] or not row["was_active"]


async def remember_language(pool, chat_id: int, lang: str) -> None:
    """A person may switch the Telegram app language: the next digest follows it."""
    await pool.execute("UPDATE subscribers SET language = $2 WHERE chat_id = $1 AND language <> $2", chat_id, lang)


async def unsubscribe(pool, chat_id: int) -> bool:
    """Returns False if the chat was not subscribed."""
    res = await pool.execute(
        "UPDATE subscribers SET active = false, unsubscribed_at = now() WHERE chat_id = $1 AND active", chat_id)
    return res != "UPDATE 0"


async def is_subscribed(pool, chat_id: int) -> bool:
    return bool(await pool.fetchval("SELECT active FROM subscribers WHERE chat_id = $1", chat_id))


async def search(pool, words: list[str]) -> tuple[list[dict], int]:
    """Open relevant vacancies where every word is found (description included), ranked by rank_results.
    Returns (top rows, total)."""
    args = [like_pattern(w) for w in words]
    fields = "v.title ILIKE ${i} OR c.name ILIKE ${i} OR coalesce(v.department, '') ILIKE ${i}" \
             " OR coalesce(v.location, '') ILIKE ${i}"
    hits = ", ".join("(" + fields.format(i=i) + ")" for i in range(1, len(args) + 1))
    where = " AND ".join(f"({fields.format(i=i)} OR coalesce(ver.description, '') ILIKE ${i})"
                         for i in range(1, len(args) + 1))
    rows = await pool.fetch(
        f"""SELECT c.name AS company, c.city, v.title, v.location, v.work_mode, v.url, v.first_seen_at,
                   ARRAY[{hits}] AS hits
            FROM vacancies v
            JOIN companies c ON c.id = v.company_id
            LEFT JOIN vacancy_versions ver ON ver.vacancy_id = v.id AND ver.valid_to IS NULL
            WHERE v.closed_at IS NULL AND {where}
            LIMIT 2000""", *args)
    found = rank_results([dict(r) for r in rows if is_relevant(r["location"], r["work_mode"], r["city"])])
    return found[:SEARCH_LIMIT], len(found)


async def company_list(pool) -> list[dict]:
    """Monitored companies (not disabled) with the number of open vacancies that pass the relevance filter."""
    companies = await pool.fetch(
        "SELECT id, name, careers_url, city FROM companies WHERE status <> 'disabled' ORDER BY lower(name)")
    vacancies = await pool.fetch(
        "SELECT company_id, location, work_mode FROM vacancies WHERE closed_at IS NULL")
    city = {c["id"]: c["city"] for c in companies}
    counts: dict[int, int] = {}
    for v in vacancies:
        if v["company_id"] in city and is_relevant(v["location"], v["work_mode"], city[v["company_id"]]):
            counts[v["company_id"]] = counts.get(v["company_id"], 0) + 1
    return [{"name": c["name"], "careers_url": c["careers_url"], "open_count": counts.get(c["id"], 0)}
            for c in companies]


async def reply_search(pool, tg: TelegramClient, chat_id: int, query: str, lang: str = "ru") -> None:
    if not query.strip():
        await tg.send_message(chat_id, text(lang, "search_usage"))
        return
    words = parse_query(query)
    if not words:
        await tg.send_message(chat_id, text(lang, "search_too_short"))
        return
    rows, total = await search(pool, words)
    log.info("search %r: %d found", " ".join(words), total)
    for m in format_results(query[:100], rows, total, lang):
        await tg.send_message(chat_id, m)


async def handle_update(pool, tg: TelegramClient, bot_username: str, update: dict) -> None:
    member = update.get("my_chat_member")
    if member:   # the bot was blocked by a user or removed from a group
        if member.get("new_chat_member", {}).get("status") in ("kicked", "left"):
            if await unsubscribe(pool, member["chat"]["id"]):
                log.info("chat %s removed the bot, unsubscribed", member["chat"]["id"])
        return

    msg = update.get("message")
    if not msg:
        return
    chat = msg["chat"]
    # replies follow the language of whoever wrote; a private chat's digest follows its owner's app language
    lang = lang_of((msg.get("from") or {}).get("language_code"))
    private = chat.get("type") == "private"
    cmd = parse_command(msg.get("text"), bot_username)
    if cmd is None:
        # in a private chat any text is a search query; in groups only /search, to stay quiet
        if private and msg.get("text") and not msg["text"].startswith("/"):
            await remember_language(pool, chat["id"], lang)
            await reply_search(pool, tg, chat["id"], msg["text"], lang)
        return
    if private and cmd != "start":
        await remember_language(pool, chat["id"], lang)

    if cmd == "start":
        # in a group the digest language is set by whoever sends /start
        new = await subscribe(pool, chat, lang)
        if new:
            log.info("subscribed chat %s (%s, %s)", chat["id"], chat.get("type"), lang)
        await tg.send_message(chat["id"], text(lang, "welcome" if new else "already"))
    elif cmd == "stop":
        gone = await unsubscribe(pool, chat["id"])
        if gone:
            log.info("unsubscribed chat %s", chat["id"])
        await tg.send_message(chat["id"], text(lang, "stopped" if gone else "not_subscribed"))
    elif cmd in ("search", "find"):
        await reply_search(pool, tg, chat["id"], command_args(msg["text"]), lang)
    elif cmd == "companies":
        for m in format_companies(await company_list(pool), lang=lang):
            await tg.send_message(chat["id"], m)
    elif cmd == "status":
        subscribed = await is_subscribed(pool, chat["id"])
        await tg.send_message(chat["id"], text(lang, "already" if subscribed else "not_subscribed"))
    else:
        await tg.send_message(chat["id"], text(lang, "help"))


async def poll(pool, tg: TelegramClient, stop: asyncio.Event) -> None:
    me = await tg.call("getMe")
    bot_username = me.get("username", "")
    await tg.call("deleteWebhook")   # getUpdates does not work while a webhook is set
    # the default menu is English; Telegram shows the Russian one to users whose app language is Russian
    for language_code, commands in (("", COMMANDS["en"]), ("ru", COMMANDS["ru"])):
        await tg.call("setMyCommands", language_code=language_code,
                      commands=[{"command": c, "description": d} for c, d in commands])
    log.info("bot @%s is polling", bot_username)

    offset = None
    while not stop.is_set():
        try:
            updates = await tg.get_updates(offset)
        except (httpx.HTTPError, TelegramError) as e:
            log.warning("getUpdates failed: %s", e)
            await asyncio.sleep(5)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            try:
                await handle_update(pool, tg, bot_username, update)
            except ChatUnavailable:
                pass
            except Exception:   # one bad update must not stop the bot
                log.exception("failed to handle update %s", update.get("update_id"))


async def main() -> None:
    settings = get_settings()
    setup_logging("bot", settings.log_level)
    logging.getLogger("httpx").setLevel(logging.WARNING)   # its request log line contains the bot token
    if not settings.telegram_bot_token:
        log.warning("TELEGRAM_BOT_TOKEN is not set: the bot is idle")
        await asyncio.Event().wait()
    pool = await create_pool(settings, max_size=2)
    stop = asyncio.Event()
    async with httpx.AsyncClient(timeout=30) as http:
        tg = TelegramClient(settings.telegram_bot_token, http)
        task = asyncio.create_task(poll(pool, tg, stop))
        for sig in (signal.SIGINT, signal.SIGTERM):
            asyncio.get_running_loop().add_signal_handler(sig, lambda: (stop.set(), task.cancel()))
        try:
            await task
        except asyncio.CancelledError:
            pass
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
