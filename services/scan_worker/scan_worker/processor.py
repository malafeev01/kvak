"""Handles one `scan.company` message: fetch -> sanity check -> reconcile -> write -> finish item."""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

import asyncpg

from libs.common.kvak_common.config import Settings
from libs.common.kvak_common.messages import (RUN_COMPLETED_QUEUE, SCAN_COMPANY_RETRY_QUEUE,
                                      RunCompleted, ScanCompany)
from libs.common.kvak_common.models import Company
from libs.common.kvak_common.reconcile import reconcile, suspicious_reason

from . import repo
from .adapters import get_adapter
from .adapters.base import PermanentAdapterError

log = logging.getLogger("scan_worker")

Publish = Callable[[str, bytes], Awaitable[None]]


class ScanProcessor:
    def __init__(self, pool: asyncpg.Pool, http, settings: Settings, publish: Publish) -> None:
        self.pool, self.http, self.settings, self.publish = pool, http, settings, publish

    async def handle(self, body: bytes) -> None:
        msg = ScanCompany.from_bytes(body)           # InvalidMessage -> DLQ (see broker.start_consumer)

        async with self.pool.acquire() as conn:
            attempts = await repo.claim_item(conn, msg.run_id, msg.company_id)
            company_row = await repo.load_company(conn, msg.company_id) if attempts else None
        if attempts is None:
            log.info("skip stale/duplicate message run=%s company=%s", msg.run_id, msg.company_id)
            return
        if company_row is None or company_row["status"] == "disabled":
            await self._finish(msg, "failed", error="company missing or disabled")
            return

        company = Company(company_row["id"], company_row["name"], company_row["ats_type"],
                          company_row["ats_region"], company_row["board_token"])
        if company.ats_type in self.settings.disabled_ats:
            await self._finish(msg, "failed", error=f"ats '{company.ats_type}' is disabled (DISABLED_ATS)")
            return
        try:
            vacancies = await get_adapter(company.ats_type).fetch(self.http, company)
        except Exception as e:                       # network, HTTP 5xx, parse errors, 404 ...
            await self._on_fetch_error(msg, company, attempts, e)
            return
        await asyncio.sleep(self.settings.host_delay_seconds)   # simple politeness; per-host limiter comes later

        fetched_count = len({v.external_id for v in vacancies})
        reason = suspicious_reason(fetched_count, company_row["last_count"], company_row["suspicious_streak"],
                                   drop_ratio=self.settings.drop_ratio,
                                   max_streak=self.settings.max_suspicious_streak)
        if reason:
            log.warning("[%s] suspicious response, not applied: %s", company.name, reason)
            await self._finish(msg, "failed", error=f"suspicious: {reason}", company_update=(
                "UPDATE companies SET status='degraded', suspicious_streak = suspicious_streak + 1, "
                "last_polled_at = now() WHERE id = $1"))
            return

        await self._apply(msg, company, company_row, vacancies)

    # ------------------------------------------------------------------ helpers
    async def _apply(self, msg: ScanCompany, company: Company, company_row, vacancies) -> None:
        baseline = company_row["last_ok_at"] is None
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                existing = await repo.load_existing(conn, company.id)
                res = reconcile(existing, vacancies, self.settings.miss_threshold)
                stats = await repo.apply_reconciliation(conn, company.id, msg.run_id, res, baseline=baseline)
                await conn.execute(
                    """UPDATE companies SET status='active', suspicious_streak=0, last_polled_at=now(),
                              last_ok_at=now(), last_count=$2 WHERE id=$1""", company.id, stats["seen"])
                run_status = await repo.finish_item_and_check(conn, msg.run_id, company.id, "done", stats=stats)
        log.info("[%s] seen=%d new=%d changed=%d reopened=%d closed=%d%s", company.name, stats["seen"],
                 stats["new"], stats["changed"], stats["reopened"], stats["closed"],
                 " (baseline, no notifications)" if baseline else "")
        if run_status:
            await self._publish_completed(msg.run_id)

    async def _on_fetch_error(self, msg: ScanCompany, company: Company, attempts: int, exc: Exception) -> None:
        permanent = isinstance(exc, PermanentAdapterError)
        if not permanent and attempts < self.settings.max_attempts:
            log.warning("[%s] attempt %d/%d failed (%s), retry later", company.name, attempts,
                        self.settings.max_attempts, exc)
            await self.publish(SCAN_COMPANY_RETRY_QUEUE, msg.to_bytes())    # item stays 'pending'
            return
        log.error("[%s] giving up after %d attempt(s): %s", company.name, attempts, exc)
        await self._finish(msg, "failed", error=f"{type(exc).__name__}: {exc}"[:500], company_update=(
            "UPDATE companies SET last_polled_at = now() WHERE id = $1"))

    async def _finish(self, msg: ScanCompany, status: str, *, error: str, company_update: str | None = None) -> None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                if company_update:
                    await conn.execute(company_update, msg.company_id)
                run_status = await repo.finish_item_and_check(conn, msg.run_id, msg.company_id, status, error=error)
        if run_status:
            await self._publish_completed(msg.run_id)

    async def _publish_completed(self, run_id: str) -> None:
        """Published AFTER the commit. If this fails, the watchdog re-publishes runs whose
        completion_published_at is still NULL."""
        await self.publish(RUN_COMPLETED_QUEUE, RunCompleted(run_id).to_bytes())
        await self.pool.execute("UPDATE scan_runs SET completion_published_at = now() WHERE id = $1::uuid", run_id)
        log.info("run %s finished", run_id)
