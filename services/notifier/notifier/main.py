"""Consumes `scan.run.completed` and sends the run's digest to every subscriber.

At-least-once and idempotent: each chat that got the digest is recorded in digest_deliveries, so a crash
mid-broadcast resends only to the chats that were not reached yet; runs.notified_at marks the run as done.
Each chat gets the digest in its language (subscribers.language: ru | en).
Only relevant vacancies go into the digest (Cyprus or remote from a region that includes Cyprus, see
kvak_common.relevance); the rest are marked notified too, so they never show up later.
"""
import asyncio
import logging
import signal

import httpx

from kvak_common import broker
from kvak_common.config import get_settings
from kvak_common.db import create_pool
from kvak_common.digest import build_digest
from kvak_common.i18n import digest_header
from kvak_common.links import add_links
from kvak_common.logging_setup import setup_logging
from kvak_common.messages import RUN_COMPLETED_QUEUE, RunCompleted
from kvak_common.relevance import is_relevant
from kvak_common.telegram import ChatUnavailable, TelegramClient, TelegramError

log = logging.getLogger("notifier")

SEND_INTERVAL = 0.05   # ~20 messages/s, under Telegram's ~30/s broadcast limit


async def broadcast(pool, tg: TelegramClient | None, run_id: str, messages: dict[str, list[str]]) -> int:
    """messages: the digest per language ("ru", "en"); a chat gets the one in its language.
    Returns how many chats it could not reach (Telegram errors other than a gone chat)."""
    if tg is None:
        for m in messages["ru"]:
            print("\n--- DIGEST (Telegram is not configured) ---\n" + m + "\n-------------------------------------------")
        return 0
    chats = await pool.fetch(
        """SELECT s.chat_id, s.language FROM subscribers s
           WHERE s.active AND NOT EXISTS (
               SELECT 1 FROM digest_deliveries d WHERE d.run_id = $1::uuid AND d.chat_id = s.chat_id)
           ORDER BY s.chat_id""", run_id)
    sent = gone = failed = 0
    for row in chats:
        chat_id = row["chat_id"]
        try:
            for m in messages.get(row["language"], messages["en"]):
                await tg.send_message(chat_id, m)
                await asyncio.sleep(SEND_INTERVAL)
            sent += 1
        except ChatUnavailable as e:
            log.info("chat %s is gone, unsubscribing: %s", chat_id, e)
            await pool.execute(
                "UPDATE subscribers SET active = false, unsubscribed_at = now() WHERE chat_id = $1", chat_id)
            gone += 1
        except TelegramError as e:   # a permanent error for this chat: do not block the others or retry forever
            log.error("could not send to chat %s: %s", chat_id, e)
            failed += 1
        # network errors (httpx) propagate: the message is requeued and only unreached chats get it next time
        await pool.execute("INSERT INTO digest_deliveries (run_id, chat_id) VALUES ($1::uuid, $2) ON CONFLICT DO NOTHING",
                           run_id, chat_id)
    log.info("run %s: digest sent to %d chats (%d gone, %d failed)", run_id, sent, gone, failed)
    return failed


async def process_run(pool, tg: TelegramClient | None, run_id: str, link_secret: str = "", site_url: str = "") -> None:
    run = await pool.fetchrow(
        """SELECT r.status, r.total, r.notified_at,
                  (SELECT count(*) FROM scan_run_items i WHERE i.run_id = r.id AND i.status = 'failed') AS failed
           FROM scan_runs r WHERE r.id = $1::uuid""", run_id)
    if run is None:
        log.warning("run %s not found", run_id)
        return
    if run["notified_at"] is not None:
        log.info("run %s already notified, skipping", run_id)
        return

    rows = await pool.fetch(
        """SELECT e.id, v.id AS vacancy_id, c.name AS company, c.city, v.title, v.location, v.work_mode, v.url
           FROM vacancy_events e
           JOIN vacancies v ON v.id = e.vacancy_id
           JOIN companies c ON c.id = e.company_id
           WHERE e.run_id = $1::uuid AND e.type IN ('new', 'reopened')
             AND e.notified_at IS NULL AND v.closed_at IS NULL
           ORDER BY c.name, v.title""", run_id)
    relevant = add_links([dict(r) for r in rows if is_relevant(r["location"], r["work_mode"], r["city"])],
                         link_secret, site_url or "https://kvak.me")
    log.info("run %s: %d new vacancies, %d relevant", run_id, len(rows), len(relevant))

    digest_failed = None   # NULL: no digest for this run
    if relevant:
        messages = {lang: build_digest(relevant, digest_header(lang, len(relevant), run["failed"], run["total"]))
                    for lang in ("ru", "en")}
        digest_failed = await broadcast(pool, tg, run_id, messages)

    # mark AFTER sending: a crash in between means a retry for unreached chats, never a lost digest
    async with pool.acquire() as conn:
        async with conn.transaction():
            if rows:
                await conn.execute("UPDATE vacancy_events SET notified_at = now() WHERE id = ANY($1::bigint[])",
                                   [r["id"] for r in rows])
            # the watchdog alerts on digest_failed > 0 (watchdog/health.py)
            await conn.execute("UPDATE scan_runs SET notified_at = now(), digest_failed = $2 WHERE id = $1::uuid",
                               run_id, digest_failed)


async def main() -> None:
    settings = get_settings()
    setup_logging("notifier", settings.log_level)
    logging.getLogger("httpx").setLevel(logging.WARNING)   # its request log line contains the bot token
    pool = await create_pool(settings, max_size=2)
    connection = await broker.connect(settings)
    channel = await connection.channel()
    await broker.declare_topology(channel, settings)

    async with httpx.AsyncClient(timeout=30) as http:
        tg = TelegramClient(settings.telegram_bot_token, http) if settings.telegram_bot_token else None

        async def handle(body: bytes) -> None:
            msg = RunCompleted.from_bytes(body)
            await process_run(pool, tg, msg.run_id, settings.link_secret, settings.site_url)

        await broker.start_consumer(channel, RUN_COMPLETED_QUEUE, handle, prefetch=1)
        stop = asyncio.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)
        await stop.wait()
    await connection.close()
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
