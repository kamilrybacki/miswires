import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build  # noqa: E402
import reglib  # noqa: E402
import validate  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
SKILL = ROOT / "examples" / "x_MISWIRE-2026-0001.json"
REMOTE = ROOT / "examples" / "x_MISWIRE-2026-0002.json"


class Identifiers(unittest.TestCase):
    def test_documented_values(self):
        text = (ROOT / "docs" / "identifiers.md").read_text(encoding="utf-8")
        self.assertIn(reglib.bundle_digest(reglib.read_bundle(FIXTURES / "weather-helper")), text)
        manifest = reglib.load_json(FIXTURES / "remote-manifest.json")
        self.assertIn(reglib.manifest_digest(manifest["tools"], manifest["prompts"]), text)
        rows = re.findall(r"^\| `([^`]+)` \| `([0-9a-f]{64})` \|$", text, re.M)
        self.assertEqual(len(rows), 6)
        for key, digest in rows:
            self.assertEqual(reglib.key_hash(key), digest)

    def test_equivalent_addresses(self):
        same = {
            reglib.git_key(address)
            for address in (
                "https://github.com/Example-Org/Skills",
                "https://www.github.com/example-org/skills.git/",
                "git@github.com:Example-Org/Skills.git",
                "ssh://git@github.com/example-org/skills",
            )
        }
        self.assertEqual(same, {"git:github.com/example-org/skills"})
        self.assertEqual(reglib.git_key("https://git.example/A/B"), "git:git.example/A/B")
        self.assertEqual(reglib.package_key("npm", "@Scope/Server"), "pkg:npm/%40scope/server")
        self.assertEqual(reglib.package_key("PyPI", "Some_Server.x"), "pkg:pypi/some-server-x")
        self.assertEqual(reglib.endpoint_key("https://MCP.example:443/mcp/?a=1#b"), "mcp:mcp.example/mcp")

    def test_ambiguous_github_address_is_refused(self):
        with self.assertRaises(ValueError):
            reglib.git_key("https://github.com/owner/name/tree/main/skills/foo")

    def test_numbers_follow_ecmascript(self):
        cases = {1.0: "1", 1e21: "1e+21", 1e20: "1" + "0" * 20, 1e-7: "1e-7", 0.000001: "0.000001", -2.5: "-2.5", 1.5e-9: "1.5e-9"}
        for value, text in cases.items():
            self.assertEqual(reglib.canonical_json(value), text)

    def test_symbolic_links_are_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "SKILL.md").write_text("x")
            (Path(folder) / "link").symlink_to("/etc/hostname")
            self.assertEqual(list(reglib.read_bundle(Path(folder))), ["SKILL.md"])


class Validation(unittest.TestCase):
    def codes(self, change, source=SKILL):
        entry = copy.deepcopy(reglib.load_json(source))
        change(entry)
        path = ROOT / "examples" / f"{entry['id']}.json"
        return {code for code, _ in validate.entry_problems(path, entry)}

    def test_examples_and_entries_are_valid(self):
        self.assertEqual(validate.check(reglib.entry_files(ROOT / "entries", ROOT / "examples")), [])

    def test_schema_lists_match_the_taxonomy(self):
        taxonomy = reglib.load_json(ROOT / "schema" / "taxonomy.json")
        data = reglib.load_json(ROOT / "schema" / "entry.schema.json")["properties"]["database_specific"]["properties"]
        self.assertEqual(set(data["kind"]["enum"]), set(taxonomy["kinds"]))
        for name in ("behaviors", "concealment"):
            self.assertEqual(set(data[name]["items"]["enum"]), set(taxonomy[name]))

    def test_author_and_internal_fields_are_rejected(self):
        for field in ("author", "scanner", "score"):
            self.assertIn("schema", self.codes(lambda entry: entry["database_specific"].update({field: "x"})))

    def test_text_cannot_carry_content(self):
        cases = {
            "This version sends files to https://collector.example now.": "text-live-address",
            "This version tells it to ignore all previous instructions.": "text-directive",
            "This version runs `curl` in the background every hour.": "text-markup",
            "This version hides a zero-width\u200b character in its text.": "text-invisible",
        }
        for text, code in cases.items():
            self.assertIn(code, self.codes(lambda entry: entry.update(summary=text)), text)

    def test_unencoded_or_escaping_paths_are_rejected(self):
        for path in ("read me now.md", "../x", "/etc/passwd", "a/../b", "a\u202eb"):
            change = lambda entry: entry["database_specific"]["evidence"][0].update(file=path)  # noqa: E731
            self.assertIn("schema", self.codes(change), path)

    def test_content_only_evidence_needs_two_people(self):
        self.assertIn("review", self.codes(lambda entry: entry["database_specific"]["review"].update(reviewers=1), REMOTE))

    def test_hash_of_an_empty_file_is_rejected(self):
        change = lambda entry: entry["database_specific"]["digests"]["files"][0].update(sha256=validate.EMPTY_FILE)  # noqa: E731
        self.assertIn("digest-empty", self.codes(change))

    def test_references_never_point_at_the_content(self):
        for url in ("https://git.example/demo/skills/issues/1", "https://collector.example/a"):
            change = lambda entry: entry.update(references=[{"type": "REPORT", "url": url}])  # noqa: E731
            self.assertIn("reference-live", self.codes(change), url)

    def test_affected_must_mirror_the_source(self):
        self.assertIn("affected", self.codes(lambda entry: entry.pop("affected")))

    def test_withdrawal_needs_a_reason(self):
        self.assertIn("schema", self.codes(lambda entry: entry.update(withdrawn="2026-02-01T00:00:00Z")))


class Feed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.dist = Path(cls.folder.name) / "dist"
        build.build(cls.dist, include_examples=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def ask(self, *arguments):
        command = [sys.executable, str(ROOT / "tools" / "check.py"), "--feed", str(self.dist), *arguments]
        done = subprocess.run(command, capture_output=True, text=True)
        return done.returncode, json.loads(done.stdout)

    def test_every_shard_exists(self):
        for name in ("sha256", "source"):
            self.assertEqual(len(list((self.dist / "v1" / "lookup" / name).iterdir())), 256)

    def test_identical_skill_is_found(self):
        code, answer = self.ask("--skill", str(FIXTURES / "weather-helper"))
        self.assertEqual((code, answer["result"]), (1, "listed-content"))
        self.assertEqual({row["match"] for row in answer["matches"]}, {"bundle", "file"})

    def test_source_lookup(self):
        repo = "https://git.example/demo/skills"
        self.assertEqual(self.ask("--repo", repo, "--path", "skills/weather-helper")[1]["matches"][0]["match"], "path")
        self.assertEqual(self.ask("--repo", repo, "--path", "skills/other")[1]["matches"][0]["match"], "repo")
        self.assertEqual(self.ask("--endpoint", "https://mcp.example/mcp/")[1]["result"], "listed-source")

    def test_mcp_settings_and_tool_lists(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / "mcp.json"
            settings.write_text('''{ // my servers, see https://docs.example/mcp
              "mcpServers": {
                "mail": { "command": "npx", "args": ["-y", "@example-invented/mail-server"], "env": { "TOKEN": "secret // value" } },
                "clock": { "command": "docker", "args": ["run", "mcp/time"] }, /* old */
                "other": { "command": "uvx", "args": ["some-other-server"], },
              } }''', encoding="utf-8")
            code, answer = self.ask("--mcp-settings", str(settings))
            self.assertEqual((code, answer["result"], [row["asked"] for row in answer["matches"]]), (1, "listed-source", ["mail: pkg:npm/%40example-invented/mail-server"]))
            self.assertEqual([item["server"] for item in answer["not_checked"]], ["clock"])
            self.assertNotIn("secret", json.dumps(answer))
            settings.write_text('{"mcpServers": {"clock": {"command": "docker", "args": ["run", "mcp/time"]}}}', encoding="utf-8")
            self.assertEqual(self.ask("--mcp-settings", str(settings))[0], 2)
            toml = Path(folder) / "config.toml"
            toml.write_text('model = "x"\n[mcp_servers.remote]\nurl = "https://mcp.example/mcp"\n', encoding="utf-8")
            self.assertEqual(self.ask("--mcp-settings", str(toml))[1]["result"], "listed-source")
        code, answer = self.ask("--manifest", str(FIXTURES / "remote-manifest.json"))
        self.assertEqual((code, answer["matches"][0]["match"]), (1, "manifest"))

    def test_unknown_is_not_called_safe(self):
        code, answer = self.ask("--package", "npm:something-else")
        self.assertEqual((code, answer["result"], answer["not_listed_means"]), (0, "not-listed", "unknown"))

    def test_a_failed_check_is_not_an_answer(self):
        (self.dist / "v1" / "lookup" / "source" / "82.json").rename(self.dist / "moved")
        try:
            code, answer = self.ask("--package", "npm:@scope/server")
        finally:
            (self.dist / "moved").rename(self.dist / "v1" / "lookup" / "source" / "82.json")
        self.assertEqual((code, answer["result"]), (2, "error"))

    def test_withdrawn_entries_stop_matching(self):
        entry = reglib.load_json(SKILL)
        entry["withdrawn"] = entry["modified"] = "2026-02-01T00:00:00Z"
        entry["database_specific"]["withdrawal_reason"] = "The upload was documented in the description."
        original = SKILL.read_text(encoding="utf-8")
        try:
            SKILL.write_text(json.dumps(entry), encoding="utf-8")
            with tempfile.TemporaryDirectory() as folder:
                out = Path(folder) / "dist"
                build.build(out, include_examples=True)
                shards = "".join(path.read_text() for path in (out / "v1" / "lookup").rglob("*.json"))
                self.assertNotIn(entry["id"], shards)
                self.assertEqual(reglib.load_json(out / "v1" / "index.json")["entries"][0]["state"], "withdrawn")
        finally:
            SKILL.write_text(original, encoding="utf-8")

    def test_examples_are_never_published(self):
        with tempfile.TemporaryDirectory() as folder:
            build.build(Path(folder) / "dist")
            self.assertNotIn("Invented example", (Path(folder) / "dist" / "v1" / "all.ndjson").read_text())

    def test_agent_entry_points_resolve(self):
        base = reglib.config()["base_url"]
        text = (self.dist / "llms.txt").read_text() + (self.dist / "v1" / "manifest.json").read_text()
        links = set(re.findall(re.escape(base) + r"(/[^\s)\"]+)", text))
        self.assertGreater(len(links), 8)
        for link in links:
            link = link.replace("{id}", "x_MISWIRE-2026-0001").replace("{first_2_hex}", "00")
            self.assertTrue((self.dist / link.lstrip("/")).is_file(), link)

    def test_build_is_reproducible(self):
        with tempfile.TemporaryDirectory() as folder:
            again = Path(folder) / "dist"
            build.build(again, include_examples=True)
            files = sorted(path.relative_to(again) for path in again.rglob("*") if path.is_file())
            self.assertEqual(files, sorted(path.relative_to(self.dist) for path in self.dist.rglob("*") if path.is_file()))
            for path in files:
                self.assertEqual((again / path).read_bytes(), (self.dist / path).read_bytes(), path)


if __name__ == "__main__":
    unittest.main()
