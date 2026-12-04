"""Integration tests for the SQL of the watchdog health checks and of the bot's /deletedata. Needs a real
PostgreSQL (see test_repo_db.py); TRUNCATEs the tables it uses."""
import os
import unittest

import asyncpg

from kvak_common.migrate import apply_migrations


@unittest.skipUnless(os.environ.get("RUN_INTEGRATION") == "1", "set RUN_INTEGRATION=1 and DATABASE_URL")
class MonitoringIntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.pool = await asyncpg.create_pool(os.environ["DATABASE_URL"], min_size=1, max_size=4)
        async with self.pool.acquire() as conn:
            await apply_migrations(conn)
            await conn.execute(
                """TRUNCATE alerts, feedback, digest_deliveries, subscribers, vacancy_events, vacancy_versions,
                            vacancies, scan_run_items, scan_runs, company_daily_stats, companies
                   RESTART IDENTITY CASCADE""")

    async def asyncTearDown(self):
        await self.pool.close()

    async def test_health_gather_and_sync(self):
        from watchdog import health
        async with self.pool.acquire() as conn:
            ok = await conn.fetchval(
                """INSERT INTO companies (name, ats_type, board_token, last_ok_at)
                   VALUES ('Fine', 'lever', 'fine', now()) RETURNING id""")
            bad = await conn.fetchval(
                """INSERT INTO companies (name, ats_type, board_token, status, created_at)
                   VALUES ('Broken', 'lever', 'broken', 'degraded', now() - interval '2 days') RETURNING id""")
            await conn.execute(
                """INSERT INTO companies (name, ats_type, board_token, created_at)
                   VALUES ('Silent', 'lever', 'silent', now() - interval '7 hours')""")
            await conn.execute(
                """INSERT INTO companies (name, ats_type, board_token, status, created_at)
                   VALUES ('Off', 'lever', 'off', 'disabled', now() - interval '7 days')""")
            old = await conn.fetchval(
                """INSERT INTO scan_runs (total, status, started_at, finished_at, notified_at, digest_failed)
                   VALUES (2, 'partial', now() - interval '3 hours', now() - interval '3 hours',
                           now() - interval '3 hours', 4) RETURNING id""")
            await conn.execute(
                """INSERT INTO scan_run_items (run_id, company_id, status, error, finished_at)
                   VALUES ($1, $2, 'failed', 'suspicious: 0 vacancies', now() - interval '3 hours'),
                          ($1, $3, 'done', NULL, now() - interval '3 hours')""", old, bad, ok)
            await conn.execute(   # the latest run: finished, digest not sent for 20 minutes
                """INSERT INTO scan_runs (total, status, started_at, finished_at)
                   VALUES (2, 'completed', now() - interval '25 minutes', now() - interval '20 minutes')""")

        facts = await health.gather(self.pool)
        self.assertEqual((facts.last_run_total, facts.last_run_failed, facts.stuck_digests), (2, 0, 1))
        self.assertEqual((facts.digest_failed, facts.stats_checked), (4, False))
        self.assertEqual([c["name"] for c in facts.companies], ["Broken", "Silent"])
        self.assertEqual(facts.companies[0]["error"], "suspicious: 0 vacancies")

        problems = health.evaluate(facts)
        self.assertEqual(set(problems), {f"company:{bad}", "company:3", "digest:stuck", "digest:failed"})
        sent = []

        async def notify(text):
            sent.append(text)
        await health.sync(self.pool, notify, problems)
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM alerts"), 4)
        await health.sync(self.pool, notify, problems)
        self.assertEqual(len(sent), 1)
        await health.sync(self.pool, notify, {})
        self.assertIn("Починилось", sent[-1])
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM alerts"), 0)

    async def test_bot_delete_data(self):
        from bot.main import delete_data

        class TG:
            calls = []

            async def call(self, method, **kw):
                self.calls.append((method, kw))

            async def send_message(self, *a, **kw):
                return {"message_id": 1}
        async with self.pool.acquire() as conn:
            for chat, ctype in ((2, "private"), (-10, "group"), (3, "private")):
                await conn.execute("INSERT INTO subscribers (chat_id, chat_type) VALUES ($1, $2)", chat, ctype)
            run = await conn.fetchval("INSERT INTO scan_runs (total) VALUES (0) RETURNING id")
            await conn.execute("INSERT INTO digest_deliveries (run_id, chat_id) VALUES ($1, 2), ($1, -10), ($1, 3)", run)
            await conn.execute(
                """INSERT INTO feedback (chat_id, chat_type, user_id, language, text, admin_message_id) VALUES
                   (2, 'private', 2, 'ru', 'a', 50), (-10, 'group', 2, 'ru', 'b', 51),
                   (-10, 'group', 3, 'ru', 'c', 52), (3, 'private', 3, 'ru', 'd', NULL)""")
        tg = TG()
        self.assertTrue(await delete_data(self.pool, tg, {"id": 2, "type": "private"}, 2, admin_chat=1))
        self.assertEqual(sorted(r[0] for r in await self.pool.fetch("SELECT chat_id FROM subscribers")), [-10, 3])
        self.assertEqual(sorted(r[0] for r in await self.pool.fetch("SELECT text FROM feedback")), ["c", "d"])
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM digest_deliveries WHERE chat_id = 2"), 0)
        self.assertEqual(sorted(kw["message_id"] for _, kw in tg.calls), [50, 51])
        self.assertFalse(await delete_data(self.pool, tg, {"id": 2, "type": "private"}, 2, admin_chat=1))
        # a group: its subscription and only the sender's own feedback
        self.assertTrue(await delete_data(self.pool, tg, {"id": -10, "type": "group"}, 4, admin_chat=None))
        self.assertEqual([r[0] for r in await self.pool.fetch("SELECT chat_id FROM subscribers")], [3])
        self.assertEqual(sorted(r[0] for r in await self.pool.fetch("SELECT text FROM feedback")), ["c", "d"])

    async def test_bot_subscribe_source_and_admin_stats(self):
        from bot.main import admin_stats, subscribe, unsubscribe
        await self.pool.execute("TRUNCATE vacancy_clicks")
        self.assertTrue(await subscribe(self.pool, {"id": 5, "type": "private"}, "en", "threads"))
        await unsubscribe(self.pool, 5)
        self.assertTrue(await subscribe(self.pool, {"id": 5, "type": "private"}, "en", "site"))   # the first tag stays
        await subscribe(self.pool, {"id": 6, "type": "private"}, "ru", None)
        self.assertEqual(await self.pool.fetchval("SELECT source FROM subscribers WHERE chat_id = 5"), "threads")
        text = await admin_stats(self.pool)
        self.assertIn("threads: 1 · +1", text)
        self.assertIn("без метки: 1 · +1", text)
        self.assertIn("Подписчики: 2", text)


if __name__ == "__main__":
    unittest.main()
