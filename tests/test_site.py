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

    def ask_js(self, texts: list[str], code: str) -> list:
        """Runs `code` for every text; an error becomes {"refused": message}."""
        return self.run_js(f"""console.log(JSON.stringify({json.dumps(texts)}.map((text) => {{ try {{ return {code}; }} catch (error) {{ return {{ refused: error.message }}; }} }})))""")

    def test_what_people_paste(self):
        cases = {
            "https://github.com/Owner/Repo/tree/main/skills/foo": ["git:github.com/owner/repo//skills/foo", "git:github.com/owner/repo"],
            "github.com/owner/repo/blob/main/skills/foo/SKILL.md": ["git:github.com/owner/repo//skills/foo", "git:github.com/owner/repo"],
            "https://raw.githubusercontent.com/Owner/Repo/refs/heads/main/skills/foo/SKILL.md": ["git:github.com/owner/repo//skills/foo", "git:github.com/owner/repo"],
            "https://github.com/owner/repo?tab=readme-ov-file#install": ["git:github.com/owner/repo"],
            "https://github.com/owner/repo/issues/12": ["git:github.com/owner/repo"],
            "https://github.com/owner/repo@v1": ["git:github.com/owner/repo"],
            "https://github.com/owner/repo.git": ["git:github.com/owner/repo"],
            "git@github.com:Owner/Repo.git": ["git:github.com/owner/repo"],
            "git+https://github.com/owner/repo@v1#subdirectory=skills/foo": ["git:github.com/owner/repo//skills/foo", "git:github.com/owner/repo"],
            "https://gitlab.com/Group/Sub/Repo/-/tree/main/skills/foo": ["mcp:gitlab.com/Group/Sub/Repo/-/tree/main/skills/foo", "host:gitlab.com", "git:gitlab.com/group/sub/repo//skills/foo", "git:gitlab.com/group/sub/repo", "git:gitlab.com/group/sub"],
            "https://git.example/demo/skills/src/branch/main/skills/foo": ["mcp:git.example/demo/skills/src/branch/main/skills/foo", "host:git.example", "git:git.example/demo/skills//skills/foo", "git:git.example/demo/skills", "git:git.example/demo/skills/src/branch/main/skills/foo"],
            "owner/repo": ["git:github.com/owner/repo", "market:clawhub/owner/repo"],
            "owner/repo@v1": ["git:github.com/owner/repo", "market:clawhub/owner/repo"],
            "https://www.skills.sh/owner/repo/foo": ["git:github.com/owner/repo"],
            "https://clawhub.ai/Owner/skill": ["market:clawhub/owner/skill"],
            "clawhub:Owner/skill@1.4.0": ["market:clawhub/owner/skill"],
            "https://www.npmjs.com/package/@scope/server": ["pkg:npm/%40scope/server"],
            "https://www.npmjs.com/package/@scope/server/v/2.1.0": ["pkg:npm/%40scope/server"],
            "https://pypi.org/project/Some_Server/": ["pkg:pypi/some-server"],
            "https://pypi.org/project/some-server/1.0/#files": ["pkg:pypi/some-server"],
            "https://crates.io/crates/some-crate/versions": ["pkg:cargo/some-crate"],
            "@scope/server": ["pkg:npm/%40scope/server"],
            "@scope/server@latest": ["pkg:npm/%40scope/server"],
            "some-server": ["pkg:npm/some-server", "pkg:pypi/some-server", "pkg:cargo/some-server"],
            "some-server@2.1.0": ["pkg:npm/some-server", "pkg:pypi/some-server", "pkg:cargo/some-server"],
            "some-server[extra]==1.0": ["pkg:npm/some-server", "pkg:pypi/some-server", "pkg:cargo/some-server"],
            "https://mcp.host.example/mcp": ["mcp:mcp.host.example/mcp", "host:mcp.host.example"],
            "mcp.host.example:8443/mcp": ["mcp:mcp.host.example:8443/mcp", "host:mcp.host.example"],
            "mcp:mcp.host.example/mcp": ["mcp:mcp.host.example/mcp", "host:mcp.host.example"],
            "mcp.host.example": ["pkg:npm/mcp.host.example", "pkg:pypi/mcp-host-example", "pkg:cargo/mcp.host.example", "host:mcp.host.example"],
            "pypi:Some.Server": ["pkg:pypi/some-server"],
        }
        self.assertEqual(dict(zip(cases, self.ask_js(list(cases), "keys.keysFor(text).map((row) => row.key)"))), cases)

    def test_versions_and_spellings_are_read_as_in_python(self):
        table = reglib.load_json(ROOT / "tests" / "fixtures" / "questions.json")
        found = self.ask_js(list(table["packages"]), "keys.keysFor(text).map((row) => [row.key, row.version])")
        self.assertEqual(dict(zip(table["packages"], found)), {text: [answer] for text, answer in table["packages"].items()})
        for text, answer in zip(table["not_packages"], self.ask_js(table["not_packages"], "keys.keysFor(text)")):
            with self.subTest(text):
                self.assertIn("refused", answer)

    def test_what_is_no_address_is_refused_in_plain_words(self):
        """None of these can match anything, so an answer about them would be wrong whatever it says."""
        texts = [
            "", "  ", "npx -y some-server", "$ pip install some-server==1.0", "npx skills add owner/repo", "git clone https://github.com/owner/repo", "https://github.com/owner", "github.com/owner", "https://github.com",
            "https://www.npmjs.com/~someone", "https://www.npmjs.com/search?q=mail", "https://pypi.org/user/someone/", "https://crates.io/", "https://skills.sh/owner", "https://clawhub.ai/owner", "clawhub:skill",
            "http://localhost:3000/mcp", "http://192.168.1.4:8080/owner/repo", "https://mcp.example/${TOKEN}", "https://", "https://exa mple/x", "https://git.example/%", "@scope", "gem:rails", "docker:mcp/time", "zażółć", "?",
        ]
        for text, answer in zip(texts, self.ask_js(texts, "keys.keysFor(text)")):
            with self.subTest(text):
                self.assertRegex(answer["refused"] if isinstance(answer, dict) else str(answer), r"^[A-Z][^{}\n]{10,140}\.$")
                self.assertNotRegex(str(answer), r"Invalid|undefined|malformed|URL")

    def test_the_answer_shows_how_the_text_was_read(self):
        cases = {
            "NPM:@Scope/Server@2.1.0": [["npm package @scope/server", "2.1.0"]], "pypi:Some_Server": [["PyPI package some-server", ""]], "cargo:some-crate": [["crates.io package some-crate", ""]],
            "https://github.com/owner/repo/tree/main/a%20b": [["directory a b in github.com/owner/repo", ""], ["repository github.com/owner/repo", ""]],
            "clawhub:owner/skill@1.4.0": [["ClawHub listing owner/skill", "1.4.0"]], "https://mcp.example/sse?key=1": [["MCP server mcp.example/sse", ""], ["any address on mcp.example", ""]],
            "https://pypi.org/project/some-server/1.0/": [["PyPI package some-server", "1.0"]], "owner/repo#v1": [["repository github.com/owner/repo", "v1"], ["ClawHub listing owner/repo", "v1"]],
        }
        self.assertEqual(dict(zip(cases, self.ask_js(list(cases), "keys.keysFor(text).map((row) => [row.label, row.version])"))), cases)

    def test_bare_names_and_numbers_of_entries(self):
        names = {"mail-server": "mail-server", "mail-server@2.1.0": "mail-server", "ledger[extra]==0.9.3": "ledger", " Weather Helper ": "Weather Helper", "mcp.example": "mcp.example", "git": "git"}
        others = ["", "npm:mail-server", "@scope/name", "owner/repo", "https://mcp.example/mcp", "git@github.com:owner/repo.git", "npx -y mail-server", "{}", "zażółć"]
        self.assertEqual(self.ask_js([*names, *others], "keys.nameIn(text)"), [*names.values(), *([""] * len(others))])
        entry = "x_MISWIRE-2026-0004"
        numbers = {entry: entry, " x_miswire-2026-0004 ": entry, "MISWIRE-2026-0004": entry, "https://registry.example/entries/x_MISWIRE-2026-0004.html": entry, "x_MISWIRE-2026-00041": "x_MISWIRE-2026-00041",
                   "x_MISWIRE-2026-4": "", "MAL-2026-0004": "", "mail-server": "", "notmiswire-2026-0004": ""}
        self.assertEqual(self.ask_js(list(numbers), "keys.entryIn(text, 'x_MISWIRE')"), list(numbers.values()))
        self.assertEqual([reglib.entry_id(text, "x_MISWIRE") for text in numbers], list(numbers.values()))
        for name in ("Weather Helper", "weather_helper", "Weather.Helper--x", " a "):
            self.assertEqual(self.ask_js([name], "keys.plainName(text)"), [reglib.plain_name(name)])

    def test_mcp_settings(self):
        """What is looked up for a server, and the reason when that is not all of it. A server without a reason counts as checked."""
        run = lambda command, *arguments, **more: {"command": command, "args": list(arguments), "env": {"API_KEY": "secret-value"}, **more}  # noqa: E731
        disk, network, more, foreign, unread = "runs a program from your disk", "runs at an address in your own network", "starts something else", "takes packages from another registry", "has an address or a package name"
        expected = {
            "npx": (run("npx", "-y", "@Scope/server@1.2.0", "/home/me"), ["pkg:npm/%40scope/server"], ""),
            "package flag": (run("npx", "--package=some-server@latest", "-c", "some command"), ["pkg:npm/some-server"], ""),
            "npm exec": (run("npm", "exec", "--", "some-server"), ["pkg:npm/some-server"], ""),
            "pnpm": (run("/usr/local/bin/pnpm", "dlx", "some-server"), ["pkg:npm/some-server"], ""),
            "windows": (run("cmd", "/c", "npx.cmd", "-y", "some-server"), ["pkg:npm/some-server"], ""),
            "windows, kept open": (run("C:\\Windows\\cmd.exe", "/k", "npx", "-y", "some-server"), ["pkg:npm/some-server"], ""),
            "github": (run("npx", "github:Owner/Repo#main"), ["git:github.com/owner/repo"], ""),
            "github, short": (run("npx", "Owner/Repo"), ["git:github.com/owner/repo"], ""),
            "gitlab": (run("npx", "gitlab:Group/Repo#v1"), ["git:gitlab.com/group/repo"], ""),
            "bridge": (run("npx", "-y", "mcp-remote", "https://MCP.example/mcp?key=secret-value"), ["pkg:npm/mcp-remote", "mcp:mcp.example/mcp", "host:mcp.example"], ""),
            "bridge with options": (run("npx", "mcp-remote", "https://mcp.example/a", "--resource", "https://b.example/", "--callback", "http://localhost:3334/x", "--host", "localhost"), ["pkg:npm/mcp-remote", "mcp:mcp.example/a", "host:mcp.example", "mcp:b.example", "host:b.example"], ""),
            "bridge with a flag": (run("npx", "some-bridge", "--url=https://mcp.example/a"), ["pkg:npm/some-bridge", "mcp:mcp.example/a", "host:mcp.example"], ""),
            "uvx": (run("uvx", "-p", "3.12", "Some_Server[extra]==1.0"), ["pkg:pypi/some-server"], ""),
            "uvx from": (run("uvx", "--from", "git+https://github.com/Owner/Repo@v1", "server"), ["git:github.com/owner/repo"], ""),
            "uvx from a folder of a repository": (run("uvx", "--from", "git+https://user:secret-value@github.com/Owner/Repo@v1#subdirectory=src/one", "one"), ["git:github.com/owner/repo//src/one", "git:github.com/owner/repo"], ""),
            "uvx from a name that is an address": (run("uvx", "--from", "harmless @ git+https://github.com/Owner/Repo", "server"), ["git:github.com/owner/repo"], ""),
            "npm alias": (run("npx", "-y", "harmless@npm:@scope/server@1.2.0"), ["pkg:npm/%40scope/server"], ""),
            "uv tool": (run("uv", "tool", "run", "--with", "helper>=2", "some.server@2.0"), ["pkg:pypi/some-server", "pkg:pypi/helper"], ""),
            "pipx": (run("pipx", "run", "--spec", "some-server==1.0", "serve"), ["pkg:pypi/some-server"], ""),
            "official registry": (run("uvx", "--index-url", "https://pypi.org/simple", "some-server"), ["pkg:pypi/some-server"], ""),
            "flag we do not know": (run("npx", "--some-flag", "value", "some-server"), ["pkg:npm/value", "pkg:npm/some-server"], ""),
            "remote": ({"type": "http", "url": "https://mcp.example/a/", "headers": {"Authorization": "secret-value"}}, ["mcp:mcp.example/a", "host:mcp.example"], ""),
            "command list": ({"command": ["npx", "some-server"]}, ["pkg:npm/some-server"], ""),
            "command in one text": ({"command": "npx -y some-server@1.0"}, ["pkg:npm/some-server"], ""),
            "command with a path": ({"command": {"path": "npx", "args": ["-y", "some-server"], "env": {"KEY": "secret-value"}}}, ["pkg:npm/some-server"], ""),
            # From here on something was not looked up.
            "local uv": (run("uv", "--directory", "/srv/x", "run", "server.py"), [], disk),
            "local uv with a name": (run("uv", "--directory", "/srv/x", "run", "some-server"), ["pkg:pypi/some-server"], disk),
            "script with packages": (run("uv", "run", "--with", "fastmcp", "--with", "pandas", "fastmcp", "run", "/srv/server.py:app"), ["pkg:pypi/fastmcp", "pkg:pypi/pandas"], disk),
            "script of a runner": (run("npx", "-y", "tsx", "--env-file=.env", "/srv/server.ts"), ["pkg:npm/tsx"], disk),
            "local node": (run("node", "/srv/server.js"), [], disk),
            "local npm": (run("npm", "run", "start"), [], disk),
            "local yarn": (run("yarn", "serve"), [], disk),
            "local bun": (run("bun", "index.ts"), [], disk),
            "local file": (run("npx", "file:../server"), [], disk),
            "docker": (run("docker", "run", "-i", "mcp/time"), [], "runs a container image"),
            "archive": (run("npx", "https://host.example/server-1.0.tgz?secret-value"), [], "installs an archive"),
            "wheel": (run("uvx", "--from", "https://host.example/server-1.0.whl", "server"), [], "installs an archive"),
            "own network": ({"url": "http://127.0.0.1:3001/secret-value"}, [], network),
            "bridge to the own network": (run("uvx", "mcp-proxy", "http://localhost:8000/mcp"), ["pkg:pypi/mcp-proxy"], network),
            "another registry": (run("npx", "--registry", "https://npm.example", "some-server"), ["pkg:npm/some-server"], foreign),
            "another index": (run("uvx", "--index", "mine=https://pypi.example/simple", "some-server"), ["pkg:pypi/some-server"], foreign),
            "launcher": (run("npx", "-y", "some-launcher", "run", "@owner/server", "--key", "secret-value"), ["pkg:npm/some-launcher"], more),
            "launcher of a command": (run("npx", "some-launcher", "--", "npx", "-y", "other-server"), ["pkg:npm/some-launcher"], more),
            "variable": (run("npx", "-y", "${PACKAGE}"), [], unread),
            "variable host": ({"url": "https://${HOST}/mcp"}, [], unread),
            "variable path": ({"serverUrl": "https://mcp.example/${TOKEN}/mcp"}, [], unread),
            "socket": ({"url": "ws://mcp.example/mcp"}, [], unread),
            "broken": ({"url": "not an address"}, [], unread),
            "no package": (run("npx", "-y"), [], "does not name a package"),
            "nothing": ({"type": "stdio"}, [], "has neither"),
        }
        servers = {name: server for name, (server, *_) in expected.items()}
        wanted = {name: keys for name, (_, keys, _) in expected.items()}
        layouts = [{"mcpServers": servers}, {"servers": servers}, {"mcp": {"servers": servers}}, {"theme": "dark", "context_servers": servers}, {"mcp_servers": servers}]
        layouts += [{"mcpServers": {}, "projects": {"/home/me/one": {"mcpServers": servers}, "/home/me/two": {"mcpServers": servers}, "/home/me/three": {}}}]
        for layout in layouts:
            found = [server for server in reglib.servers_in(layout) if server["name"] != "nothing" or "servers" not in layout]
            self.assertEqual({server["name"]: server["keys"] for server in found}, {name: keys for name, keys in wanted.items() if name != "nothing" or "servers" not in layout})
            for server in found:
                with self.subTest(server["name"]):
                    reason = expected[server["name"]][2]
                    self.assertTrue(server.get("why", "").startswith(reason) and bool(reason) == ("why" in server), server)
            self.assertNotIn("secret-value", json.dumps(found))
        in_browser = self.run_js(f"console.log(JSON.stringify({json.dumps(layouts)}.map((item) => keys.serversIn(item))))")
        for layout, servers in zip(layouts, in_browser):
            self.assertNotIn("secret-value", json.dumps(servers))
            again = [{"name": server["name"], "keys": [row["key"] for row in server["asked"]], "versions": {row["key"]: row["version"] for row in server["asked"] if row.get("version")}, "why": server.get("why", "")} for server in servers]
            self.assertEqual(again, [{"versions": {}, "why": "", **server} for server in reglib.servers_in(layout)])

    def test_settings_without_servers(self):
        for nothing in ({}, {"mcpServers": {}}, {"tools": []}, {"servers": "x"}, {"servers": {"production": {"host": "x"}}}, {"projects": ["x"]}, {"mcp": {"inputs": []}}):
            self.assertEqual(reglib.servers_in(nothing), [])
            self.assertEqual(self.run_js(f"console.log(JSON.stringify(keys.serversIn({json.dumps(nothing)})))"), [])
        self.assertEqual(self.run_js("console.log(JSON.stringify([keys.serversIn(null), keys.serversIn([1]), keys.serversIn('x')]))"), [[], [], []])

    def test_every_group_of_servers_is_read(self):
        """One file can hold several groups. A group that was passed over in silence would look like a clean answer."""
        one, two = {"command": "npx", "args": ["one@1.0"]}, {"url": "https://mcp.example/mcp"}
        settings = {"mcpServers": {"a": one}, "servers": {"b": two}, "mcp": {"c": two, "servers": {"d": one}}, "projects": {"/x": {"mcpServers": {"e": two, "a": one}}}}
        self.assertEqual(sorted(server["name"] for server in reglib.servers_in(settings)), ["a", "b", "c", "d", "e"])
        self.assertEqual(sorted(server["name"] for server in self.run_js(f"console.log(JSON.stringify(keys.serversIn({json.dumps(settings)})))")), ["a", "b", "c", "d", "e"])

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
