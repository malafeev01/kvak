"""Safety net. Every tick:
  1. close runs that are 'running' for too long (pending items -> failed 'timeout', run -> partial)
  2. re-publish `scan.run.completed` for finished runs whose message was never confirmed
     (a worker may have crashed between COMMIT and publish)
Every HEALTH_INTERVAL: health checks of the whole pipeline, reported to the admin chat (health.py).
"""
import asyncio
import logging
import time

import httpx

from kvak_common import broker
from kvak_common.config import get_settings
from kvak_common.db import create_pool
from kvak_common.logging_setup import setup_logging
from kvak_common.messages import RUN_COMPLETED_QUEUE, RunCompleted
from kvak_common.runs import mark_completion_published
from kvak_common.telegram import TelegramClient

from . import health

log = logging.getLogger("watchdog")
HEALTH_INTERVAL = 300   # seconds


async def close_stale_runs(pool, timeout_minutes: int) -> int:
    stale = await pool.fetch(
        """SELECT id::text AS id FROM scan_runs
           WHERE status = 'running' AND started_at < now() - make_interval(mins => $1)""", timeout_minutes)
    closed = 0
    for row in stale:
        async with pool.acquire() as conn:
            async with conn.transaction():
                # same lock as the workers (see repo.finish_item_and_check): serialised with them, no deadlock
                run = await conn.fetchrow("SELECT status FROM scan_runs WHERE id = $1::uuid FOR NO KEY UPDATE",
                                          row["id"])
                if run is None or run["status"] != "running":
                    continue
                await conn.execute(
                    """UPDATE scan_run_items SET status = 'failed', error = 'timeout', finished_at = now()
                       WHERE run_id = $1::uuid AND status = 'pending'""", row["id"])
                await conn.execute("UPDATE scan_runs SET status = 'partial', finished_at = now() WHERE id = $1::uuid",
                                   row["id"])
                closed += 1
                log.warning("run %s timed out, closed as partial", row["id"])
    return closed


async def republish_unconfirmed(pool, channel) -> int:
    rows = await pool.fetch(
        """SELECT id::text AS id FROM scan_runs
           WHERE status IN ('completed', 'partial') AND completion_published_at IS NULL
             AND finished_at < now() - interval '30 seconds'""")
    for row in rows:
        await broker.publish(channel, RUN_COMPLETED_QUEUE, RunCompleted(row["id"]).to_bytes())
        await mark_completion_published(pool, row["id"])
        log.warning("re-published run.completed for %s", row["id"])
    return len(rows)


async def main() -> None:
    settings = get_settings()
    setup_logging("watchdog", settings.log_level)
    pool = await create_pool(settings, max_size=2)
    connection = await broker.connect(settings)
    channel = await connection.channel()
    await broker.declare_topology(channel, settings)
    logging.getLogger("httpx").setLevel(logging.WARNING)   # its request log line contains the bot token
    async with httpx.AsyncClient(timeout=30) as http:
        notify = None
        if settings.telegram_bot_token and settings.feedback_chat_id:
            tg = TelegramClient(settings.telegram_bot_token, http)

            async def notify(text: str) -> None:
                await tg.send_message(settings.feedback_chat_id, text)
        else:
            log.warning("TELEGRAM_BOT_TOKEN or FEEDBACK_CHAT_ID is not set: alerts only go to the log")
        last_health = 0.0
        while True:
            try:
                await close_stale_runs(pool, settings.run_timeout_minutes)
                await republish_unconfirmed(pool, channel)
            except Exception:
                log.exception("watchdog tick failed")
            if time.monotonic() - last_health >= HEALTH_INTERVAL:
                last_health = time.monotonic()
                try:
                    facts = await health.gather(pool, http, settings.stats_check_url, settings.scan_interval_minutes)
                    await health.sync(pool, notify, health.evaluate(facts))
                except Exception:
                    log.exception("health check failed")
            await asyncio.sleep(settings.watchdog_interval_seconds)


if __name__ == "__main__":
    asyncio.run(main())
