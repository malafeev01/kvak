"""Consumes `scan.run.completed` and sends one digest per run (at-least-once, idempotent via runs.notified_at)."""
import asyncio
import logging
import signal

from kvak_common import broker
from kvak_common.config import get_settings
from kvak_common.db import create_pool
from kvak_common.digest import build_digest
from kvak_common.logging_setup import setup_logging
from kvak_common.messages import RUN_COMPLETED_QUEUE, RunCompleted

from .telegram import send_messages

log = logging.getLogger("notifier")


async def process_run(pool, settings, run_id: str) -> None:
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
        """SELECT e.id, c.name AS company, v.title, v.location, v.work_mode, v.url
           FROM vacancy_events e
           JOIN vacancies v ON v.id = e.vacancy_id
           JOIN companies c ON c.id = e.company_id
           WHERE e.run_id = $1::uuid AND e.type IN ('new', 'reopened')
             AND e.notified_at IS NULL AND v.closed_at IS NULL
           ORDER BY c.name, v.title""", run_id)

    if rows:
        header = f"Новые вакансии: {len(rows)}"
        if run["failed"]:
            header += f" (не удалось просканировать компаний: {run['failed']} из {run['total']})"
        await send_messages(settings.telegram_bot_token, settings.telegram_chat_id,
                            build_digest([dict(r) for r in rows], header))
    else:
        log.info("run %s: no new vacancies", run_id)

    # mark AFTER sending: a crash in between means a duplicate digest, never a lost one
    async with pool.acquire() as conn:
        async with conn.transaction():
            if rows:
                await conn.execute("UPDATE vacancy_events SET notified_at = now() WHERE id = ANY($1::bigint[])",
                                   [r["id"] for r in rows])
            await conn.execute("UPDATE scan_runs SET notified_at = now() WHERE id = $1::uuid", run_id)


async def main() -> None:
    settings = get_settings()
    setup_logging("notifier", settings.log_level)
    pool = await create_pool(settings, max_size=2)
    connection = await broker.connect(settings)
    channel = await connection.channel()
    await broker.declare_topology(channel, settings)

    async def handle(body: bytes) -> None:
        msg = RunCompleted.from_bytes(body)
        await process_run(pool, settings, msg.run_id)

    await broker.start_consumer(channel, RUN_COMPLETED_QUEUE, handle, prefetch=1)
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    await stop.wait()
    await connection.close()
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
