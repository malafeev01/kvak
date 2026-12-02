import asyncio
import functools
import logging
import signal

import httpx

from kvak_common import broker
from kvak_common.config import get_settings
from kvak_common.db import create_pool
from kvak_common.logging_setup import setup_logging
from kvak_common.messages import SCAN_COMPANY_QUEUE

from .processor import ScanProcessor

log = logging.getLogger("scan_worker")


async def main() -> None:
    settings = get_settings()
    setup_logging("scan_worker", settings.log_level)
    pool = await create_pool(settings, max_size=settings.prefetch + 2)
    connection = await broker.connect(settings)
    channel = await connection.channel()
    await broker.declare_topology(channel, settings)

    headers = {"User-Agent": "kvak/0.1 (personal project; polite crawler; +https://kvak.me)"}
    async with httpx.AsyncClient(timeout=settings.http_timeout, headers=headers, follow_redirects=True) as http:
        processor = ScanProcessor(pool, http, settings, functools.partial(broker.publish, channel))
        await broker.start_consumer(channel, SCAN_COMPANY_QUEUE, processor.handle, settings.prefetch)

        stop = asyncio.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)
        await stop.wait()
        log.info("shutting down")
    await connection.close()
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
