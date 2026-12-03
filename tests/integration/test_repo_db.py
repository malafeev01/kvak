"""Integration tests for the SQL layer. NOT run automatically: needs a real PostgreSQL.

    docker compose up -d postgres
    make test-integration

The tests TRUNCATE the tables of DATABASE_URL: use a throw-away database.
"""
import asyncio
import os
import unittest

import asyncpg

from kvak_common.migrate import apply_migrations
from kvak_common.models import Vacancy
from kvak_common.reconcile import reconcile
from scan_worker import repo


def vac(ext_id, desc="text"):
    return Vacancy(external_id=ext_id, title=f"Job {ext_id}", url=f"http://x/{ext_id}", description=desc)


@unittest.skipUnless(os.environ.get("RUN_INTEGRATION") == "1", "set RUN_INTEGRATION=1 and DATABASE_URL")
class RepoIntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.pool = await asyncpg.create_pool(os.environ["DATABASE_URL"], min_size=1, max_size=6)
        async with self.pool.acquire() as conn:
            await apply_migrations(conn)
            await conn.execute(
                """TRUNCATE vacancy_events, vacancy_versions, vacancies, scan_run_items, scan_runs,
                            company_daily_stats, companies RESTART IDENTITY CASCADE""")
            self.company_id = await conn.fetchval(
                "INSERT INTO companies (name, ats_type, board_token) VALUES ('Acme','greenhouse','acme') RETURNING id")

    async def asyncTearDown(self):
        await self.pool.close()

    async def new_run(self, company_ids):
        async with self.pool.acquire() as conn:
            run_id = await conn.fetchval("INSERT INTO scan_runs (total) VALUES ($1) RETURNING id::text",
                                         len(company_ids))
            for cid in company_ids:
                await conn.execute("INSERT INTO scan_run_items (run_id, company_id) VALUES ($1::uuid, $2)",
                                   run_id, cid)
        return run_id

    async def scan(self, vacancies, *, baseline=False):
        run_id = await self.new_run([self.company_id])
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                existing = await repo.load_existing(conn, self.company_id)
                res = reconcile(existing, vacancies, miss_threshold=2)
                await repo.apply_reconciliation(conn, self.company_id, run_id, res, baseline=baseline)
        return run_id

    async def events(self, run_id):
        rows = await self.pool.fetch(
            """SELECT v.external_id, e.type, e.notified_at IS NOT NULL AS notified
               FROM vacancy_events e JOIN vacancies v ON v.id = e.vacancy_id
               WHERE e.run_id = $1::uuid ORDER BY v.external_id, e.type""", run_id)
        return [(r["external_id"], r["type"], r["notified"]) for r in rows]

    async def vacancy(self, ext_id):
        return await self.pool.fetchrow("SELECT * FROM vacancies WHERE external_id = $1", ext_id)

    async def test_vacancy_lifecycle(self):
        # run 1: baseline -> stored, events silent
        r1 = await self.scan([vac("A"), vac("B")], baseline=True)
        self.assertEqual(await self.events(r1), [("A", "new", True), ("B", "new", True)])

        # run 2: A changed, B same, C new
        r2 = await self.scan([vac("A", "changed"), vac("B"), vac("C")])
        self.assertEqual(await self.events(r2), [("A", "changed", False), ("C", "new", False)])
        versions = await self.pool.fetch(
            """SELECT valid_to FROM vacancy_versions ver JOIN vacancies v ON v.id = ver.vacancy_id
               WHERE v.external_id = 'A' ORDER BY ver.id""")
        self.assertEqual(len(versions), 2)
        self.assertIsNotNone(versions[0]["valid_to"])     # old version closed
        self.assertIsNone(versions[1]["valid_to"])        # exactly one current version

        # run 3: B missing once -> counted, still open
        await self.scan([vac("A", "changed"), vac("C")])
        b = await self.vacancy("B")
        self.assertEqual((b["missed_runs"], b["closed_at"] is None, b["first_missed_at"] is not None),
                         (1, True, True))

        # run 4: B missing twice -> closed, closing time = first miss
        r4 = await self.scan([vac("A", "changed"), vac("C")])
        self.assertEqual(await self.events(r4), [("B", "closed", False)])
        b = await self.vacancy("B")
        self.assertIsNotNone(b["closed_at"])
        self.assertEqual(b["closed_at"], b["first_missed_at"])

        # run 5: B is back -> reopened
        r5 = await self.scan([vac("A", "changed"), vac("B"), vac("C")])
        self.assertEqual(await self.events(r5), [("B", "reopened", False)])
        b = await self.vacancy("B")
        self.assertEqual((b["closed_at"], b["missed_runs"], b["first_missed_at"]), (None, 0, None))

        stats = await self.pool.fetchrow("SELECT * FROM company_daily_stats WHERE company_id = $1", self.company_id)
        self.assertEqual(stats["open_count"], 3)

    async def test_run_completion_is_detected_exactly_once(self):
        ids = [self.company_id]
        async with self.pool.acquire() as conn:
            for i in range(4):
                ids.append(await conn.fetchval(
                    "INSERT INTO companies (name, ats_type, board_token) VALUES ($1,'lever',$2) RETURNING id",
                    f"C{i}", f"c{i}"))
        run_id = await self.new_run(ids)

        async def finish(cid):
            async with self.pool.acquire() as conn:
                async with conn.transaction():
                    return await repo.finish_item_and_check(conn, run_id, cid, "done")

        results = await asyncio.gather(*(finish(c) for c in ids))
        self.assertEqual([r for r in results if r is not None], ["completed"])      # exactly one winner
        self.assertEqual(await self.pool.fetchval("SELECT status FROM scan_runs WHERE id = $1::uuid", run_id),
                         "completed")

    async def test_no_deadlock_when_workers_already_reference_the_run(self):
        # A worker writes rows that reference the run (vacancy events/versions: the foreign key takes FOR KEY SHARE
        # on the scan_runs row) and only then locks the run. Two workers doing that at the same time used to
        # deadlock with SELECT ... FOR UPDATE (seen in production).
        other = await self.pool.fetchval(
            "INSERT INTO companies (name, ats_type, board_token) VALUES ('B','lever','b') RETURNING id")
        run_id = await self.new_run([self.company_id, other])
        both_wrote = asyncio.Barrier(2)

        async def finish(cid, chat_id):
            async with self.pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute("INSERT INTO digest_deliveries (run_id, chat_id) VALUES ($1::uuid, $2)",
                                       run_id, chat_id)          # any FK to scan_runs takes the same lock
                    await both_wrote.wait()
                    return await repo.finish_item_and_check(conn, run_id, cid, "done")

        results = await asyncio.wait_for(asyncio.gather(finish(self.company_id, 1), finish(other, 2)), 30)
        self.assertEqual([r for r in results if r is not None], ["completed"])

    async def test_failed_item_makes_run_partial_and_duplicates_are_ignored(self):
        other = await self.pool.fetchval(
            "INSERT INTO companies (name, ats_type, board_token) VALUES ('B','lever','b') RETURNING id")
        run_id = await self.new_run([self.company_id, other])

        async def finish(cid, status):
            async with self.pool.acquire() as conn:
                async with conn.transaction():
                    return await repo.finish_item_and_check(conn, run_id, cid, status, error="boom")

        self.assertIsNone(await finish(self.company_id, "done"))
        self.assertEqual(await finish(other, "failed"), "partial")
        self.assertIsNone(await finish(other, "done"))          # duplicate delivery: no second completion
        async with self.pool.acquire() as conn:
            self.assertIsNone(await repo.claim_item(conn, run_id, other))   # stale message is skipped


if __name__ == "__main__":
    unittest.main()
