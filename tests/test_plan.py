import json
import unittest
from pathlib import Path
from unittest.mock import patch

from copilot.plan import download_job, search_jobs
from copilot.prts import JobSummary, PrtsError, QueryResult

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "data" / "operators.json"
STAGES = ROOT / "data" / "stages.json"
BOX = ROOT / "samples" / "box_demo.json"


def summary(job_id: int, opers: list[str]) -> JobSummary:
    content = json.dumps({
        "stage_name": "main_01-07",
        "doc": {"title": f"作业 {job_id}"},
        "opers": [{"name": name} for name in opers],
        "groups": [],
    }, ensure_ascii=False)
    return JobSummary.from_api({"id": job_id, "content": content, "rating_level": 5, "views": 10})


@unittest.skipUnless(TABLE.exists() and STAGES.exists() and BOX.exists(), "缺少数据文件")
class SearchJobsTest(unittest.TestCase):
    def _run(self, items):
        with patch("copilot.plan.query", return_value=QueryResult(items=items, page=1, total=len(items), has_next=False)):
            return search_jobs("1-7", BOX, table_path=TABLE, stages_path=STAGES)

    def test_direct_requires_full_coverage(self):
        found = self._run([summary(1, ["桃金娘"]), summary(2, ["桃金娘", "能天使"])])
        self.assertEqual([c.summary.id for c in found.direct], [1])
        self.assertEqual(found.closest.summary.id, 1)
        self.assertEqual(found.total, 2)

    def test_one_missing_is_borrowable(self):
        found = self._run([summary(2, ["桃金娘", "能天使"])])
        self.assertEqual(found.direct, [])
        self.assertEqual([c.summary.id for c in found.borrowable], [2])
        self.assertEqual(found.borrowable[0].problems, 1)
        self.assertEqual(found.borrowable[0].problem_names(), "能天使")

    def test_two_missing_is_not_borrowable(self):
        found = self._run([summary(3, ["桃金娘", "能天使", "夜莺"])])
        self.assertEqual(found.borrowable, [])
        self.assertEqual(found.closest.problems, 2)

    def test_stage_resolution(self):
        found = self._run([])
        self.assertEqual(found.stage.stage_id, "main_01-07")
        self.assertEqual(found.direct, [])

    def test_download_rejects_wrong_job_stage_difficulty_and_empty_actions(self):
        found = self._run([summary(1, ["桃金娘"])])
        valid = {"stage_name": "main_01-07", "difficulty": 1, "actions": [{"type": "SpeedUp"}]}
        for job_id, change in ((2, {}), (1, {"stage_name": "main_04-01"}),
                               (1, {"difficulty": 2}), (1, {"actions": []})):
            value = JobSummary.from_api({"id": job_id, "content": {**valid, **change}})
            with self.subTest(job_id=job_id, change=change), patch("copilot.prts.get", return_value=value):
                with self.assertRaises(PrtsError):
                    download_job(found.direct[0], found.stage)

    def test_all_missing_has_no_direct(self):
        found = self._run([summary(3, ["能天使", "星熊", "艾雅法拉"])])
        self.assertEqual(found.direct, [])
        # 样例 box 有星熊、艾雅法拉，没有能天使
        self.assertEqual(found.closest.missing, 1)
        self.assertEqual(found.closest.missing_names(), "能天使")

    def test_unknown_stage_raises(self):
        with self.assertRaises(ValueError):
            search_jobs("不存在的关卡", BOX, table_path=TABLE, stages_path=STAGES)


if __name__ == "__main__":
    unittest.main()
