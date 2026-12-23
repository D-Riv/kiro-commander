import subprocess, sys, tempfile, unittest
from pathlib import Path
SCRIPT = Path(__file__).resolve().parent.parent / "scripts/leak_check.py"
def run(root, deny):
    return subprocess.run([sys.executable, str(SCRIPT), str(root), "--denylist", str(deny)], capture_output=True, text=True)
class LeakCheck(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(self.d)], check=True)
        (self.d / "deny.txt").write_text("# comment\nsecret-corp\\.example\n")
        (self.d / "a.txt").write_text("clean\n")
    def test_clean_tree_passes(self):
        r = run(self.d, self.d / "deny.txt")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    def test_hit_reports_file_and_line_but_never_the_text(self):
        (self.d / "b.txt").write_text("ok\nsee SECRET-CORP.example here\n")
        r = run(self.d, self.d / "deny.txt")
        self.assertEqual(r.returncode, 1)
        self.assertIn("b.txt:2", r.stdout)
        self.assertNotIn("secret-corp", r.stdout.lower())
    def test_missing_denylist_fails_loudly(self):
        self.assertEqual(run(self.d, self.d / "nope.txt").returncode, 2)
if __name__ == "__main__": unittest.main()
