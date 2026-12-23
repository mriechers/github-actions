"""app-credentials.sh, run against fake gh, curl and get-secret.sh commands."""
import base64
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/fleet-sweep/app-credentials.sh"

GH = r'''#!/bin/bash
case "$1 $2" in
  "variable get") echo 123 ;;
  "variable list") case "$*" in *o/done*) echo REVIEW_APP_ID=123 ;; *o/half*) echo REVIEW_APP_ID=123 ;; esac ;;
  "secret list") case "$*" in *o/done*) echo REVIEW_APP_PRIVATE_KEY ;; *o/unreadable*) exit 1 ;; esac ;;
  "secret set") [ -n "${FAIL_WRITE:-}" ] && exit 1; cat > "$FAKE/stdin-key"; echo "$*" >> "$FAKE/writes" ;;
  "variable set") echo "$*" >> "$FAKE/writes" ;;
  *) exit 9 ;;
esac
'''
CURL = r'''#!/bin/bash
cat > "$FAKE/curl-config"
echo "$*" >> "$FAKE/curl-args"
case "$*" in *o/missing/*) printf 404 ;; */app) printf "${APP_STATUS:-200}" ;; *) printf 200 ;; esac
'''
SECRET = r'''#!/bin/bash
[ -f "$FAKE/key.pem" ] || exit 1
cat "$FAKE/key.pem"
'''


class AppCredentials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pem = subprocess.run(["openssl", "genrsa", "2048"], check=True,
                                 capture_output=True, text=True).stdout

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for name, body in (("gh", GH), ("curl", CURL), ("get-secret.sh", SECRET)):
            (self.dir / name).write_text(body)
            (self.dir / name).chmod(0o755)
        (self.dir / "key.pem").write_text(self.pem)

    def run_it(self, *repos, **env):
        full = {**os.environ, "FAKE": str(self.dir),
                "PATH": f"{self.dir}:{os.environ['PATH']}", **env}
        if "DRY" not in env:
            full.pop("DRY", None)
        r = subprocess.run([str(SCRIPT), *repos], env=full, capture_output=True, text=True)
        self.assertNotIn("PRIVATE KEY-----", r.stdout + r.stderr)
        return r

    def writes(self):
        f = self.dir / "writes"
        return f.read_text().splitlines() if f.exists() else []

    def test_previews_by_default(self):
        r = self.run_it("o/new")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("would set", r.stdout)
        self.assertEqual(self.writes(), [])

    def test_writes_key_then_id_and_keeps_key_out_of_arguments(self):
        r = self.run_it("o/new", DRY="0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.writes(), [
            "secret set REVIEW_APP_PRIVATE_KEY -R o/new",
            "variable set REVIEW_APP_ID -R o/new --body 123"])
        self.assertEqual((self.dir / "stdin-key").read_text().strip(), self.pem.strip())
        self.assertNotIn("Bearer", (self.dir / "curl-args").read_text())
        self.assertIn("Bearer", (self.dir / "curl-config").read_text())

    def test_token_is_signed_by_the_key_and_names_the_app(self):
        self.run_it("o/new")
        token = (self.dir / "curl-config").read_text().split("Bearer ")[1].split('"')[0]
        head, body, sig = token.split(".")

        def decode(part):
            return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
        self.assertEqual(json.loads(decode(head))["alg"], "RS256")
        claims = json.loads(decode(body))
        self.assertEqual(claims["iss"], "123")
        self.assertLessEqual(claims["exp"] - claims["iat"], 600)  # GitHub's limit
        (self.dir / "sig").write_bytes(decode(sig))
        subprocess.run(["openssl", "rsa", "-in", str(self.dir / "key.pem"), "-pubout",
                        "-out", str(self.dir / "pub.pem")], check=True, capture_output=True)
        r = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(self.dir / "pub.pem"),
                            "-signature", str(self.dir / "sig")],
                           input=f"{head}.{body}".encode(), capture_output=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_skips_done_and_completes_half_configured(self):
        r = self.run_it("o/done", "o/half", DRY="0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.writes()), 2)
        self.assertTrue(all("o/half" in w for w in self.writes()))

    def test_one_bad_repo_does_not_stop_the_rest(self):
        r = self.run_it("o/missing", "o/unreadable", "o/new", DRY="0")
        self.assertEqual(r.returncode, 1)
        self.assertTrue(all("o/new" in w for w in self.writes()))
        self.assertEqual(len(self.writes()), 2)

    def test_failed_key_write_does_not_set_the_id(self):
        r = self.run_it("o/new", DRY="0", FAIL_WRITE="1")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.writes(), [])

    def test_refuses_wrong_missing_or_unusable_key(self):
        self.assertEqual(self.run_it("o/new", DRY="0", APP_STATUS="401").returncode, 2)
        (self.dir / "key.pem").write_text("not a key")
        self.assertEqual(self.run_it("o/new", DRY="0").returncode, 2)
        (self.dir / "key.pem").unlink()
        self.assertEqual(self.run_it("o/new", DRY="0").returncode, 2)
        self.assertEqual(self.writes(), [])

    def test_refuses_bad_arguments(self):
        self.assertEqual(self.run_it().returncode, 2)
        self.assertEqual(self.run_it("not-a-repo").returncode, 2)


if __name__ == "__main__":
    unittest.main()
