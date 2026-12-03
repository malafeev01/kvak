import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone

from kvak_common.public_stats import (ROLES, SENIORITY, OTHER_ROLE, UNSPECIFIED_SENIORITY, build_public_stats, classify,
                                      collect_public_stats)

NOW = datetime(2026, 12, 3, 15, 0)       # Cyprus local time, naive
COMPANIES = [
    {"id": 1, "name": "Frogsoft", "city": "Limassol", "domain": "devtools"},
    {"id": 2, "name": "Pond Games", "city": None, "domain": "gamedev"},
]


def vac(company_id=1, title="Python Developer", location="Limassol, CY", work_mode=None, days_ago=1.0,
        closed_days_ago=None, fresh=True, description=""):
    seen = NOW - timedelta(days=days_ago)
    return {"company_id": company_id, "title": title, "location": location, "work_mode": work_mode,
            "url": "https://example.com/job", "first_seen_at": seen.replace(tzinfo=timezone.utc), "seen_local": seen,
            "closed_local": None if closed_days_ago is None else NOW - timedelta(days=closed_days_ago),
            "fresh": fresh, "description": description}


class ClassifyTest(unittest.TestCase):
    def test_roles(self):
        cases = {
            "Senior Python Developer": "backend", "Frontend Engineer (React)": "frontend",
            "QA Automation Engineer": "qa", "Senior DevOps Engineer": "devops", "iOS Developer": "mobile",
            "Data Scientist": "data", "Unity Developer": "gamedev", "Game Designer": "gamedev",
            "Product Manager": "product", "Business Analyst": "analyst", "Talent Acquisition Partner": "hr",
            "Compliance Officer": "finance", "Full Stack Developer": "fullstack", "UX/UI Designer": "design",
            "Customer Support Agent": "support", "Software Engineer": "dev", "Office Manager": "office",
            "С++ Development": "backend", "Embedded Linux Engineer": "embedded", "Solutions Architect": "presales",
            "Technical Account Manager": "presales", "Drivers Verification Group Lead": "operations",
            "Head of Engineering": "leadership", "Engineering Manager": "leadership", "PR & Event Manager": "marketing",
            "Lead Software Engineer (Gameplay)": "gamedev", "Infra / IT Engineer": "devops", "Art Director": "design",
            "Executive Assistant": "office", "Ubuntu Kernel Engineer": "embedded", "Nurse": "other",
            "Fraud Prevention Specialist": "operations", "Payments Authorization Specialist": "finance",
        }
        for title, role in cases.items():
            self.assertEqual(classify(ROLES, title, OTHER_ROLE)[0], role, title)

    def test_seniority(self):
        cases = {"Senior Backend Engineer": "senior", "Team Lead, Backend": "lead", "Junior QA": "junior",
                 "Middle PHP Developer": "middle", "Marketing Intern": "intern", "Backend Engineer": "unspecified"}
        for title, level in cases.items():
            self.assertEqual(classify(SENIORITY, title, UNSPECIFIED_SENIORITY)[0], level, title)


class BuildStatsTest(unittest.TestCase):
    def build(self, rows):
        return build_public_stats(rows, COMPANIES, NOW)

    def test_only_relevant_vacancies_count(self):
        s = self.build([vac(), vac(location="Remote USA", work_mode="remote"), vac(location="Berlin")])
        self.assertEqual(s["totals"]["open"], 1)

    def test_baseline_vacancies_are_open_but_not_new(self):
        s = self.build([vac(fresh=False), vac(days_ago=0.1)])
        t = s["totals"]
        self.assertEqual((t["open"], t["new_today"], t["new_7d"]), (2, 1, 1))
        self.assertEqual(len(s["latest"]), 1)

    def test_daily_series_covers_30_days_and_counts_closings(self):
        s = self.build([vac(days_ago=2), vac(days_ago=10, closed_days_ago=2, fresh=False)])
        self.assertEqual(len(s["daily"]), 30)
        day = {d["day"]: d for d in s["daily"]}[(NOW - timedelta(days=2)).date().isoformat()]
        self.assertEqual((day["new"], day["closed"]), (1, 1))
        self.assertEqual(s["daily"][-1]["day"], NOW.date().isoformat())

    def test_lifetime_uses_fresh_closed_vacancies_only(self):
        rows = [vac(days_ago=12, closed_days_ago=10), vac(days_ago=20, closed_days_ago=10),
                vac(days_ago=60, closed_days_ago=1, fresh=False)]
        lt = self.build(rows)["lifetime"]
        self.assertEqual(lt["sample"], 2)
        self.assertEqual(lt["median_days"], 6.0)
        self.assertEqual(lt["closed_within_7d"], 50.0)
        self.assertEqual(sum(b["count"] for b in lt["buckets"]), 2)

    def test_heatmap_weekday_and_hour(self):
        seen = datetime(2026, 12, 1, 10, 30)   # Tuesday
        row = vac() | {"seen_local": seen}
        cells = self.build([row])["heatmap"]["cells"]
        self.assertEqual(cells[1][10], 1)

    def test_breakdowns(self):
        rows = [vac(title="Senior Python Developer", description="We use Go and PostgreSQL, Kubernetes"),
                vac(company_id=2, title="Unity Developer", location="Remote, Europe", work_mode="remote"),
                vac(title="Frontend Engineer", location="Nicosia, Cyprus", work_mode="hybrid",
                    description="React, TypeScript. Go to our site to apply")]
        s = self.build(rows)
        tech = {t["name"]: t["count"] for t in s["tech"]}
        self.assertEqual(tech["Go"], 1)              # "Go to our site" is not the language
        self.assertEqual(tech["SQL"], 1)
        self.assertEqual(tech["React"], 1)
        cities = {c["key"]: c["count"] for c in s["cities"]}
        self.assertEqual(cities, {"limassol": 1, "nicosia": 1, "remote": 1})
        modes = {m["key"]: m["count"] for m in s["work_modes"]}
        self.assertEqual((modes["remote"], modes["hybrid"], modes["onsite"]), (1, 1, 1))
        self.assertEqual(s["companies"][0], {"name": "Frogsoft", "domain": "devtools", "open": 2, "new_7d": 2,
                                             "new_30d": 2})
        self.assertEqual(s["totals"]["companies_hiring"], 2)

    def test_empty_database(self):
        s = self.build([])
        self.assertEqual(s["totals"]["open"], 0)
        self.assertEqual(s["lifetime"], {"sample": 0})
        self.assertEqual(s["roles"], [])


class FakeConn:
    async def fetch(self, sql, *args):
        return COMPANIES if "FROM companies" in sql else [vac(), vac(location="Remote USA", work_mode="remote")]

    async def fetchval(self, sql, *args):
        return NOW if "AT TIME ZONE" in sql else datetime(2026, 12, 3, 12, 50, tzinfo=timezone.utc)


class FakePool:
    def acquire(self):
        class _Ctx:
            async def __aenter__(self):
                return FakeConn()

            async def __aexit__(self, *exc):
                return False
        return _Ctx()


class CollectTest(unittest.TestCase):
    def test_collect_builds_json_ready_stats(self):
        s = asyncio.run(collect_public_stats(FakePool(), scan_interval_minutes=30))
        self.assertEqual(s["totals"]["open"], 1)
        self.assertEqual(s["last_scan_at"], "2026-12-03T12:50:00+00:00")
        json.dumps(s)        # export_stats writes it with the plain json module: nothing must need a custom encoder


if __name__ == "__main__":
    unittest.main()
