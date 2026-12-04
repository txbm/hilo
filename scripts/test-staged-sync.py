#!/usr/bin/env python3
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("staged-sync.py")


class StagedSync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home"
        self.stage = self.root / "stage"
        self.home.mkdir()
        self.stage.mkdir()
        self.profile = self.root / "profile.json"
        self.profile.write_text(json.dumps({"tmux.conf": ".tmux.conf"}))

    def run_sync(self, *args, success=True):
        p = subprocess.run([sys.executable, str(SCRIPT), "--stage", str(self.stage), "--profile", str(self.profile), *args],
                           env={**os.environ, "HOME": str(self.home)}, capture_output=True, text=True)
        self.assertEqual(p.returncode == 0, success, p.stderr or p.stdout)
        return p.stdout.strip()

    def test_reviewed_content_only(self):
        config = self.home / ".tmux.conf"
        config.write_text("original\n")
        self.run_sync("publish-config", "tmux.conf")
        staged = self.stage / "configs" / "tmux.conf"
        staged.write_text("candidate\n")
        review = self.run_sync("review-config", "tmux.conf")
        self.assertIn("+candidate", review)
        revision = review.rsplit(" ", 1)[1]
        staged.write_text("replaced\n")
        self.run_sync("apply-config", "tmux.conf", "--sha256", revision, success=False)
        self.assertEqual(config.read_text(), "original\n")
        staged.write_text("candidate\n")
        self.run_sync("apply-config", "tmux.conf", "--sha256", revision)
        self.assertEqual(config.read_text(), "candidate\n")
        self.run_sync("publish-config", "secrets", success=False)

    def test_profile_and_symlink_boundaries(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "tmux.conf").write_text("outside\n")
        (self.stage / "configs").symlink_to(outside, target_is_directory=True)
        self.run_sync("review-config", "tmux.conf", success=False)
        self.profile.write_text(json.dumps({"tmux.conf": "../outside/tmux.conf"}))
        self.run_sync("publish-config", "tmux.conf", success=False)
        self.assertEqual((outside / "tmux.conf").read_text(), "outside\n")

    def test_session_exports_are_content_addressed_and_not_overwritten(self):
        export = self.root / "session.jsonl"
        body = b'{"type":"session","id":"test"}\n{"type":"message"}\n'
        export.write_bytes(body)
        path = self.run_sync("publish-session", str(export))
        self.assertEqual(path, "pi-handoffs/" + hashlib.sha256(body).hexdigest() + ".jsonl")
        self.assertEqual(self.run_sync("publish-session", str(export)), path)
        self.assertEqual((self.stage / path).read_bytes(), body)
        (self.stage / path).write_bytes(b"wrong")
        self.run_sync("publish-session", str(export), success=False)
        self.assertEqual((self.stage / path).read_bytes(), b"wrong")
        export.write_bytes(b'{}\n')
        self.run_sync("publish-session", str(export), success=False)


if __name__ == "__main__":
    unittest.main()
