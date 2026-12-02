"""Starts scan runs. Only publishes work and exits the loop iteration: it does NOT wait for the run.

    python -m scheduler.main          # loop: a run every SCAN_INTERVAL_MINUTES
    python -m scheduler.main --once   # single run, then exit (handy for `make scan` or k8s CronJob)
"""
import argparse
import asyncio
import logging

from kvak_common import broker
from kvak_common.config import get_settings
from kvak_common.db import create_pool
from kvak_common.logging_setup import setup_logging
from kvak_common.runs import NoCompanies, RunAlreadyActive, start_run

log = logging.getLogger("scheduler")


async def run_once(pool, channel, settings) -> None:
    try:
        await start_run(pool, channel, timeout_minutes=settings.run_timeout_minutes)
    except RunAlreadyActive:
        log.warning("previous run is still active, skipping this tick")
    except NoCompanies:
        log.warning("no companies in the database: run `make seed`")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    settings = get_settings()
    setup_logging("scheduler", settings.log_level)
    pool = await create_pool(settings, max_size=2)
    connection = await broker.connect(settings)
    channel = await connection.channel()
    await broker.declare_topology(channel, settings)

    if args.once:
        await run_once(pool, channel, settings)
    else:
        if settings.scheduler_run_on_start:
            await run_once(pool, channel, settings)
        while True:
            await asyncio.sleep(settings.scan_interval_minutes * 60)
            await run_once(pool, channel, settings)

    await connection.close()
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
