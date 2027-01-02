import unittest

from prepare_release import plan


class PrepareReleaseTest(unittest.TestCase):
    def test_no_recursive_release_or_maintenance_bump(self):
        for history in ["", "chore: prepare CLI 0.57.0", "docs: usage\0ci: build\0test: add cases"]:
            self.assertIsNone(plan("0.57.0", history))

    def test_patch_then_feature_updates_one_proposal(self):
        history = "fix(scan): handle nulls (#11)\0perf: reuse connections"
        self.assertEqual(plan("0.57.0", history)[0], "0.57.1")
        history += "\0Merge pull request #12 from owner/branch\n\nfeat: attach inputs"
        version, notes = plan("0.57.0", history)
        self.assertEqual(version, "0.58.0")
        self.assertEqual(notes.splitlines(), [
            "- Fix: handle nulls (#11)",
            "- Performance: reuse connections",
            "- Feature: attach inputs (#12)",
        ])

    def test_breaking_policy(self):
        for message, summary in [
            ("refactor(api)!: rename", "rename"),
            ("fix: change\n\nBREAKING CHANGE: renamed", "change"),
        ]:
            self.assertEqual(plan("0.57.0", message), ("0.58.0", "- Breaking change: " + summary))
            self.assertEqual(plan("1.2.3", message)[0], "2.0.0")
