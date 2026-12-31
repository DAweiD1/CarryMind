"""All fixtures are fictional. Only read and write temporary libraries."""
from datetime import date, timedelta
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

import omnirealm as cm

SKILLS = Path(__file__).parent / "skills"
lookup = runpy.run_path(str(SKILLS / "omnirealm-recall/scripts/recall.py"))["lookup"]
PROJECT = "04 项目/进行中"
PREF = "08 AI 长期记忆/回答偏好"
CORR = "08 AI 长期记忆/用户更正"


class RecallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "Library"
        cm.create_library(self.root)

    def note(self, section, title, body="正文", **updates):
        meta = dict(id=title, type="preference", status="confirmed", visibility="private",
                    scope="校刊", created="2020-01-01", valid_until="", supersedes="", source="虚构纪要")
        if section == PROJECT:
            meta.update(type="project", status="active")
        meta.update(updates)
        fields = "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in meta.items())
        path = self.root / section / (title + ".md")
        path.write_text(f"---\n{fields}---\n\n# {title}\n\n{body}\n", encoding="utf-8")
        return path

    def test_read_only_search_with_citation(self):
        path = self.note(PROJECT, "编辑部", "校刊定于五月交稿。", id="T-11")
        before = cm.inventory(self.root)
        result = lookup(self.root, [PROJECT, "04 项目"], "校刊 交稿")
        hit, = result["results"]
        self.assertEqual("T-11", hit["id"])
        self.assertEqual(hit["excerpt"], path.read_text().splitlines()[hit["line"] - 1])
        self.assertEqual(hit, lookup(self.root, [PROJECT], "交稿")["results"][0])
        self.assertEqual([], lookup(self.root, [PROJECT], "交稿 九月")["results"])
        self.assertEqual(before, cm.inventory(self.root))

    def test_memory_requires_match_and_confirmation(self):
        self.note(PREF, "可用", valid_until=date.today().isoformat())
        for status in ("pending", "withdrawn", "superseded", "expired", "draft"):
            self.note(PREF, status, status=status)
        self.note(PREF, "过期", valid_until=(date.today() - timedelta(days=1)).isoformat())
        self.note(PREF, "范围不同", scope="校刊投稿", supersedes="可用")
        self.note(PREF, "无证据", source="")
        self.note(PREF, "无效日期", valid_until="有空时")
        self.note(CORR, "更正", type="correction")
        hits = lookup(self.root, [PREF, CORR], "排版", scope="校刊")["results"]
        self.assertEqual(["更正", "可用"], [h["id"] for h in hits])
        with self.assertRaises(ValueError):
            lookup(self.root, [PREF], "可用")

    def test_replaced_even_after_withdrawal(self):
        self.note(PREF, "一代")
        self.note(PREF, "二代", supersedes="一代")
        self.note(PREF, "三代", supersedes="二代", status="withdrawn")
        self.assertEqual([], lookup(self.root, [PREF], scope="校刊")["results"])

    def test_drafts_and_profile(self):
        self.note(PROJECT, "展览", status="draft")
        self.note(PROJECT, "展览记录")
        hits = lookup(self.root, [PROJECT], "展览", limit=1)
        self.assertEqual("active", hits["results"][0]["status"])
        self.assertTrue(hits["more"])
        profiles = "08 AI 长期记忆/用户画像"
        self.note(profiles, "画像", "仅作导航", type="profile", status="active")
        self.note(profiles, "画像观察", "不能当偏好", type="observation", status="pending")
        hit, = lookup(self.root, [profiles], "画像")["results"]
        self.assertTrue(hit["navigation_only"])
        self.assertNotIn("excerpt", hit)

    def test_scope_boundaries_and_links(self):
        self.note(PROJECT, "不公开", visibility="restricted")
        self.note(PROJECT, "错放的记忆", type="preference")
        self.note(PROJECT, "观察", type="observation")
        self.note(PROJECT, "待查", type="inbox")
        external = self.root.parent / "外部"
        external.mkdir()
        alias = self.root / PROJECT / "链接"
        alias.symlink_to(external)
        for name in (".", "..", "00 收件箱", "90 模板", "99 归档", "08 AI 长期记忆",
                     "04 项目/../08 AI 长期记忆", str(alias.relative_to(self.root)), str(external)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                lookup(self.root, [name], "正文")
        self.assertEqual([], lookup(self.root, [PROJECT], "正文")["results"])

    def test_conflicting_ids_and_bad_metadata(self):
        self.note(PROJECT, "文档一", id="repeat")
        self.note(PROJECT, "文档二", id="repeat")
        (self.root / PROJECT / "异常.md").write_text("---\ntype: project\n正文")
        report = lookup(self.root, [PROJECT], "正文")
        self.assertEqual([], report["results"])
        self.assertTrue(report["needs_review"])

    def test_old_layout(self):
        self.note(PROJECT, "校刊")
        self.note(PREF, "偏好")
        old = self.root / "01 常规知识"
        old.mkdir()
        (self.root / "04 项目").rename(old / "04 项目")
        (self.root / "08 AI 长期记忆").rename(self.root / "02 AI 长期记忆")
        result = lookup(self.root, ["01 常规知识/04 项目", "02 AI 长期记忆/回答偏好"], "校刊", "校刊")
        self.assertEqual(["偏好", "校刊"], [h["id"] for h in result["results"]])

    def test_standalone_recall_and_capture(self):
        # Install only the two everyday skills, with no management module next to them.
        client = self.root.parent / "client"
        for role in ("recall", "capture"):
            name = "omnirealm-" + role
            shutil.copytree(SKILLS / name, client / name)
        self.note(PROJECT, "校刊", "九月交稿")

        def call(role, *args, row=None):
            script = client / ("omnirealm-" + role) / "scripts" / (role + ".py")
            return json.loads(subprocess.check_output(
                [sys.executable, "-I", "-B", str(script), "--library", str(self.root), *args],
                cwd=client, input=json.dumps(row).encode() if row else None))

        row = dict(kind="决定", source="虚构讨论", topic="稿纸规格", scope="编辑部", summary="统一使用 A4")
        self.assertEqual("created", call("capture", "add", row=row)["result"])
        self.assertEqual(1, len(call("capture", "review")["pending"]))
        hits = call("recall", "--within", PROJECT, "--query", "校刊")["results"]
        self.assertEqual("九月交稿", hits[0]["excerpt"])

    def test_legacy_entrypoints(self):
        for name in ("carrymind.py", "omnirealm.py"):
            version = subprocess.check_output(
                [sys.executable, "-B", str(SKILLS.parent / name), "--version"]).decode()
            self.assertEqual(f"OmniRealm · 全知领域 {cm.VERSION}", version.strip())
        old = runpy.run_path(str(SKILLS / "library-recall/scripts/recall.py"))
        self.note(PROJECT, "校刊")
        self.assertEqual(lookup(self.root, [PROJECT], "校刊"),
                         old["lookup"](self.root, [PROJECT], "校刊"))
        old_capture = runpy.run_path(str(SKILLS / "library-capture/scripts/capture.py"))
        self.assertEqual([], old_capture["review"](*old_capture["locate"](self.root))["pending"])

    def test_old_capture_reuses_the_same_queue(self):
        old = runpy.run_path(str(SKILLS / "knowledge-capture/scripts/capture.py"))
        new = runpy.run_path(str(SKILLS / "omnirealm-capture/scripts/capture.py"))
        root, queue = old["locate"](self.root)
        row = dict(kind="项目", source="虚构记录", topic="校刊", scope="编辑部", summary="五月交稿")
        self.assertEqual("created", old["add"](root, queue, row)["result"])
        self.assertEqual("existing", new["add"](*new["locate"](root), row)["result"])
        self.assertEqual(1, len(new["review"](root, queue)["pending"]))
