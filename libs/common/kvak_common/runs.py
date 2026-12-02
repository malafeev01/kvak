"""Creating and publishing scan runs (used by the scheduler and the API)."""
import logging
from typing import Optional, Sequence

import asyncpg

from .broker import publish
from .messages import SCAN_COMPANY_QUEUE, ScanCompany

log = logging.getLogger("runs")


class NoCompanies(Exception):
    pass


class RunAlreadyActive(Exception):
    pass


async def has_active_run(pool: asyncpg.Pool, timeout_minutes: int) -> bool:
    return bool(await pool.fetchval(
        """SELECT EXISTS (SELECT 1 FROM scan_runs
                          WHERE status = 'running'
                            AND started_at > now() - make_interval(mins => $1))""",
        timeout_minutes))


async def create_run(pool: asyncpg.Pool, company_ids: Optional[Sequence[int]] = None) -> tuple[str, list[int]]:
    """Create the run and one pending item per company in ONE transaction."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            if company_ids:
                rows = await conn.fetch(
                    "SELECT id FROM companies WHERE status <> 'disabled' AND id = ANY($1::int[]) ORDER BY id",
                    list(company_ids))
            else:
                rows = await conn.fetch("SELECT id FROM companies WHERE status <> 'disabled' ORDER BY id")
            ids = [r["id"] for r in rows]
            if not ids:
                raise NoCompanies("no active companies to scan")
            run_id = await conn.fetchval(
                "INSERT INTO scan_runs (total) VALUES ($1) RETURNING id::text", len(ids))
            await conn.executemany(
                "INSERT INTO scan_run_items (run_id, company_id) VALUES ($1::uuid, $2)",
                [(run_id, cid) for cid in ids])
    return run_id, ids


async def start_run(pool: asyncpg.Pool, channel, *, timeout_minutes: int,
                    company_ids: Optional[Sequence[int]] = None) -> tuple[str, int]:
    """Create a run and publish one scan message per company.

    If publishing is interrupted, the remaining items stay 'pending' and the
    watchdog closes the run as 'partial' after the timeout.
    """
    if await has_active_run(pool, timeout_minutes):
        raise RunAlreadyActive("previous run is still in progress")
    run_id, ids = await create_run(pool, company_ids)
    for cid in ids:
        await publish(channel, SCAN_COMPANY_QUEUE, ScanCompany(run_id, cid).to_bytes())
    log.info("run %s started: %d companies", run_id, len(ids))
    return run_id, len(ids)


async def mark_completion_published(pool: asyncpg.Pool, run_id: str) -> None:
    await pool.execute("UPDATE scan_runs SET completion_published_at = now() WHERE id = $1::uuid", run_id)
