import contextlib
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from unittest import mock

PATH = os.path.join(os.path.dirname(__file__), "..", "scripts", "check-private-names.py")
spec = importlib.util.spec_from_file_location("check_private_names", PATH)
cpn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cpn)

# Invented names: this file is public too.
REPOS = [{"name": "secret-lab", "visibility": "PRIVATE"},
         {"name": "garden", "visibility": "PRIVATE"},
         {"name": "open-tool", "visibility": "PUBLIC"},
         {"name": "Open-Tool", "visibility": "PRIVATE"}]
NAMES = cpn.private_names(REPOS)


def levels(text):
    return [level for _, level, _ in cpn.scan(text, NAMES)]


class TestScan(unittest.TestCase):
    def test_public_names_are_allowed(self):
        self.assertEqual(NAMES, ["garden", "secret-lab"])
        self.assertEqual(levels("see open-tool#3"), [])

    def test_distinctive_name_fails_anywhere(self):
        self.assertEqual(levels("broke in Secret-Lab last week"), ["FAIL"])
        self.assertEqual(levels("secret-lab-extra is another thing"), [])

    def test_ordinary_word_fails_only_as_a_repo(self):
        for text in ("garden#12", "me/garden", "~/Developer/garden", "`garden`", "the garden repo"):
            self.assertEqual(levels(text), ["FAIL"], text)
        self.assertEqual(levels("tend the garden"), ["LOOK"])

    def test_paths_and_addresses(self):
        self.assertEqual(levels("/Users/someone/x"), ["FAIL"])
        self.assertEqual(levels("a.person@gmail.com"), ["FAIL"])
        self.assertEqual(levels("Co-Authored-By: Claude <noreply@anthropic.com>"), [])


class TestMain(unittest.TestCase):
    def run_main(self, text, **patch):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "note.md")
            with open(path, "w") as file:
                file.write(text)
            with mock.patch.object(cpn, "owners", return_value=["me"]), \
                 mock.patch.object(cpn, "list_repos", **patch), \
                 contextlib.redirect_stdout(io.StringIO()), \
                 contextlib.redirect_stderr(io.StringIO()):
                return cpn.main([path])

    def test_exit_codes(self):
        self.assertEqual(self.run_main("fine", return_value=REPOS), 0)
        self.assertEqual(self.run_main("secret-lab", return_value=REPOS), 1)

    def test_failing_to_list_is_not_clean(self):
        self.assertEqual(self.run_main("fine", return_value=[]), 2)
        self.assertEqual(self.run_main(
            "fine", side_effect=subprocess.CalledProcessError(1, "gh")), 2)


if __name__ == "__main__":
    unittest.main()
