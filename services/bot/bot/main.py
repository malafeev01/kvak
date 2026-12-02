"""Telegram bot: anyone can /start to subscribe to the digest and /stop to unsubscribe.

Long polling (getUpdates), so no public URL is needed. Run exactly one replica: Telegram rejects a second
concurrent getUpdates with 409 Conflict.
"""
import asyncio
import logging
import signal

import httpx

from kvak_common.config import get_settings
from kvak_common.db import create_pool
from kvak_common.logging_setup import setup_logging
from kvak_common.telegram import ChatUnavailable, TelegramClient, TelegramError

from .commands import ALREADY, HELP, NOT_SUBSCRIBED, STOPPED, WELCOME, parse_command

log = logging.getLogger("bot")


async def subscribe(pool, chat: dict) -> bool:
    """Returns False if the chat was already subscribed."""
    title = chat.get("title") or chat.get("first_name")
    row = await pool.fetchrow(
        """INSERT INTO subscribers (chat_id, chat_type, username, title) VALUES ($1, $2, $3, $4)
           ON CONFLICT (chat_id) DO UPDATE SET
               chat_type = EXCLUDED.chat_type, username = EXCLUDED.username, title = EXCLUDED.title,
               active = true, unsubscribed_at = NULL,
               subscribed_at = CASE WHEN subscribers.active THEN subscribers.subscribed_at ELSE now() END
           RETURNING (xmax = 0) AS inserted,
                     (SELECT active FROM subscribers s WHERE s.chat_id = $1) AS was_active""",
        chat["id"], chat.get("type", "private"), chat.get("username"), title)
    return row["inserted"] or not row["was_active"]


async def unsubscribe(pool, chat_id: int) -> bool:
    """Returns False if the chat was not subscribed."""
    res = await pool.execute(
        "UPDATE subscribers SET active = false, unsubscribed_at = now() WHERE chat_id = $1 AND active", chat_id)
    return res != "UPDATE 0"


async def is_subscribed(pool, chat_id: int) -> bool:
    return bool(await pool.fetchval("SELECT active FROM subscribers WHERE chat_id = $1", chat_id))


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
    cmd = parse_command(msg.get("text"), bot_username)
    if cmd is None:
        if chat.get("type") == "private" and msg.get("text"):
            await tg.send_message(chat["id"], HELP)
        return

    if cmd == "start":
        new = await subscribe(pool, chat)
        if new:
            log.info("subscribed chat %s (%s)", chat["id"], chat.get("type"))
        await tg.send_message(chat["id"], WELCOME if new else ALREADY)
    elif cmd == "stop":
        gone = await unsubscribe(pool, chat["id"])
        if gone:
            log.info("unsubscribed chat %s", chat["id"])
        await tg.send_message(chat["id"], STOPPED if gone else NOT_SUBSCRIBED)
    elif cmd == "status":
        await tg.send_message(chat["id"], ALREADY if await is_subscribed(pool, chat["id"]) else NOT_SUBSCRIBED)
    else:
        await tg.send_message(chat["id"], HELP)


async def poll(pool, tg: TelegramClient, stop: asyncio.Event) -> None:
    me = await tg.call("getMe")
    bot_username = me.get("username", "")
    await tg.call("deleteWebhook")   # getUpdates does not work while a webhook is set
    await tg.call("setMyCommands", commands=[
        {"command": "start", "description": "Подписаться на новые вакансии"},
        {"command": "stop", "description": "Отписаться"},
        {"command": "status", "description": "Статус подписки"},
    ])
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
