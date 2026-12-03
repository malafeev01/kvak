"""Safety net. Every tick:
  1. close runs that are 'running' for too long (pending items -> failed 'timeout', run -> partial)
  2. re-publish `scan.run.completed` for finished runs whose message was never confirmed
     (a worker may have crashed between COMMIT and publish)
"""
import asyncio
import logging

from kvak_common import broker
from kvak_common.config import get_settings
from kvak_common.db import create_pool
from kvak_common.logging_setup import setup_logging
from kvak_common.messages import RUN_COMPLETED_QUEUE, RunCompleted
from kvak_common.runs import mark_completion_published

log = logging.getLogger("watchdog")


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
    while True:
        try:
            await close_stale_runs(pool, settings.run_timeout_minutes)
            await republish_unconfirmed(pool, channel)
        except Exception:
            log.exception("watchdog tick failed")
        await asyncio.sleep(settings.watchdog_interval_seconds)


if __name__ == "__main__":
    asyncio.run(main())
