"""Whoever uses this repository writes their own addresses into registry.json first, and the checks have to stay green after that."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OTHERS = {  # as people copy them: capital letters, a slash at the end, everything on one server, and a form in place of a mail address
    "base_url": "https://Some-Org.example/miswires/",
    "repository": "https://Some-Org.example/miswires/code/",
    "private_contact": "https://Some-Org.example/miswires/contact?about=list&from=site#form",
}


class OtherAddresses(unittest.TestCase):
    def test_everything_passes_with_the_addresses_of_somebody_else(self):
        """The tests of the tools and of the pages, in a copy. Those in a browser take longer and use the same settings."""
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "copy"
            shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__", "dist"))
            settings = json.loads((copy / "registry.json").read_text(encoding="utf-8"))
            self.assertLessEqual(set(OTHERS), set(settings))
            (copy / "registry.json").write_text(json.dumps({**settings, **OTHERS}), encoding="utf-8")
            for command in (["tools/validate.py"], ["tools/build.py"], ["-W", "ignore", "-m", "unittest", "discover", "-s", "tests", "-p", "test_[rs]*.py"]):
                with self.subTest(command):
                    done = subprocess.run([sys.executable, *command], cwd=copy, capture_output=True, text=True)
                    self.assertEqual(done.returncode, 0, done.stderr[-3000:])


if __name__ == "__main__":
    unittest.main()
