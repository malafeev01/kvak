"""Print the landing page stats as JSON (the same data as GET /public/stats).

    python -m api.export_stats > stats.json

Production runs it every few minutes inside the api container (deploy/publish_stats.sh) and uploads the result to
the site bucket, so the landing page reads a static file and the API stays closed to the internet.
"""
import asyncio
import json
import sys

from kvak_common.config import get_settings
from kvak_common.db import create_pool
from kvak_common.public_stats import collect_public_stats


async def main() -> None:
    settings = get_settings()
    pool = await create_pool(settings, max_size=1)
    try:
        stats = await collect_public_stats(pool, settings.scan_interval_minutes, settings.link_secret, settings.site_url)
    finally:
        await pool.close()
    json.dump(stats, sys.stdout, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.write("\n")


if __name__ == "__main__":
    asyncio.run(main())
