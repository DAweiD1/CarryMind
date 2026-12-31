"""Exercise the portable skill on synthetic libraries only."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
import runpy

import omnirealm as cm

skill = runpy.run_path(str(Path(__file__).parent / "skills/omnirealm-capture/scripts/capture.py"))


class CaptureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lib = Path(temp.name).resolve() / "测试库"
        cm.create_library(self.lib)
        self.item = dict(kind="决定", topic="夜间场次", source="虚构纪要第二段",
                         summary="晚场推迟一小时", scope="本场")
        self.root, self.queue = skill["locate"](self.lib)

    def test_review_has_no_side_effects(self):
        before = cm.inventory(self.lib)
        self.assertEqual([], skill["review"](self.root, self.queue)["pending"])
        self.assertEqual(before, cm.inventory(self.lib))
        with self.assertRaises(ValueError):
            skill["add"](self.root, self.queue, dict(self.item, source=""))
        self.assertFalse(self.queue.exists())

    def test_concurrent_retries_and_conflict(self):
        def submit(_):
            return skill["add"](self.root, self.queue, self.item)["result"]
        with ThreadPoolExecutor(4) as pool:
            outcomes = list(pool.map(submit, range(10)))
        self.assertEqual(1, outcomes.count("created"))
        self.assertEqual(9, outcomes.count("existing"))
        before = cm.inventory(self.lib)
        change = dict(self.item, summary="晚场取消")
        self.assertEqual("compare", skill["add"](self.root, self.queue, change)["result"])
        self.assertEqual(1, len(skill["review"](self.root, self.queue)["pending"]))
        self.assertEqual(before, cm.inventory(self.lib))
        self.assertEqual([], cm.check_library(self.lib))

    def test_review_excludes_completed_and_reports_damaged(self):
        path = self.lib / skill["add"](self.root, self.queue, self.item)["path"]
        path.write_text(path.read_text().replace('status: "inbox"', 'status: "archived"'))
        (self.queue / "格式异常.md").write_text("格式异常")
        report = skill["review"](self.root, self.queue)
        self.assertEqual(1, report["archived"])
        self.assertEqual([], report["pending"])
        self.assertEqual(1, len(report["invalid"]))
        self.assertEqual("compare", skill["add"](self.root, self.queue, self.item)["result"])

    def test_both_layouts_and_ambiguous_inbox(self):
        other = self.lib / ("01 常规知识" if self.queue.relative_to(self.lib).parts[0] == "00 收件箱" else ".")
        other.mkdir(exist_ok=True)
        second = other / "00 收件箱"
        second.mkdir()
        with self.assertRaises(ValueError):
            skill["locate"](self.lib)
        second.rmdir()
        self.queue.parents[1].rename(second)
        self.assertEqual(second, skill["locate"](self.lib)[1].parents[1])

    def test_external_link(self):
        self.queue.symlink_to(self.lib.parent)
        with self.assertRaises(ValueError):
            skill["locate"](self.lib)
