"""Telegram bot: anyone can /start to subscribe to the digest and /stop to unsubscribe, and search open vacancies.

Long polling (getUpdates), so no public URL is needed. Run exactly one replica: Telegram rejects a second
concurrent getUpdates with 409 Conflict.
"""
import asyncio
import html
import logging
import signal

import httpx

from kvak_common.config import get_settings
from kvak_common.db import create_pool
from kvak_common.i18n import lang_of
from kvak_common.links import add_links
from kvak_common.logging_setup import setup_logging
from kvak_common.relevance import is_relevant
from kvak_common.telegram import ChatUnavailable, TelegramClient, TelegramError

from .commands import (COMMANDS, DESCRIPTIONS, FEEDBACK_MAX_LEN, SHORT_DESCRIPTIONS, FEEDBACK_PER_HOUR, SEARCH_LIMIT, command_args, feedback_list_header,
                       feedback_ref, format_admin_feedback, format_admin_stats, format_companies, format_results, is_feedback_prompt,
                       like_pattern, parse_command, parse_query, parse_start_source, rank_results, text)

log = logging.getLogger("bot")


async def subscribe(pool, chat: dict, lang: str = "ru", source: str | None = None) -> bool:
    """Returns False if the chat was already subscribed. The digest goes out in `lang`. `source`: the ?start= tag;
    the first one is kept."""
    title = chat.get("title") or chat.get("first_name")
    row = await pool.fetchrow(
        """INSERT INTO subscribers (chat_id, chat_type, username, title, language, source)
           VALUES ($1, $2, $3, $4, $5, $6)
           ON CONFLICT (chat_id) DO UPDATE SET
               chat_type = EXCLUDED.chat_type, username = EXCLUDED.username, title = EXCLUDED.title,
               language = EXCLUDED.language, active = true, unsubscribed_at = NULL,
               source = coalesce(subscribers.source, EXCLUDED.source),
               subscribed_at = CASE WHEN subscribers.active THEN subscribers.subscribed_at ELSE now() END
           RETURNING (xmax = 0) AS inserted,
                     (SELECT active FROM subscribers s WHERE s.chat_id = $1) AS was_active""",
        chat["id"], chat.get("type", "private"), chat.get("username"), title, lang, source)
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
        f"""SELECT v.id AS vacancy_id, c.name AS company, c.city, v.title, v.location, v.work_mode, v.url, v.first_seen_at,
                   ARRAY[{hits}] AS hits
            FROM vacancies v
            JOIN companies c ON c.id = v.company_id
            LEFT JOIN vacancy_versions ver ON ver.vacancy_id = v.id AND ver.valid_to IS NULL
            WHERE v.closed_at IS NULL AND {where}
            LIMIT 2000""", *args)
    found = rank_results([dict(r) for r in rows if is_relevant(r["location"], r["work_mode"], r["city"])])
    settings = get_settings()
    return add_links(found[:SEARCH_LIMIT], settings.link_secret, settings.site_url), len(found)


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


async def save_feedback(pool, tg: TelegramClient, msg: dict, body: str, lang: str, admin_chat: int | None) -> None:
    """Store a /feedback message, copy it to the admin chat and thank the author."""
    chat, user = msg["chat"], msg.get("from") or {}
    body = body.strip()
    if len(body) > FEEDBACK_MAX_LEN:
        await tg.send_message(chat["id"], text(lang, "feedback_too_long"))
        return
    recent = await pool.fetchval(
        "SELECT count(*) FROM feedback WHERE chat_id = $1 AND created_at > now() - interval '1 hour'", chat["id"])
    if recent >= FEEDBACK_PER_HOUR:
        await tg.send_message(chat["id"], text(lang, "feedback_rate_limited"))
        return
    name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x) or chat.get("title")
    row = await pool.fetchrow(
        """INSERT INTO feedback (chat_id, chat_type, user_id, username, name, language, text)
           VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING *""",
        chat["id"], chat.get("type", "private"), user.get("id"), user.get("username"), name, lang, body)
    log.info("feedback #%s from chat %s", row["id"], chat["id"])
    if admin_chat:
        try:
            sent = await tg.send_message(admin_chat, format_admin_feedback(dict(row)))
            await pool.execute("UPDATE feedback SET admin_message_id = $2 WHERE id = $1", row["id"], sent["message_id"])
        except (TelegramError, ChatUnavailable) as e:   # stored anyway: /feedbacks shows it later
            log.error("could not copy feedback #%s to the admin chat: %s", row["id"], e)
    # remove_keyboard resets the client's input field after the force-reply prompt
    await tg.send_message(chat["id"], text(lang, "feedback_thanks"), reply_markup={"remove_keyboard": True})


async def answer_feedback(pool, tg: TelegramClient, msg: dict, feedback_id: int) -> None:
    """The admin replied to a copy of feedback #id: deliver the reply to the author."""
    row = await pool.fetchrow("SELECT chat_id, language FROM feedback WHERE id = $1", feedback_id)
    reply = (msg.get("text") or "").strip()
    if row is None or not reply:
        await tg.send_message(msg["chat"]["id"], f"Не нашёл #fb{feedback_id} или ответ пустой.")
        return
    try:
        await tg.send_message(row["chat_id"], text(row["language"], "feedback_answer") + html.escape(reply))
    except ChatUnavailable:
        await tg.send_message(msg["chat"]["id"], f"❌ #fb{feedback_id}: автор заблокировал бота, ответ не доставлен.")
        return
    await pool.execute("UPDATE feedback SET answer = $2, answered_at = now() WHERE id = $1", feedback_id, reply)
    log.info("feedback #%s answered", feedback_id)
    await tg.send_message(msg["chat"]["id"], f"✅ Ответ на #fb{feedback_id} отправлен.")


async def list_feedback(pool, tg: TelegramClient, admin_chat: int, limit: int = 10) -> None:
    count = await pool.fetchval("SELECT count(*) FROM feedback WHERE answered_at IS NULL")
    rows = await pool.fetch("SELECT * FROM feedback WHERE answered_at IS NULL ORDER BY created_at DESC LIMIT $1", limit)
    await tg.send_message(admin_chat, feedback_list_header(count, len(rows)))
    for row in reversed(rows):   # oldest first, so the newest ends up at the bottom of the chat
        await tg.send_message(admin_chat, format_admin_feedback(dict(row)))


async def admin_stats(pool) -> str:
    subs = await pool.fetchrow(
        """SELECT count(*) FILTER (WHERE active) AS active,
                  count(*) FILTER (WHERE active AND chat_type = 'private') AS people,
                  count(*) FILTER (WHERE active AND chat_type <> 'private') AS groups,
                  count(*) FILTER (WHERE active AND language = 'ru') AS ru,
                  count(*) FILTER (WHERE active AND language = 'en') AS en,
                  count(*) FILTER (WHERE active AND subscribed_at > now() - interval '7 days') AS new_7d,
                  count(*) FILTER (WHERE active AND subscribed_at > now() - interval '30 days') AS new_30d,
                  count(*) FILTER (WHERE NOT active AND unsubscribed_at > now() - interval '7 days') AS left_7d,
                  count(*) FILTER (WHERE NOT active AND unsubscribed_at > now() - interval '30 days') AS left_30d
           FROM subscribers""")
    clicks = await pool.fetchrow(
        """SELECT coalesce(sum(clicks) FILTER (WHERE day = (now() AT TIME ZONE 'UTC')::date), 0) AS today,
                  coalesce(sum(clicks) FILTER (WHERE day > (now() AT TIME ZONE 'UTC')::date - 7), 0) AS d7,
                  coalesce(sum(clicks) FILTER (WHERE day > (now() AT TIME ZONE 'UTC')::date - 30), 0) AS d30
           FROM vacancy_clicks""")
    top = await pool.fetch(
        """SELECT c.name AS company, sum(k.clicks) AS clicks
           FROM vacancy_clicks k JOIN vacancies v ON v.id = k.vacancy_id JOIN companies c ON c.id = v.company_id
           WHERE k.day > (now() AT TIME ZONE 'UTC')::date - 30
           GROUP BY c.name ORDER BY clicks DESC LIMIT 5""")
    feedback_open = await pool.fetchval("SELECT count(*) FROM feedback WHERE answered_at IS NULL")
    sources = await pool.fetch(
        """SELECT source, count(*) FILTER (WHERE active) AS active,
                  count(*) FILTER (WHERE subscribed_at > now() - interval '30 days') AS new_30d
           FROM subscribers GROUP BY source ORDER BY active DESC, new_30d DESC LIMIT 12""")
    return format_admin_stats(dict(subs), dict(clicks), [dict(t) for t in top], feedback_open,
                              [dict(r) for r in sources])


async def delete_data(pool, tg: TelegramClient, chat: dict, user_id: int | None, admin_chat: int | None) -> bool:
    """/deletedata: the chat's subscription and delivery log, and the person's feedback (in a private chat also
    everything sent from it), with the copies in the admin chat. Returns False if there was nothing to delete."""
    private = chat.get("type") == "private"
    async with pool.acquire() as conn, conn.transaction():
        copies = await conn.fetch(
            """DELETE FROM feedback WHERE ($3 AND chat_id = $1) OR (user_id IS NOT NULL AND user_id = $2)
               RETURNING admin_message_id""", chat["id"], user_id, private)
        deliveries = await conn.execute("DELETE FROM digest_deliveries WHERE chat_id = $1", chat["id"])
        subs = await conn.execute("DELETE FROM subscribers WHERE chat_id = $1", chat["id"])
    if admin_chat:
        for row in copies:
            if row["admin_message_id"]:
                try:
                    await tg.call("deleteMessage", chat_id=admin_chat, message_id=row["admin_message_id"])
                except (TelegramError, ChatUnavailable):   # older than 48 h: bots may not delete it, the admin can
                    try:
                        await tg.send_message(admin_chat, "🗑 Автор удалил свои данные (/deletedata): удалите это "
                                              "сообщение вручную.",
                                              reply_parameters={"message_id": row["admin_message_id"],
                                                                "allow_sending_without_reply": True})
                    except (TelegramError, ChatUnavailable):
                        pass
    found = bool(copies) or deliveries != "DELETE 0" or subs != "DELETE 0"
    if found:
        log.info("deleted a chat's data on request (%d feedback messages)", len(copies))   # no ids: they are gone
    return found


async def set_profile(tg: TelegramClient) -> None:
    """The description and short description, per language; only the ones that changed (Telegram rate-limits these)."""
    for language_code, lang in (("", "en"), ("ru", "ru")):
        for method, field, value in (("MyDescription", "description", DESCRIPTIONS[lang]),
                                     ("MyShortDescription", "short_description", SHORT_DESCRIPTIONS[lang])):
            try:
                current = await tg.call("get" + method, language_code=language_code)
                if (current or {}).get(field) != value:
                    await tg.call("set" + method, language_code=language_code, **{field: value})
            except (TelegramError, httpx.HTTPError) as e:   # the bot works without it
                log.warning("could not set the bot %s (%s): %s", field, language_code or "default", e)


def _replied_bot_text(msg: dict, bot_username: str) -> str | None:
    """Text of the bot's message this message replies to (None if it is not a reply to the bot)."""
    target = msg.get("reply_to_message") or {}
    author = target.get("from") or {}
    if author.get("is_bot") and (author.get("username") or "").lower() == bot_username.lower():
        return target.get("text") or ""
    return None


async def handle_update(pool, tg: TelegramClient, bot_username: str, update: dict,
                        admin_chat: int | None = None) -> None:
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

    replied = _replied_bot_text(msg, bot_username)
    if replied is not None and cmd is None and msg.get("text"):
        if admin_chat and chat["id"] == admin_chat and feedback_ref(replied):
            await answer_feedback(pool, tg, msg, feedback_ref(replied))
            return
        if is_feedback_prompt(replied):
            await save_feedback(pool, tg, msg, msg["text"], lang, admin_chat)
            return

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
        source = parse_start_source(command_args(msg["text"]))
        new = await subscribe(pool, chat, lang, source)
        if new:
            log.info("subscribed chat %s (%s, %s, source %s)", chat["id"], chat.get("type"), lang, source)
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
    elif cmd == "feedback":
        body = command_args(msg["text"])
        if body.strip():
            await save_feedback(pool, tg, msg, body, lang, admin_chat)
        else:   # ask for the text as a reply: works in groups too and needs no conversation state
            await tg.send_message(chat["id"], text(lang, "feedback_prompt"),
                                  reply_parameters={"message_id": msg["message_id"]},
                                  # no input_field_placeholder: clients keep showing it in the input field
                                  reply_markup={"force_reply": True, "selective": True})
    elif cmd == "stats" and admin_chat and chat["id"] == admin_chat:
        await tg.send_message(chat["id"], await admin_stats(pool))
    elif cmd == "feedbacks" and admin_chat and chat["id"] == admin_chat:
        await list_feedback(pool, tg, admin_chat)
    elif cmd == "deletedata":
        await tg.send_message(chat["id"], text(lang, "deletedata_ask"))
    elif cmd == "deletedata_confirm":
        found = await delete_data(pool, tg, chat, (msg.get("from") or {}).get("id"), admin_chat)
        await tg.send_message(chat["id"], text(lang, "deletedata_done" if found else "deletedata_nothing"))
    elif cmd == "privacy":   # Telegram clients send /privacy from the bot's profile
        await tg.send_message(chat["id"], text(lang, "privacy"))
    elif cmd == "myid":   # for setting FEEDBACK_CHAT_ID
        await tg.send_message(chat["id"], f"chat id: <code>{chat['id']}</code>")
    elif cmd == "status":
        subscribed = await is_subscribed(pool, chat["id"])
        await tg.send_message(chat["id"], text(lang, "already" if subscribed else "not_subscribed"))
    else:
        await tg.send_message(chat["id"], text(lang, "help"))


async def poll(pool, tg: TelegramClient, stop: asyncio.Event, admin_chat: int | None = None) -> None:
    me = await tg.call("getMe")
    bot_username = me.get("username", "")
    await tg.call("deleteWebhook")   # getUpdates does not work while a webhook is set
    # the default menu is English; Telegram shows the Russian one to users whose app language is Russian
    for language_code, commands in (("", COMMANDS["en"]), ("ru", COMMANDS["ru"])):
        await tg.call("setMyCommands", language_code=language_code,
                      commands=[{"command": c, "description": d} for c, d in commands])
    profile = asyncio.create_task(set_profile(tg))   # in the background: a flood wait must not delay polling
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
                await handle_update(pool, tg, bot_username, update, admin_chat)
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
        if not settings.feedback_chat_id:
            log.warning("FEEDBACK_CHAT_ID is not set: /feedback messages are only stored in the DB")
        task = asyncio.create_task(poll(pool, tg, stop, settings.feedback_chat_id))
        for sig in (signal.SIGINT, signal.SIGTERM):
            asyncio.get_running_loop().add_signal_handler(sig, lambda: (stop.set(), task.cancel()))
        try:
            await task
        except asyncio.CancelledError:
            pass
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
