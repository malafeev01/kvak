"""Tiny SQL migration runner: applies db/migrations/*.sql once, in name order.

    python -m kvak_common.migrate
"""
import asyncio
import logging
import os
from pathlib import Path

import asyncpg

from .config import get_settings
from .logging_setup import setup_logging

log = logging.getLogger("migrate")


def migrations_dir() -> Path:
    env = os.environ.get("MIGRATIONS_DIR")
    # libs/common/kvak_common/migrate.py -> repo root is parents[3]
    return Path(env) if env else Path(__file__).resolve().parents[3] / "db" / "migrations"


async def apply_migrations(conn: asyncpg.Connection, directory: Path | None = None) -> list[str]:
    await conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
        version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())""")
    done = {r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations")}
    applied = []
    for path in sorted((directory or migrations_dir()).glob("*.sql")):
        if path.name in done:
            continue
        async with conn.transaction():
            await conn.execute(path.read_text())
            await conn.execute("INSERT INTO schema_migrations (version) VALUES ($1)", path.name)
        applied.append(path.name)
        log.info("applied %s", path.name)
    return applied


async def main() -> None:
    settings = get_settings()
    setup_logging("migrate", settings.log_level)
    conn = await asyncpg.connect(settings.database_url)
    try:
        applied = await apply_migrations(conn)
        log.info("migrations applied: %s", applied or "none (up to date)")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
