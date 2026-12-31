"""只在临时目录里验证手动知识库。"""
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from urllib.parse import unquote

import carrymind as cm


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.library = self.base / "测试 Library"
        self.backups = self.base / "备份"
        cm.create_library(self.library)

    def test_layout(self):
        files = [p.name for p in self.library.iterdir() if p.is_file()]
        self.assertEqual(files, [])
        rules = (self.base / "agent.md").read_text(encoding="utf-8")
        self.assertIn(cm.VERSION, rules)
        self.assertFalse(list(self.library.rglob("*索引.md")))
        self.assertFalse(cm.check_library(self.library))
        for path in cm.categories():
            self.assertTrue((self.library / path).is_dir())
            self.assertIn(Path(path).name, rules)

    def test_shared_rules_and_separate_backup(self):
        rules = self.base / "agent.md"
        rules.write_text("custom rules", encoding="utf-8")
        cm.create_library(self.base / "其他库")
        self.assertEqual(rules.read_text(encoding="utf-8"), "custom rules")
        saved = cm.backup(self.library, self.backups)
        self.assertFalse((saved / "agent.md").exists())
        self.assertFalse(cm.check_library(saved))

    def test_optional_categories_on_existing_library(self):
        for section, (child, _) in cm.OPTIONAL.items():
            (self.library / section / child).rmdir()
        self.assertEqual([], cm.check_library(self.library))
        category = self.library / "04 项目" / "公开仓库"
        category.write_text("sample")
        self.assertTrue(any("预期为目录" in item for item in cm.check_library(self.library)))

    def test_profile_and_observations_are_separate(self):
        folder = self.library / cm.MEMORY / "用户画像"
        self.assertEqual([], list(folder.iterdir()))
        for name, kind, status in (("用户画像", "profile", "active"),
                                   ("用户侧写", "observation", "pending")):
            content = (self.library / cm.TEMPLATES / (name + ".md")).read_text(encoding="utf-8")
            self.assertIn(f"type: {kind}\nstatus: {status}\nvisibility: private", content)
            for field in ("source", "scope", "valid_until", "supersedes"):
                self.assertIn(f'\n{field}: ""\n', content)
        (folder / "观察.md").write_text("虚构观察", encoding="utf-8")
        copy = cm.backup(self.library, self.backups)
        self.assertEqual(cm.inventory(self.library), cm.inventory(copy))

    def test_repository_card_is_blank_and_separate_from_project(self):
        templates = self.library / cm.TEMPLATES
        card = (templates / "公开仓库.md").read_text(encoding="utf-8")
        self.assertIn("type: repository\nstatus: draft\nvisibility: private", card)
        for field in ("repo_id", "commit", "license_spdx", "snapshot", "sha256"):
            self.assertIn(f'\n{field}: ""\n', card)
        self.assertIn("## 个人备注", card)
        self.assertNotIn("repo_id:", (templates / "项目.md").read_text(encoding="utf-8"))

    def test_misplaced_rules(self):
        (self.library / "agent.md").touch()
        self.assertTrue(any("agent.md" in p for p in cm.check_library(self.library)))

    def test_public_rules_come_from_generator(self):
        public = Path(__file__).parent / "说明书" / "归档规范.md"
        self.assertEqual(public.read_text(encoding="utf-8"), cm.rules_text() + "\n")

    def test_check_is_read_only(self):
        misplaced = self.library / "待核实.pdf"
        misplaced.write_bytes(b"sample")
        (self.library / "未整理.md").touch()
        (self.library / cm.MEMORY / "回答偏好").rename(self.library / cm.MEMORY / "偏好")
        before = cm.inventory(self.library)
        report = "\n".join(cm.check_library(self.library))
        for item in ["未整理.md", "待核实.pdf", "回答偏好"]:
            self.assertIn(item, report)
        self.assertEqual(cm.inventory(self.library), before)

    def test_flat_and_nested_layouts(self):
        self.assertTrue((self.library / "00 收件箱").is_dir())
        self.assertTrue((self.library / "08 AI 长期记忆").is_dir())
        old = self.library / "01 常规知识"
        old.mkdir()
        for category in cm.SECTIONS:
            (self.library / category).rename(old / category)
        (self.library / cm.MEMORY).rename(self.library / "02 AI 长期记忆")
        self.assertEqual([], cm.check_library(self.library))
        saved = cm.backup(self.library, self.backups)
        self.assertEqual(cm.inventory(self.library), cm.inventory(saved))
        (self.library / "00 收件箱").mkdir()
        self.assertTrue(cm.check_library(self.library))

    def test_legacy_backup(self):
        legacy = self.base / "旧库"
        legacy.mkdir()
        (legacy / "首页.md").write_text("# old", encoding="utf-8")
        saved = cm.backup(legacy, self.backups)
        self.assertEqual(cm.inventory(legacy), cm.inventory(saved))
        self.assertTrue(cm.check_library(legacy))

    def test_workspace_is_not_a_library(self):
        with tempfile.TemporaryDirectory() as other:
            with self.assertRaises(ValueError):
                cm.backup(self.base, Path(other))

    def test_no_library_marker(self):
        other = self.base / "非知识库"
        other.mkdir()
        with self.assertRaises(ValueError):
            cm.backup(other, self.backups)

    def test_detached_library(self):
        # 单独带走库并改名，不依赖原工作目录、管理工具或 Agent。
        moved = self.base / "另一台电脑" / "独立 Library"
        moved.parent.mkdir()
        self.library.rename(moved)
        self.assertFalse(cm.check_library(moved))
        self.assertTrue((moved / cm.MEMORY / "回答偏好").is_dir())
        self.assertFalse((moved / ".git").exists())
        for note in moved.rglob("*.md"):
            content = note.read_text(encoding="utf-8")
            for target in re.findall(r"\]\(([^)]+)\)", content):
                if target.startswith("https://"):
                    continue
                path = (note.parent / unquote(target)).resolve()
                self.assertIn(moved.resolve(), path.parents)
                self.assertTrue(path.is_file(), path)
            for folder in re.findall(r'path:"([^"]+)"', content):
                self.assertTrue((moved / folder).is_dir(), folder)
        copy = cm.backup(moved, self.backups)
        self.assertEqual(cm.inventory(copy), cm.inventory(moved))

    def test_obsidian_config(self):
        config = self.library / ".obsidian"
        app = json.loads((config / "app.json").read_text(encoding="utf-8"))
        for key in ["newFileFolderPath", "attachmentFolderPath"]:
            self.assertTrue((self.library / app[key]).is_dir())
        templates = json.loads((config / "templates.json").read_text(encoding="utf-8"))
        files = list((self.library / templates["folder"]).glob("*.md"))
        self.assertEqual(len(files), len(cm.NOTES))
        for file in files:
            data = file.read_text(encoding="utf-8")
            self.assertIn("visibility: private", data)
            self.assertIn("{{title}}", data)
            if file.stem in ("长期偏好", "用户更正", "协作方法"):
                self.assertIn("status: pending", data)
                self.assertIn("supersedes:", data)

    def test_preserve_existing(self):
        original = self.library / cm.INBOX / "临时记录" / "随手记.md"
        original.write_text("保留修改", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            cm.create_library(self.library)
        self.assertEqual(original.read_text(encoding="utf-8"), "保留修改")

    def test_restore(self):
        attachment = self.library / cm.INBOX / "待整理资料" / "样本 01.bin"
        attachment.write_bytes(bytes(range(256)) * 5000)
        first = cm.backup(self.library, self.backups)
        restored = self.base / "恢复"
        shutil.copytree(first, restored)
        self.assertEqual(cm.inventory(restored), cm.inventory(self.library))
        attachment.write_bytes(b"new version")
        second = cm.backup(self.library, self.backups)
        self.assertNotEqual(first, second)
        self.assertEqual(cm.inventory(restored), cm.inventory(first))
        self.assertNotEqual(cm.inventory(first), cm.inventory(second))

    def test_nested_backup(self):
        with self.assertRaises(ValueError):
            cm.backup(self.library, self.library / "备份")

    def test_external_link(self):
        (self.library / "链接").symlink_to(self.base)
        self.assertTrue(cm.check_library(self.library))
        with self.assertRaises(ValueError):
            cm.backup(self.library, self.backups)
        self.assertFalse(list(self.backups.iterdir()))


if __name__ == "__main__":
    unittest.main()
