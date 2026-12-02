import unittest

from kvak_common.models import ExistingVacancy, Vacancy
from kvak_common.reconcile import reconcile, suspicious_reason


def vac(ext_id, desc="text", title=None):
    return Vacancy(external_id=ext_id, title=title or f"Job {ext_id}", url=f"http://x/{ext_id}", description=desc)


def known(ext_id, desc="text", *, closed=False, missed=0, vid=None, title=None):
    v = vac(ext_id, desc, title)
    return ExistingVacancy(id=vid or int(ext_id), external_id=ext_id, content_hash=v.content_hash(),
                           closed=closed, missed_runs=missed)


class ReconcileTest(unittest.TestCase):
    def test_everything_new_on_empty_db(self):
        r = reconcile([], [vac("1"), vac("2")])
        self.assertEqual([v.external_id for v in r.new], ["1", "2"])
        self.assertEqual(r.fetched_count, 2)

    def test_unchanged(self):
        r = reconcile([known("1")], [vac("1")])
        self.assertEqual(len(r.unchanged), 1)
        self.assertFalse(r.new or r.changed or r.reopened or r.missed or r.to_close)

    def test_changed_content(self):
        r = reconcile([known("1", "old")], [vac("1", "new")])
        self.assertEqual(len(r.changed), 1)
        self.assertTrue(r.changed[0].content_changed)

    def test_whitespace_only_change_is_not_a_change(self):
        r = reconcile([known("1", "a b")], [vac("1", "a   b\n")])
        self.assertEqual(len(r.unchanged), 1)

    def test_reopened_keeps_content_changed_flag(self):
        same = reconcile([known("1", closed=True)], [vac("1")])
        self.assertEqual(len(same.reopened), 1)
        self.assertFalse(same.reopened[0].content_changed)
        diff = reconcile([known("1", "old", closed=True)], [vac("1", "new")])
        self.assertTrue(diff.reopened[0].content_changed)

    def test_first_miss_is_only_counted(self):
        r = reconcile([known("1", missed=0)], [], miss_threshold=2)
        self.assertEqual([e.external_id for e in r.missed], ["1"])
        self.assertEqual(r.to_close, [])

    def test_second_miss_closes(self):
        r = reconcile([known("1", missed=1)], [], miss_threshold=2)
        self.assertEqual([e.external_id for e in r.to_close], ["1"])

    def test_threshold_one_closes_immediately(self):
        r = reconcile([known("1", missed=0)], [], miss_threshold=1)
        self.assertEqual(len(r.to_close), 1)

    def test_already_closed_absent_vacancy_is_ignored(self):
        r = reconcile([known("1", closed=True)], [])
        self.assertFalse(r.missed or r.to_close)

    def test_duplicates_in_response_are_collapsed(self):
        r = reconcile([], [vac("1"), vac("1", "other")])
        self.assertEqual(len(r.new), 1)
        self.assertEqual(r.new[0].description, "text")     # first wins

    def test_mixed_scenario(self):
        existing = [known("1"), known("2", "old"), known("3", closed=True), known("4", missed=1), known("5")]
        fetched = [vac("1"), vac("2", "new"), vac("3"), vac("6")]
        r = reconcile(existing, fetched, miss_threshold=2)
        self.assertEqual([c.existing.external_id for c in r.unchanged], ["1"])
        self.assertEqual([c.existing.external_id for c in r.changed], ["2"])
        self.assertEqual([c.existing.external_id for c in r.reopened], ["3"])
        self.assertEqual([v.external_id for v in r.new], ["6"])
        self.assertEqual({e.external_id for e in r.to_close}, {"4"})
        self.assertEqual({e.external_id for e in r.missed}, {"5"})
        self.assertEqual(r.fetched_count, 4)


class SuspiciousTest(unittest.TestCase):
    def test_empty_after_nonempty_is_suspicious(self):
        self.assertIn("empty", suspicious_reason(0, 30))

    def test_empty_on_first_run_is_fine(self):
        self.assertIsNone(suspicious_reason(0, 0))

    def test_big_drop_is_suspicious(self):
        self.assertIn("drop", suspicious_reason(4, 20))

    def test_normal_fluctuation_is_fine(self):
        self.assertIsNone(suspicious_reason(18, 20))
        self.assertIsNone(suspicious_reason(10, 20))     # exactly at the boundary is allowed

    def test_small_boards_are_not_checked_for_drops(self):
        self.assertIsNone(suspicious_reason(0 + 1, 3))

    def test_accepted_after_repeated_observations(self):
        self.assertIsNotNone(suspicious_reason(0, 30, streak=1, max_streak=2))
        self.assertIsNone(suspicious_reason(0, 30, streak=2, max_streak=2))


if __name__ == "__main__":
    unittest.main()
