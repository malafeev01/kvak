import asyncio
import unittest
from datetime import datetime, timedelta, timezone

from watchdog.health import Facts, ago, evaluate, format_report, sync

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def facts(**kw):
    base = dict(now=NOW, last_finished=NOW - timedelta(minutes=20), last_run_total=50, last_run_failed=1)
    base.update(kw)
    return Facts(**base)


class EvaluateTest(unittest.TestCase):
    def test_all_good(self):
        self.assertEqual(evaluate(facts()), {})
        self.assertEqual(evaluate(Facts(now=NOW)), {})   # a fresh database: nothing finished yet

    def test_scans_stale(self):
        p = evaluate(facts(last_finished=NOW - timedelta(hours=2, minutes=5)))
        self.assertIn("2 ч 5 мин", p["scan:stale"])
        # an hour-long interval waits 4 intervals
        self.assertEqual(evaluate(facts(last_finished=NOW - timedelta(hours=3), scan_interval_minutes=60)), {})

    def test_stale_scans_hide_company_alerts(self):
        old = [{"id": 1, "name": "A", "status": "active", "last_ok_at": NOW - timedelta(days=1), "created_at": NOW}]
        self.assertEqual(set(evaluate(facts(last_finished=NOW - timedelta(hours=5), companies=old))), {"scan:stale"})
        self.assertIn("company:1", evaluate(facts(companies=old)))

    def test_failing_run(self):
        self.assertIn("25 из 50", evaluate(facts(last_run_failed=25))["scan:failing"])
        self.assertNotIn("scan:failing", evaluate(facts(last_run_failed=24)))

    def test_companies(self):
        rows = [
            {"id": 1, "name": "A&B", "status": "degraded", "last_ok_at": NOW, "created_at": NOW, "error": "suspicious: <0>"},
            {"id": 2, "name": "C", "status": "active", "last_ok_at": None, "created_at": NOW - timedelta(hours=7),
             "error": None},
            {"id": 3, "name": "D", "status": "active", "last_ok_at": NOW - timedelta(hours=1), "created_at": NOW},
        ]
        p = evaluate(facts(companies=rows))
        self.assertEqual(p["company:1"], "🟠 A&amp;B — degraded: suspicious: &lt;0&gt;")
        self.assertEqual(p["company:2"], "🟠 C — нет успешного обхода 7 ч")
        self.assertNotIn("company:3", p)

    def test_digest(self):
        self.assertIn("digest:stuck", evaluate(facts(stuck_digests=2)))
        self.assertIn("3", evaluate(facts(digest_failed=3, digest_failed_at=NOW - timedelta(hours=1)))["digest:failed"])
        self.assertEqual(evaluate(facts(digest_failed=3, digest_failed_at=NOW - timedelta(hours=7))), {})

    def test_stats(self):
        self.assertEqual(evaluate(facts(stats_checked=True, stats_modified=NOW - timedelta(minutes=6))), {})
        self.assertIn("40 мин", evaluate(facts(stats_checked=True, stats_modified=NOW - timedelta(minutes=40)))["site:stats"])
        self.assertIn("HTTP 403", evaluate(facts(stats_checked=True, stats_error="HTTP 403"))["site:stats"])

    def test_ago(self):
        self.assertEqual([ago(timedelta(minutes=m)) for m in (5, 60, 125, 3000)], ["5 мин", "1 ч", "2 ч 5 мин", "2 дн"])


class Pool:
    """The bits of asyncpg that sync() uses, over a dict."""
    def __init__(self, alerts=None):
        self.alerts = dict(alerts or {})

    async def fetch(self, sql, *a):
        return [{"key": k, "message": m} for k, m in self.alerts.items()]

    def acquire(self):
        pool = self

        class Conn:
            async def __aenter__(self): return self
            async def __aexit__(self, *e): return False
            def transaction(self): return self
            async def execute(self, sql, *a):
                if sql.startswith("INSERT"):
                    pool.alerts.setdefault(a[0], a[1])
                else:
                    for k in a[0]:
                        pool.alerts.pop(k)
        return Conn()


class SyncTest(unittest.TestCase):
    def test_reports_changes_once(self):
        pool, sent = Pool({"company:1": "🟠 A — degraded"}), []

        async def notify(text):
            sent.append(text)
        run = lambda current: asyncio.run(sync(pool, notify, current))
        text = run({"scan:stale": "🔴 Нет обходов"})
        self.assertEqual(text, "🚨 <b>Kvak: проблемы</b>\n🔴 Нет обходов\n\n✅ <b>Починилось</b>\nA — degraded")
        self.assertEqual(pool.alerts, {"scan:stale": "🔴 Нет обходов"})
        self.assertIsNone(run({"scan:stale": "🔴 Нет обходов уже дольше"}))   # still open: no new message
        self.assertEqual(len(sent), 1)

    def test_failed_send_stores_nothing(self):
        pool = Pool()

        async def notify(text):
            raise RuntimeError("telegram is down")
        with self.assertRaises(RuntimeError):
            asyncio.run(sync(pool, notify, {"scan:stale": "x"}))
        self.assertEqual(pool.alerts, {})

    def test_long_report_is_cut(self):
        text = format_report({f"company:{i}": "🟠 " + "x" * 100 for i in range(60)}, {})
        self.assertLess(len(text), 4096)
        self.assertRegex(text, r"… и ещё \d+$")


if __name__ == "__main__":
    unittest.main()
