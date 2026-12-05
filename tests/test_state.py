"""Test archive state through the same Bash entry point as production."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "runner" / "state.sh"


class StateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.remote = self.root / "remote.git"
        self.git("init", "-q", "--bare", str(self.remote))
        self.first = self.root / "state first"
        self.second = self.root / "state second"

    def git(self, *args):
        return subprocess.check_output(["git", *args], text=True).strip()

    def invoke(self, state, action, remote=None):
        url = (remote or self.remote).as_uri()
        return subprocess.run(["bash", str(SCRIPT), action], cwd=self.root,
                              env={**os.environ, "STATE_REPO_URL": url, "STATE_DIR": str(state)},
                              text=True, capture_output=True, check=False)

    def ok(self, state, action):
        result = self.invoke(state, action)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def head(self):
        return self.git("--git-dir", str(self.remote), "rev-parse", "refs/heads/data")

    def initial_save(self):
        self.ok(self.first, "restore")
        (self.first / "report.txt").write_text("previous report\n")
        self.ok(self.first, "save")
        return self.head()

    def test_confirmed_absence_and_subsequent_restore_keep_archive(self):
        before = self.initial_save()
        self.ok(self.second, "restore")
        self.assertEqual((self.second / "report.txt").read_text(), "previous report\n")
        (self.second / "today.txt").write_text("new report\n")
        self.ok(self.second, "save")
        after = self.head()
        self.assertNotEqual(after, before)
        self.assertEqual(self.git("--git-dir", str(self.remote), "rev-list", "--count", after), "1")
        self.assertEqual(self.git("--git-dir", str(self.remote), "show", after + ":report.txt"), "previous report")
        self.assertEqual(self.git("--git-dir", str(self.remote), "ls-tree", "--name-only", after), "report.txt\ntoday.txt")

    def test_lookup_failure_cannot_leave_a_usable_lease_or_erase_history(self):
        before = self.initial_save()
        self.ok(self.first, "restore")
        result = self.invoke(self.first, "restore", self.root / "unreachable.git")
        self.assertNotIn(result.returncode, (0, 2))
        self.assertIn("refusing empty history", result.stderr)
        self.assertTrue((self.first / "report.txt").is_file())
        self.assertNotEqual(self.invoke(self.first, "save").returncode, 0)
        self.assertEqual(self.head(), before)

    def test_stale_save_cannot_replace_concurrent_update(self):
        self.initial_save()
        self.ok(self.second, "restore")
        (self.second / "second.txt").write_text("older attempt\n")
        (self.first / "first.txt").write_text("winning attempt\n")
        self.ok(self.first, "save")
        after = self.head()
        self.assertNotEqual(self.invoke(self.second, "save").returncode, 0)
        self.assertEqual(self.head(), after)
        self.assertFalse((self.second / ".git").exists())

    def test_two_confirmed_empty_reads_cannot_both_bootstrap(self):
        self.ok(self.first, "restore")
        self.ok(self.second, "restore")
        (self.first / "report.txt").write_text("first initializer\n")
        (self.second / "report.txt").write_text("second initializer\n")
        self.ok(self.first, "save")
        after = self.head()
        self.assertNotEqual(self.invoke(self.second, "save").returncode, 0)
        self.assertEqual(self.head(), after)
