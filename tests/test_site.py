import copy
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build  # noqa: E402
import pages  # noqa: E402
import reglib  # noqa: E402


class Page(HTMLParser):
    def __init__(self, text: str):
        super().__init__()
        self.tags: list[tuple[str, dict]] = []
        self.inline = 0
        self.script = False
        self.feed(text)

    def handle_starttag(self, tag, attributes):
        self.tags.append((tag, dict(attributes)))
        self.script = tag in ("script", "style")

    def handle_endtag(self, tag):
        self.script = False

    def handle_data(self, data):
        self.inline += self.script and bool(data.strip())


class Site(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.out = cls.folder / "site"
        build.build(cls.out, include_examples=True)
        cls.pages = {path.relative_to(cls.out).as_posix(): Page(path.read_text(encoding="utf-8")) for path in cls.out.rglob("*.html")}

    def test_every_internal_link_leads_somewhere(self):
        base = reglib.config()["base_url"]
        for name, page in self.pages.items():
            for tag, attributes in page.tags:
                for target in filter(None, (attributes.get("href"), attributes.get("src"))):
                    if target.startswith(base):
                        path = self.out / target.removeprefix(base).lstrip("/")
                    elif re.match(r"[a-z]+:", target):
                        continue
                    else:
                        path = (self.out / name).parent / target
                    with self.subTest(page=name, target=target):
                        self.assertTrue(path.is_file() or (path / "index.html").is_file())

    def test_pages_load_nothing_from_elsewhere_and_run_nothing_inline(self):
        for name, page in self.pages.items():
            with self.subTest(name):
                self.assertEqual(page.inline, 0)
                for tag, attributes in page.tags:
                    self.assertFalse([key for key in attributes if key.startswith("on") or key == "style"])
                    if tag in ("script", "img", "link") and attributes.get("rel") != "canonical":
                        self.assertNotRegex(attributes.get("src") or attributes.get("href"), r"^(?:https?:)?//(?!registry\.example)")
                self.assertIn(("meta", {"http-equiv": "Content-Security-Policy", "content": pages.POLICY}), page.tags)
        self.assertNotRegex((self.out / "style.css").read_text(encoding="utf-8"), r"url\((?!fonts/)|@import")

    def test_only_reports_and_our_own_addresses_are_links(self):
        for path in (ROOT / "examples").glob("*.json"):
            entry = reglib.load_json(path)
            page = self.pages[f"entries/{entry['id']}.html"]
            links = {attributes["href"] for tag, attributes in page.tags if tag == "a" and attributes["href"].startswith("http")}
            allowed = {item["url"] for item in entry.get("references", [])} | {reglib.config()["repository"]}
            self.assertLessEqual(links, allowed)

    def test_text_from_an_entry_cannot_become_markup(self):
        entry = copy.deepcopy(reglib.load_json(ROOT / "examples" / "x_MISWIRE-2026-0001.json"))
        attack = '"><img src=x onerror=alert(1)>'
        entry["summary"] = entry["details"] = attack
        data = entry["database_specific"]
        data["display_name"] = data["source"]["path"] = data["evidence"][0]["note"] = data["iocs"][0]["value"] = attack
        with mock.patch.object(pages.Site, "write", lambda self, path, title, description, body, current="": setattr(self, "body", body)):
            site = pages.Site(self.folder, reglib.config())
            site.entry(entry)
            self.assertNotIn("<img", site.body)
            site.listing([entry])
            self.assertNotIn("<img", site.body)

    def test_an_empty_registry_has_a_complete_site(self):
        empty = self.folder / "empty"
        with mock.patch.object(reglib, "entry_files", return_value=[]):
            build.build(empty)
        self.assertIn("No entries yet", (empty / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(len(list((empty / "v1" / "lookup" / "source").glob("*.json"))), 256)

    def test_withdrawn_entries_say_so(self):
        page = (self.out / "entries" / "x_MISWIRE-2026-0008.html").read_text(encoding="utf-8")
        self.assertIn("Withdrawn on 2026-02-02", page)
        self.assertNotIn("Do not install it", page)


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class BrowserCode(unittest.TestCase):
    """site/keys.js has to give the same identifiers as tools/reglib.py."""

    def run_js(self, code: str):
        script = f'import * as keys from {json.dumps((ROOT / "site" / "keys.js").as_uri())};\nimport fs from "node:fs";\n{code}'
        done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_source_keys(self):
        addresses = ["https://github.com/Example-Org/Skills.git", "git@github.com:Example-Org/Skills.git", "ssh://git@git.example:2222/A/b/", "https://www.gitlab.com/Group/Sub/Repo", "https://git.example/A/B"]
        paths = ["skills/foo", "a b/ć (1)/x+y@z", "./x//y/", "it's/100%"]
        packages = [("npm", "@Scope/Server"), ("npm", "plain.name"), ("PyPI", "Some_Server.x--y"), ("crates.io", "My-Crate")]
        endpoints = ["https://MCP.example:443/mcp/?a=1#b", "http://mcp.example:8080/a/b//", "https://mcp.example"]
        found = self.run_js(f"""console.log(JSON.stringify([
            {json.dumps(addresses)}.map((item) => keys.gitKey(item)), {json.dumps(paths)}.map(keys.encodePath),
            {json.dumps(packages)}.map(([kind, name]) => keys.packageKey(kind, name)), {json.dumps(endpoints)}.map(keys.endpointKey)]))""")
        self.assertEqual(found, [
            [reglib.git_key(item) for item in addresses], [reglib.encode_path(item) for item in paths],
            [reglib.package_key(*item) for item in packages], [reglib.endpoint_key(item) for item in endpoints],
        ])

    def test_digests(self):
        files = {"SKILL.md": "a", "scripts/run.sh": "b\n", "Z.txt": "", "zażółć/ń.md": "ó", "\U0001f600.md": "x", "\uff5a.md": "y", 'quote".md': "z", "tab\t.md": "t"}
        code = f"const files = Object.entries({json.dumps(files)}).map(([path, text]) => [path, new TextEncoder().encode(text)]);\nconsole.log(JSON.stringify(await keys.bundleDigest(files)))"
        self.assertEqual(f"sha256:{self.run_js(code)}", reglib.bundle_digest({path: text.encode() for path, text in files.items()}))

    def test_what_people_paste(self):
        cases = {
            "https://github.com/Owner/Repo/tree/main/skills/foo": ["git:github.com/owner/repo//skills/foo", "git:github.com/owner/repo"],
            "github.com/owner/repo/blob/main/skills/foo/SKILL.md": ["git:github.com/owner/repo//skills/foo", "git:github.com/owner/repo"],
            "owner/repo": ["git:github.com/owner/repo", "market:clawhub/owner/repo"],
            "https://www.skills.sh/owner/repo/foo": ["git:github.com/owner/repo"],
            "https://clawhub.ai/Owner/skill": ["market:clawhub/owner/skill"],
            "https://www.npmjs.com/package/@scope/server": ["pkg:npm/%40scope/server"],
            "https://pypi.org/project/Some_Server/": ["pkg:pypi/some-server"],
            "@scope/server": ["pkg:npm/%40scope/server"],
            "some-server": ["pkg:npm/some-server", "pkg:pypi/some-server", "pkg:cargo/some-server"],
            "https://mcp.host.example/mcp": ["mcp:mcp.host.example/mcp"],
            "pypi:Some.Server": ["pkg:pypi/some-server"],
        }
        found = self.run_js(f"console.log(JSON.stringify({json.dumps(list(cases))}.map((item) => keys.keysFor(item).map((row) => row.key))))")
        self.assertEqual(dict(zip(cases, found)), cases)

    def test_mcp_settings(self):
        run = lambda command, *arguments, **more: {"command": command, "args": list(arguments), "env": {"API_KEY": "secret-value"}, **more}  # noqa: E731
        expected = {
            "npx": (run("npx", "-y", "@Scope/server@1.2.0", "/home/me"), ["pkg:npm/%40scope/server"]),
            "package flag": (run("npx", "--package=some-server@latest", "-c", "some command"), ["pkg:npm/some-server"]),
            "npm exec": (run("npm", "exec", "--", "some-server"), ["pkg:npm/some-server"]),
            "pnpm": (run("/usr/local/bin/pnpm", "dlx", "some-server"), ["pkg:npm/some-server"]),
            "windows": (run("cmd", "/c", "npx.cmd", "-y", "some-server"), ["pkg:npm/some-server"]),
            "github": (run("npx", "github:Owner/Repo#main"), ["git:github.com/owner/repo"]),
            "bridge": (run("npx", "-y", "mcp-remote", "https://MCP.example/mcp?key=secret-value"), ["pkg:npm/mcp-remote", "mcp:mcp.example/mcp"]),
            "uvx": (run("uvx", "-p", "3.12", "Some_Server[extra]==1.0"), ["pkg:pypi/some-server"]),
            "uvx from": (run("uvx", "--from", "git+https://github.com/Owner/Repo@v1", "server"), ["git:github.com/owner/repo"]),
            "uv tool": (run("uv", "tool", "run", "--with", "helper>=2", "some.server@2.0"), ["pkg:pypi/some-server", "pkg:pypi/helper"]),
            "remote": ({"type": "http", "url": "https://mcp.example/a/", "headers": {"Authorization": "secret-value"}}, ["mcp:mcp.example/a"]),
            "local uv": (run("uv", "--directory", "/srv/x", "run", "server.py"), []),
            "local node": (run("node", "/srv/server.js"), []),
            "docker": (run("docker", "run", "-i", "mcp/time"), []),
            "broken": ({"url": "not an address"}, []),
            "command list": ({"command": ["npx", "some-server"]}, ["pkg:npm/some-server"]),
        }
        servers = {name: server for name, (server, _) in expected.items()}
        wanted = {name: keys for name, (_, keys) in expected.items()}
        layouts = [{"mcpServers": servers}, {"servers": servers}, {"mcp": {"servers": servers}}, {"mcp": servers}, {"theme": "dark", "context_servers": servers}]
        for layout in layouts:
            found = reglib.servers_in(layout)
            self.assertEqual({server["name"]: server["keys"] for server in found}, wanted)
            self.assertNotIn("secret-value", json.dumps(found))
        in_browser = self.run_js(f"console.log(JSON.stringify({json.dumps(layouts)}.map((item) => keys.serversIn(item))))")
        for servers in in_browser:
            self.assertEqual({server["name"]: [row["key"] for row in server["asked"]] for server in servers}, wanted)
            self.assertNotIn("secret-value", json.dumps(servers))
            self.assertEqual({server["name"]: server.get("why") for server in servers}, {server["name"]: server.get("why") for server in found})
        for nothing in ({}, {"mcpServers": {}}, {"tools": []}, {"servers": "x"}):
            self.assertEqual(reglib.servers_in(nothing), [])
        self.assertEqual(self.run_js("console.log(JSON.stringify([keys.serversIn({}), keys.serversIn(null), keys.serversIn({ servers: 'x' })]))"), [[], [], []])

    def test_settings_with_comments(self):
        text = '{ // a "comment"\n "a": "http://x // not a comment", /* , } */ "b": [1, 2,], "c": "\\\\\\",}", }'
        self.assertEqual(self.run_js(f"console.log(JSON.stringify(keys.parseSettings({json.dumps(text)})))"), {"a": "http://x // not a comment", "b": [1, 2], "c": '\\",}'})

    def test_manifest_digest(self):
        manifest = reglib.load_json(ROOT / "tests" / "fixtures" / "remote-manifest.json")
        manifest["tools"].append({"name": "\U0001f600", "inputSchema": {"b": [1.0, 1e21, 1e-7, 0.1, -0.0, True, None], "a": {"ż": "\u2028\n\"", "\uff5a": 1, "\U0001f600": 2}}})
        code = f"const data = {json.dumps(manifest)};\nconsole.log(JSON.stringify(await keys.manifestDigest(data.tools, data.prompts)))"
        self.assertEqual(f"sha256:{self.run_js(code)}", reglib.manifest_digest(manifest["tools"], manifest["prompts"]))

    def test_zip_archives_and_skills_inside_a_folder(self):
        import zipfile

        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "a.zip"
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as file:
                for name, text in (("repo/one/SKILL.md", "one"), ("repo/one/run.sh", "x" * 5000), ("repo/two/SKILL.md", "two"), ("repo/README.md", "no skill")):
                    file.writestr(name, text)
            found = self.run_js(f"""const files = await keys.unzip(new Uint8Array(fs.readFileSync({json.dumps(str(archive))})));
                const skills = keys.skillsIn(files);
                console.log(JSON.stringify(await Promise.all(skills.map(async (skill) => [skill.name, await keys.bundleDigest(skill.files)]))))""")
        self.assertEqual(found, [
            ["one", reglib.bundle_digest({"SKILL.md": b"one", "run.sh": b"x" * 5000}).removeprefix("sha256:")],
            ["two", reglib.bundle_digest({"SKILL.md": b"two"}).removeprefix("sha256:")],
        ])


if __name__ == "__main__":
    unittest.main()
