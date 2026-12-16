import json
import unittest
from pathlib import Path
from unittest.mock import patch

from copilot.candidates import rank
from copilot.operators import load_table
from copilot.prts import JobSummary, query
from copilot.roster import Owned, Roster

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "data" / "operators.json"


def _api_item(job_id: int, opers: list[str], stage: str = "main_01-07", rating: int = 5) -> dict:
    content = json.dumps(
        {
            "stage_name": stage,
            "doc": {"title": f"作业 {job_id}"},
            "opers": [{"name": name, "skill": 1} for name in opers],
            "groups": [],
        },
        ensure_ascii=False,
    )
    return {
        "id": job_id,
        "content": content,
        "views": 100,
        "rating_level": rating,
        "rating_ratio": 1.0,
        "like": 3,
        "uploader": "tester",
        "upload_time": "2026-12-02T00:00:00",
    }


class JobSummaryTest(unittest.TestCase):
    def test_parse_content(self):
        summary = JobSummary.from_api(_api_item(1, ["桃金娘", "能天使"]))
        self.assertEqual(summary.stage_name, "main_01-07")
        self.assertEqual(summary.title, "作业 1")
        self.assertEqual(summary.squad_size, 2)
        self.assertEqual([o.name for o in summary.to_job().opers], ["桃金娘", "能天使"])

    def test_bad_content_json_is_tolerated(self):
        item = {"id": 2, "content": "not json"}
        summary = JobSummary.from_api(item)
        self.assertEqual(summary.stage_name, "")
        self.assertEqual(summary.squad_size, 0)


class QueryTest(unittest.TestCase):
    @patch("copilot.prts._request_json")
    def test_query_filters_wrong_stage(self, request):
        request.return_value = {
            "page": 1,
            "total": 2,
            "has_next": False,
            "data": [_api_item(1, ["桃金娘"], "main_01-07"), _api_item(2, ["桃金娘"], "main_01-08")],
        }
        result = query("main_01-07")
        self.assertEqual([item.id for item in result.items], [1])
        self.assertEqual(result.total, 2)


@unittest.skipUnless(TABLE.exists(), "缺少干员主数据")
class RankTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = load_table(TABLE)
        cls.roster = Roster([Owned("桃金娘", elite=2, level=60), Owned("能天使", elite=2, level=60)])

    def test_fewer_missing_first(self):
        full = JobSummary.from_api(_api_item(10, ["桃金娘"], rating=3))
        partial = JobSummary.from_api(_api_item(11, ["桃金娘", "艾雅法拉"], rating=10))
        ranked = rank([partial, full], self.roster, self.table)
        self.assertEqual(ranked[0].summary.id, 10)
        self.assertEqual(ranked[0].missing, 0)
        self.assertEqual(ranked[1].missing, 1)
        self.assertEqual(ranked[1].missing_names(), "艾雅法拉")

    def test_rating_breaks_ties(self):
        low = JobSummary.from_api(_api_item(20, ["桃金娘"], rating=2))
        high = JobSummary.from_api(_api_item(21, ["桃金娘"], rating=9))
        ranked = rank([low, high], self.roster, self.table)
        self.assertEqual([c.summary.id for c in ranked], [21, 20])


if __name__ == "__main__":
    unittest.main()
