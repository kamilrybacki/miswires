import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build  # noqa: E402
from test_registry import build_examples  # noqa: E402


def files(folder: Path) -> set[str]:
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}


class Packs(unittest.TestCase):
    def test_the_packs_together_are_the_whole_feed(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(build, "PACK", 2):
            out = Path(folder) / "site"
            build_examples(out, include_examples=True)
            feed = out / "v1"
            manifest = json.loads((feed / "manifest.json").read_text())
            lines = []
            for pack in manifest["packs"]:
                body = (feed / "packs" / pack["url"].rsplit("/", 1)[1]).read_bytes()
                self.assertEqual(hashlib.sha256(body).hexdigest(), pack["sha256"])
                rows = [json.loads(line) for line in body.decode().splitlines()]
                self.assertEqual(len(rows), pack["entries"])
                self.assertLessEqual(len(rows), 2)
                for row in rows:
                    source = row["database_specific"]["source"]
                    self.assertEqual(pack["group"], source.get("ecosystem", source["type"]).lower())
                self.assertEqual(rows, sorted(rows, key=build.position))
                lines += body.decode().splitlines()
            self.assertCountEqual(lines, (feed / "all.ndjson").read_text().splitlines())
            self.assertEqual(len(list((feed / "packs").iterdir())), len(manifest["packs"]))

    def test_a_feed_too_large_for_one_file_keeps_its_packs(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(build, "FILE_LIMIT", 10), mock.patch.object(build, "bundle", lambda *_: None):
            out = Path(folder) / "site"
            build_examples(out, include_examples=True, bundled=True)
            manifest = json.loads((out / "v1" / "manifest.json").read_text())
            self.assertFalse((out / "v1" / "all.ndjson").exists())
            self.assertNotIn("all", manifest["endpoints"])
            self.assertTrue(manifest["all_sha256"] and manifest["packs"])


class Bundle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.plain, cls.out = folder / "plain", folder / "bundled"
        build_examples(cls.plain, include_examples=True)
        build_examples(cls.out, include_examples=True, bundled=True)
        cls.ids = sorted(path.stem for path in (cls.plain / "v1" / "entries").iterdir())

    def blocks(self, kind: str) -> dict:
        return {name: text for path in (self.out / "_blocks" / kind).iterdir() for name, text in json.loads(path.read_text()).items()}

    def test_the_blocks_hold_exactly_the_files_that_are_gone(self):
        pages = {f"entries/{name}.html" for name in self.ids}
        records = {f"v1/entries/{name}.json" for name in self.ids}
        added = {path for path in files(self.out) if path.startswith("_")}
        self.assertEqual(files(self.plain) - pages - records, files(self.out) - added)
        for kind, folder, suffix in (("html", "entries", "html"), ("json", "v1/entries", "json")):
            self.assertEqual(self.blocks(kind), {name: (self.plain / folder / f"{name}.{suffix}").read_text() for name in self.ids})

    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_the_worker_answers_under_the_old_addresses(self):
        name = self.ids[0]
        page, record = f"/entries/{name}.html", f"/v1/entries/{name}.json"

        def ask(*questions):
            run = subprocess.run(["node", str(ROOT / "tests" / "worker_runner.mjs"), str(self.out)], input=json.dumps(questions), capture_output=True, text=True, timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)
            return json.loads(run.stdout)

        answers = ask(*({"path": path} for path in (page, page.removesuffix(".html"), record, "/v1/entries/x_MISWIRE-2026-9999.json", "/entries/x_MISWIRE-2026-9999.html", f"/entries/{name}.json", "/v1/entries/constructor.json")),
                      {"path": page, "method": "POST"}, {"path": page, "method": "HEAD"})
        self.assertEqual([answer["status"] for answer in answers], [200, 200, 200, 404, 404, 404, 404, 405, 200])
        self.assertEqual(answers[0]["body"], (self.plain / page[1:]).read_text())
        self.assertEqual(answers[0]["body"], answers[1]["body"])
        self.assertEqual(answers[2]["body"], (self.plain / record[1:]).read_text())
        self.assertEqual(answers[2]["headers"]["access-control-allow-origin"], "*")
        again, = ask({"path": record, "headers": {"If-None-Match": answers[2]["headers"]["etag"]}})
        self.assertEqual((again["status"], again["body"]), (304, ""))


if __name__ == "__main__":
    unittest.main()
