"""All SQL of the scan worker. Every function that must be atomic takes a connection
that is already inside a transaction."""
from __future__ import annotations

from typing import Optional

import asyncpg

from kvak_common.models import ExistingVacancy, Vacancy
from kvak_common.reconcile import ReconcileResult


async def claim_item(conn: asyncpg.Connection, run_id: str, company_id: int) -> Optional[int]:
    """Mark one delivery attempt. Returns the attempt number, or None if the item is not
    pending any more (duplicate / stale message) so the caller can just ack and skip."""
    row = await conn.fetchrow(
        """UPDATE scan_run_items SET attempts = attempts + 1, started_at = COALESCE(started_at, now())
           WHERE run_id = $1::uuid AND company_id = $2 AND status = 'pending'
           RETURNING attempts""", run_id, company_id)
    return row["attempts"] if row else None


async def load_company(conn: asyncpg.Connection, company_id: int) -> Optional[asyncpg.Record]:
    return await conn.fetchrow("SELECT * FROM companies WHERE id = $1", company_id)


async def load_existing(conn: asyncpg.Connection, company_id: int) -> list[ExistingVacancy]:
    rows = await conn.fetch(
        """SELECT v.id, v.external_id, v.missed_runs, v.closed_at IS NOT NULL AS closed,
                  COALESCE(ver.content_hash, '') AS content_hash
           FROM vacancies v
           LEFT JOIN vacancy_versions ver ON ver.vacancy_id = v.id AND ver.valid_to IS NULL
           WHERE v.company_id = $1""", company_id)
    return [ExistingVacancy(r["id"], r["external_id"], r["content_hash"], r["closed"], r["missed_runs"])
            for r in rows]


async def _new_version(conn, vacancy_id: int, run_id: str, v: Vacancy) -> None:
    await conn.execute("UPDATE vacancy_versions SET valid_to = now() WHERE vacancy_id = $1 AND valid_to IS NULL",
                       vacancy_id)
    await conn.execute(
        """INSERT INTO vacancy_versions
             (vacancy_id, run_id, content_hash, title, location, work_mode, department, description)
           VALUES ($1, $2::uuid, $3, $4, $5, $6, $7, $8)""",
        vacancy_id, run_id, v.content_hash(), v.title, v.location, v.work_mode, v.department, v.description)


async def _touch_vacancy(conn, vacancy_id: int, v: Vacancy) -> None:
    await conn.execute(
        """UPDATE vacancies SET title=$2, location=$3, work_mode=$4, department=$5, url=$6,
                  posted_at = COALESCE($7, posted_at), last_seen_at = now(),
                  missed_runs = 0, first_missed_at = NULL, closed_at = NULL
           WHERE id = $1""",
        vacancy_id, v.title, v.location, v.work_mode, v.department, v.url, v.posted_at)


async def apply_reconciliation(conn: asyncpg.Connection, company_id: int, run_id: str,
                               res: ReconcileResult, *, baseline: bool) -> dict:
    """Write the result of reconcile(). `baseline=True` (first successful scan of a company)
    stores everything but marks the events as already notified, so the first digest is not flooded."""
    events: list[tuple[int, str]] = []

    for v in res.new:
        vid = await conn.fetchval(
            """INSERT INTO vacancies (company_id, external_id, title, location, work_mode, department, url, posted_at)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8) RETURNING id""",
            company_id, v.external_id, v.title, v.location, v.work_mode, v.department, v.url, v.posted_at)
        await _new_version(conn, vid, run_id, v)
        events.append((vid, "new"))

    for ch in res.changed:
        await _touch_vacancy(conn, ch.existing.id, ch.fetched)
        await _new_version(conn, ch.existing.id, run_id, ch.fetched)
        events.append((ch.existing.id, "changed"))

    for ch in res.reopened:
        await _touch_vacancy(conn, ch.existing.id, ch.fetched)
        if ch.content_changed:
            await _new_version(conn, ch.existing.id, run_id, ch.fetched)
        events.append((ch.existing.id, "reopened"))

    if res.unchanged:
        await conn.execute(
            """UPDATE vacancies SET last_seen_at = now(), missed_runs = 0, first_missed_at = NULL
               WHERE id = ANY($1::bigint[])""", [c.existing.id for c in res.unchanged])

    if res.missed:
        await conn.execute(
            """UPDATE vacancies SET missed_runs = missed_runs + 1,
                      first_missed_at = COALESCE(first_missed_at, now())
               WHERE id = ANY($1::bigint[])""", [e.id for e in res.missed])

    if res.to_close:
        # closing time = the first run that did not see the vacancy (not the confirming one)
        await conn.execute(
            """UPDATE vacancies SET missed_runs = missed_runs + 1,
                      closed_at = COALESCE(first_missed_at, now())
               WHERE id = ANY($1::bigint[])""", [e.id for e in res.to_close])
        events.extend((e.id, "closed") for e in res.to_close)

    if events:
        await conn.executemany(
            """INSERT INTO vacancy_events (vacancy_id, company_id, run_id, type, notified_at)
               VALUES ($1, $2, $3::uuid, $4, CASE WHEN $5::boolean THEN now() END)""",
            [(vid, company_id, run_id, typ, baseline) for vid, typ in events])

    open_count = await conn.fetchval(
        "SELECT count(*) FROM vacancies WHERE company_id = $1 AND closed_at IS NULL", company_id)
    await conn.execute(
        """INSERT INTO company_daily_stats (company_id, day, open_count, new_count, closed_count)
           VALUES ($1, current_date, $2, $3, $4)
           ON CONFLICT (company_id, day) DO UPDATE SET
             open_count = EXCLUDED.open_count,
             new_count = company_daily_stats.new_count + EXCLUDED.new_count,
             closed_count = company_daily_stats.closed_count + EXCLUDED.closed_count""",
        company_id, open_count, len(res.new), len(res.to_close))

    return {"seen": res.fetched_count, "new": len(res.new), "closed": len(res.to_close),
            "changed": len(res.changed), "reopened": len(res.reopened), "open": open_count}


async def finish_item_and_check(conn: asyncpg.Connection, run_id: str, company_id: int, status: str, *,
                                error: Optional[str] = None, stats: Optional[dict] = None) -> Optional[str]:
    """Finish one item and detect the end of the run. MUST run inside a transaction.

    The run row is locked, so when the last two workers finish simultaneously they are
    serialised (READ COMMITTED: the second sees the first one's committed item) and exactly
    one of them observes 'no pending items' and gets the new run status back; others get None.
    """
    stats = stats or {}
    await conn.execute(
        """UPDATE scan_run_items SET status = $3, error = $4, vacancies_seen = $5,
                  new_count = $6, closed_count = $7, finished_at = now()
           WHERE run_id = $1::uuid AND company_id = $2 AND status = 'pending'""",
        run_id, company_id, status, error, stats.get("seen"), stats.get("new"), stats.get("closed"))

    # FOR NO KEY UPDATE, not FOR UPDATE: this transaction (and every other worker's) already holds FOR KEY SHARE
    # on the run row, taken by the foreign keys of the vacancy events/versions it wrote. FOR UPDATE conflicts with
    # those and two finishing workers deadlock; FOR NO KEY UPDATE does not, but still excludes itself.
    run = await conn.fetchrow("SELECT status FROM scan_runs WHERE id = $1::uuid FOR NO KEY UPDATE", run_id)
    if run is None or run["status"] != "running":
        return None
    pending = await conn.fetchval(
        "SELECT count(*) FROM scan_run_items WHERE run_id = $1::uuid AND status = 'pending'", run_id)
    if pending:
        return None
    failed = await conn.fetchval(
        "SELECT count(*) FROM scan_run_items WHERE run_id = $1::uuid AND status = 'failed'", run_id)
    new_status = "partial" if failed else "completed"
    await conn.execute("UPDATE scan_runs SET status = $2, finished_at = now() WHERE id = $1::uuid",
                       run_id, new_status)
    return new_status
