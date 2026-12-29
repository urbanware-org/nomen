import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import common, extren, fileren


class FileGroupsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source"
        for name in ("a", "b"):
            folder = self.source / name
            folder.mkdir(parents=True)
            (folder / "photo.JPG").write_text(name)
            (folder / "notes.txt").touch()

    def test_recursive_renames_are_batched_by_directory(self):
        with patch.object(common, "rename", wraps=common.rename) as rename:
            fileren.modify_names(str(self.source), "add", "prefix", "new-",
                                 recursive=True)
        self.assertEqual(rename.call_count, 2)
        for call, name in zip(rename.call_args_list, ("a", "b")):
            folder = self.source / name
            self.assertEqual([Path(row[0]).parent for row in call[0][0]],
                             [folder, folder])
            self.assertEqual((folder / "new-photo.JPG").read_text(), name)
            self.assertTrue((folder / "new-notes.txt").exists())

    def test_lists_directories_first_and_reads_files_on_demand(self):
        groups = common.iter_files(str(self.source), recursive=True)
        self.assertEqual(next(groups)[0], str(self.source / "a"))
        later = self.source / "b" / "later.txt"
        later.touch()
        (self.source / "c").mkdir()
        (self.source / "c" / "other.txt").touch()
        self.assertIn(str(later), next(groups)[1])
        self.assertEqual(list(groups), [])

    def test_ignore_symlinks_skips_linked_files_and_directories(self):
        target = self.root / "target"
        target.mkdir()
        (target / "linked.txt").touch()
        try:
            os.symlink(str(target), str(self.source / "link"), True)
            os.symlink(str(target / "linked.txt"), str(self.source / "file"))
        except (OSError, NotImplementedError) as error:
            self.skipTest(str(error))
        groups, excluded = common.get_files(str(self.source), recursive=True,
                                            ignore_symlinks=True)
        self.assertEqual([Path(path).name for path, _ in groups], ["a", "b"])
        self.assertEqual(excluded, [])

    def test_prepare_failure_leaves_earlier_directories_unchanged(self):
        with patch.object(common, "get_fs_case_sensitivity",
                          side_effect=[True, OSError("cannot read b")]):
            with self.assertRaises(OSError):
                extren.rename_extensions(str(self.source), "skip", "JPG",
                                         "png", recursive=True)
        self.assertTrue((self.source / "a" / "photo.JPG").exists())

    def test_recursive_plan_survives_spilling_to_disk(self):
        spool = tempfile.SpooledTemporaryFile
        folders = [self.source / str(i) for i in range(24)]
        for folder in folders:
            folder.mkdir()
            (folder / "item.txt").write_text(folder.name)

        def small_spool(*args, **kwargs):
            kwargs["max_size"] = 2048
            return spool(*args, **kwargs)

        with patch.object(tempfile, "SpooledTemporaryFile", small_spool):
            fileren.modify_names(str(self.source), "add", "prefix", "été-",
                                 recursive=True)
        for folder in folders:
            self.assertEqual((folder / "été-item.txt").read_text(),
                             folder.name)

    def test_filter_and_order(self):
        files, excluded = common.get_files(
            str(self.source), recursive=True, regex=re.compile(r".*\.jpg$"),
            regex_exclude=False)
        self.assertEqual(files, [[str(d), [str(d / "photo.JPG")]]
                                 for d in sorted(self.source.iterdir())])
        self.assertEqual(excluded, [str(self.source / name / "notes.txt")
                                    for name in ("a", "b")])
        self.assertEqual(common.get_files(str(self.source)), ([], []))

    def test_simulation_covers_all_directories_without_moving_files(self):
        report = self.root / "report.txt"
        extren.rename_extensions(str(self.source), "skip", "JPG", "png",
                                 recursive=True, report_file=str(report))
        text = report.read_text(encoding="utf-8")
        self.assertRegex(text, r"Files renamed:\s+2\b")
        self.assertRegex(text, r"Files excluded:\s+2\b")
        for name in ("a", "b"):
            folder = self.source / name
            self.assertIn(str(folder / "photo.png"), text)
            self.assertIn(str(folder / "notes.txt"), text)
            self.assertTrue((folder / "photo.JPG").exists())
            self.assertFalse((folder / "photo.png").exists())
