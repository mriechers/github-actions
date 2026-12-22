"""Tests for the debug-report collector's two safety functions, plus one run of the whole script.

collect.py is a script: importing it would run it. So the unit tests lift `inside`, `SECRET` and `red` out of
its source and run only those. Every key-shaped string is built at run time, so this file holds no literal
that a secrets scan would flag.
"""
import ast
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

COLLECT = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "collect.py"
WANTED = {"inside", "red", "SECRET", "redactions"}


def lift():
    """Run only the wanted top-level definitions from collect.py and return their namespace."""
    keep = []
    for node in ast.parse(COLLECT.read_text()).body:
        if isinstance(node, ast.FunctionDef) and node.name in WANTED:
            keep.append(node)
        elif isinstance(node, ast.Assign) and any(getattr(t, "id", None) in WANTED for t in node.targets):
            keep.append(node)
    ns = {"os": os, "re": re}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(COLLECT), "exec"), ns)
    return ns


class TestRedaction(unittest.TestCase):
    def setUp(self):
        self.ns = lift()
        self.red = self.ns["red"]

    def test_key_shapes_are_replaced(self):
        keys = {
            "sk": "sk-" + "A1b2" * 6,
            "github": "ghp_" + "a1B2" * 9,
            "aws": "AKIA" + "ABCD1234" * 2,
            "slack": "xoxb-" + "1234567890-abcdef",
            "bearer": "Bearer " + "abc123XYZ" * 3,
            "assignment": "api_key=" + "q7w8e9r0t1y2",
        }
        for name, key in keys.items():
            with self.subTest(name):
                out = self.red("before " + key + " after")
                self.assertIn("[REDACTED]", out)
                self.assertNotIn(key.split(" ")[-1].split("=")[-1], out)

    def test_private_key_block_is_replaced_whole(self):
        dashes = "-" * 5
        block = dashes + "BEGIN PRIVATE KEY" + dashes + "\nMIIabc\ndef\n" + dashes + "END PRIVATE KEY" + dashes
        out = self.red("x\n" + block + "\ny")
        self.assertEqual(out, "x\n[REDACTED]\ny")

    def test_ordinary_hyphenated_words_survive(self):
        for text in ["task-management-dashboard-redesign", "risk-assessment-for-the-quarter-report",
                     "the desk-" + "a" * 24 + " drawer"]:
            with self.subTest(text):
                self.assertEqual(self.red(text), text)

    def test_count_goes_up_per_replacement(self):
        key = "sk-" + "Z9y8" * 6
        self.red(key + " and " + key)
        self.assertEqual(self.ns["redactions"], 2)


class TestInside(unittest.TestCase):
    def setUp(self):
        self.inside = lift()["inside"]
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(os.path.realpath(self.tmp.name))
        (self.root / "plugins" / "a").mkdir(parents=True)
        (self.root / "plugins-evil").mkdir()
        (self.root / "elsewhere").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_parent_and_child_are_inside(self):
        parent = self.root / "plugins"
        self.assertTrue(self.inside(parent, parent))
        self.assertTrue(self.inside(parent / "a", parent))

    def test_sibling_with_the_same_prefix_is_outside(self):
        self.assertFalse(self.inside(self.root / "plugins-evil", self.root / "plugins"))

    def test_dot_dot_is_resolved(self):
        self.assertFalse(self.inside(self.root / "plugins" / ".." / "elsewhere", self.root / "plugins"))

    def test_symlink_that_leaves_is_outside(self):
        link = self.root / "plugins" / "link"
        os.symlink(self.root / "elsewhere", link)
        self.assertFalse(self.inside(link, self.root / "plugins"))


class TestWholeScript(unittest.TestCase):
    def test_runs_on_an_empty_machine(self):
        """With an empty home and an empty fake filesystem, the collector still writes its two files."""
        with tempfile.TemporaryDirectory() as tmp:
            home, fs, work = (os.path.join(tmp, d) for d in ("home", "fs", "work"))
            os.mkdir(home)
            os.mkdir(fs)
            env = {"HOME": home, "DEBUG_REPORT_FS_ROOT": fs, "PATH": os.environ.get("PATH", "")}
            done = subprocess.run([sys.executable, "-I", str(COLLECT), work], env=env,
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            meta = json.loads(pathlib.Path(work, "metadata.json").read_text())
            self.assertEqual(meta["surface"], "cowork")
            self.assertTrue(pathlib.Path(work, "ledgers.json").is_file())


if __name__ == "__main__":
    unittest.main()
