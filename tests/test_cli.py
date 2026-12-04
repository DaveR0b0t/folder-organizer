import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from folder_organizer.cli import (  # noqa: E402
    CATEGORIES,
    is_inside_category_folder,
    pick_category,
    unique_destination,
)


class FolderOrganizerHelperTests(unittest.TestCase):
    def test_pick_category_known_extension(self):
        self.assertEqual(pick_category(".py", CATEGORIES), "Code")

    def test_pick_category_unknown_extension(self):
        self.assertEqual(pick_category(".unknown", CATEGORIES), "Other")

    def test_unique_destination_adds_suffix(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "file.txt"
            path.write_text("x", encoding="utf-8")
            new_path = unique_destination(path)
            self.assertEqual(new_path.name, "file (2).txt")

    def test_is_inside_category_folder_true_for_top_level_category(self):
        root = Path("/tmp/example")
        item = root / "Docs" / "notes.txt"
        self.assertTrue(is_inside_category_folder(item, root, {"Docs", "Other"}))

    def test_is_inside_category_folder_false_for_non_category_prefix(self):
        root = Path("/tmp/example")
        item = root / "projects" / "Docs" / "notes.txt"
        self.assertFalse(is_inside_category_folder(item, root, {"Docs", "Other"}))


class FolderOrganizerCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def put(self, name, content="sample"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def cli(self, *args, status=0):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        result = subprocess.run(
            [sys.executable, "-m", "folder_organizer.cli", str(self.root), *args],
            env=env, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def journals(self):
        return sorted((self.root / ".folder-organizer").glob("*.jsonl"))

    def test_preview_apply_and_undo_agree_on_duplicate_names(self):
        first = self.put("a/notes.txt", "first")
        second = self.put("b/notes.txt", "second")
        preview = self.cli("--recursive")
        expected = ("a/notes.txt -> Docs/notes.txt", "b/notes.txt -> Docs/notes (2).txt")
        self.assertTrue(all(x in preview.replace("\\", "/") for x in expected))
        self.assertTrue(first.exists() and second.exists())
        self.assertFalse((self.root / ".folder-organizer").exists())
        apply = self.cli("--recursive", "--apply")
        self.assertTrue(all(x in apply.replace("\\", "/") for x in expected))
        self.assertEqual((self.root / "Docs/notes (2).txt").read_text(), "second")
        self.assertIn("2 file(s) would be restored", self.cli("--undo-latest"))
        self.assertFalse(first.exists() or second.exists())
        self.cli("--undo-latest", "--apply")
        self.assertEqual(first.read_text(), "first")
        self.assertEqual(second.read_text(), "second")
        self.assertIn("Nothing to restore", self.cli("--undo-latest", "--apply"))

    def test_subsequent_applies_preserve_history_and_noop_creates_no_log(self):
        self.put("one.txt")
        self.cli("--apply")
        before = self.journals()[0]
        contents = before.read_bytes()
        self.cli("--apply")
        self.assertEqual(self.journals(), [before])
        self.put("two.txt")
        self.cli("--apply")
        self.assertEqual(len(self.journals()), 2)
        self.assertEqual(before.read_bytes(), contents)
        self.cli("--undo-latest", "--apply")
        self.assertTrue((self.root / "two.txt").exists())
        self.assertFalse((self.root / "one.txt").exists())
        self.cli("--undo", str(before), "--apply")
        self.assertTrue((self.root / "one.txt").exists())

    def test_recursive_skips_hidden_and_already_organized_folders(self):
        hidden = [self.put(name) for name in (
            ".git/config", ".venv/bin/tool.py", "nested/.hidden/notes.txt", "Docs/old.txt",
        )]
        visible = self.put("nested/new.txt")
        self.cli("--recursive", "--apply")
        self.assertTrue(all(path.is_file() for path in hidden))
        self.assertFalse(visible.exists())

    def test_legacy_log_is_preserved_and_can_be_used(self):
        dest = self.put("Docs/legacy.txt")
        original = self.root / "legacy.txt"
        legacy = self.put("organize_log.txt", f"{original}\t{dest}\n")
        before = legacy.read_bytes()
        self.put("new.txt")
        self.cli("--apply")
        self.assertEqual(legacy.read_bytes(), before)
        self.cli("--undo", str(legacy), "--apply")
        self.assertTrue(original.exists())

    def test_undo_keeps_both_files_if_original_name_is_taken(self):
        self.put("notes.txt", "old")
        self.cli("--apply")
        self.put("notes.txt", "new")
        self.assertIn("notes (2).txt", self.cli("--undo-latest"))
        self.cli("--undo-latest", "--apply")
        self.assertEqual((self.root / "notes.txt").read_text(), "new")
        self.assertEqual((self.root / "notes (2).txt").read_text(), "old")

    def test_undo_leaves_edited_files_in_place(self):
        self.put("notes.txt", "original")
        self.cli("--apply")
        edited = self.put("Docs/notes.txt", "edited after sorting")
        self.assertIn("Skipped", self.cli("--undo-latest", "--apply", status=1))
        self.assertTrue(edited.exists())
        self.assertFalse((self.root / "notes.txt").exists())

    def test_custom_config_itself_is_not_moved(self):
        config = self.put("rules.json", '{"Documents": [".txt", ".json"]}')
        self.put("notes.txt")
        self.cli("--config", str(config), "--apply")
        self.assertTrue(config.exists())
        self.assertTrue((self.root / "Documents/notes.txt").exists())

    def test_blocked_destination_fails_before_moving_anything(self):
        original = self.put("notes.txt")
        self.put("Docs", "this is a file, not a folder")
        self.assertIn("Destination folder is blocked", self.cli("--apply", status=1))
        self.assertTrue(original.exists())
        self.assertFalse(self.journals())

    def test_missing_undo_log_exits_with_useful_message(self):
        result = self.cli("--undo-latest", status=1)
        self.assertIn("No undo history found", result)
        self.assertNotIn("Traceback", result)

    def test_recursion_skips_file_and_directory_symlinks(self):
        original = self.put("nested/original.txt")
        already_sorted = self.put("Docs/keep.txt")
        file_link = self.root / "link.txt"
        dir_link = self.root / "shortcut"
        try:
            file_link.symlink_to(original)
            dir_link.symlink_to(already_sorted.parent, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable")
        self.cli("--recursive", "--apply")
        self.assertTrue(file_link.is_symlink() and dir_link.is_symlink())
        self.assertTrue(already_sorted.exists())
        self.assertTrue((self.root / "Docs/original.txt").exists())


if __name__ == "__main__":
    unittest.main()
