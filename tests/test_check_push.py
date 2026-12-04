import importlib.util
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_push.py"
spec = importlib.util.spec_from_file_location("check_push", SCRIPT)
check_push = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_push)


class CheckPushTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.autocrlf", "false")
        self.commit("README.md", b"Hello\n")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def git(self, *arguments):
        subprocess.run(
            ["git", "-c", "user.name=Sam", "-c", "user.email=sam@example.com", "-c", "commit.gpgsign=false", *arguments],
            cwd=self.root, check=True, capture_output=True,
        )

    def commit(self, name, content, message="x"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        self.git("add", "-f", name)
        self.git("commit", "-q", "-m", message)

    def found(self):
        return check_push.check(self.root)[0]

    def test_code_is_fine(self):
        self.commit("src/backup.py", b"TOKEN_NAME = 'MCP_TOKEN'\n")
        self.commit("schema.sql", b"CREATE TABLE x (id INTEGER);\n")
        self.assertEqual(self.found(), [])

    def test_names(self):
        for name in ("data/notes.txt", "copy.db", "calories-2026-03-01.sql", "restore.sql", ".dev.vars", "connector-2.md", "dashboard-qr.png"):
            self.assertTrue(check_push.PRIVATE_NAME.search(name), name)
        for name in ("src/calories/backup.py", "docs/deploy.md", "web/icon-180.png", "migrations/0001_gym_sessions.sql", "tests/fixtures/sample-log.md"):
            self.assertIsNone(check_push.PRIVATE_NAME.search(name), name)

    def test_a_database_under_another_name(self):
        path = self.root / "x.db"
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE a (b)")
        db.commit()
        db.close()
        self.commit("picture.png", path.read_bytes())
        self.assertIn("a database", self.found()[0])

    def test_something_added_and_taken_out_again(self):
        self.commit("notes.md", b"https://x.workers.dev/mcp/" + b"A1" * 20)
        self.commit("notes.md", b"nothing here\n")
        self.assertEqual(len(self.found()), 1)
        self.assertIn("a connector link", self.found()[0])

    def test_the_owners_own_token_and_address_word_for_word(self):
        (self.root / "data").mkdir()
        (self.root / "data" / ".token").write_text("made-up-token-for-this-test\n", encoding="utf-8")
        (self.root / "data" / ".url").write_text("https://calories.example.workers.dev", encoding="utf-8")
        self.commit("a.txt", b"see https://calories.example.workers.dev")
        self.commit("b.txt", b"ok", message="made-up-token-for-this-test")
        self.assertEqual(len(self.found()), 2)
        self.assertFalse(any("made-up" in line or "example" in line for line in self.found()))  # said, not shown


class ThisRepositoryTest(unittest.TestCase):
    def test_nothing_private_is_tracked(self):
        try:
            names = check_push.git("ls-files", "-z").decode("utf-8").split("\0")
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("not a git checkout")
        self.assertEqual([name for name in names if name and check_push.PRIVATE_NAME.search(name)], [])


if __name__ == "__main__":
    unittest.main()
