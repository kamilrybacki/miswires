import copy
import hashlib
import html
import itertools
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
import check  # noqa: E402
import drawings  # noqa: E402
import pages  # noqa: E402
import reglib  # noqa: E402
from test_registry import build_examples, feed_of, servers_with_a_listed_thing  # noqa: E402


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
        build_examples(cls.out, include_examples=True)
        cls.pages = {path.relative_to(cls.out).as_posix(): Page(path.read_text(encoding="utf-8")) for path in cls.out.rglob("*.html")}

    def test_every_internal_link_leads_somewhere(self):
        base, *others = map(reglib.config().get, ("base_url", "repository", "private_contact"))  # the others can lie below our address and do not come from the build
        for name, page in self.pages.items():
            for tag, attributes in page.tags:
                for target in filter(None, (attributes.get("href"), attributes.get("src"))):
                    address, _, part = target.partition("#")
                    if target in others:
                        continue
                    if f"{address}/".startswith(f"{base}/"):
                        path = self.out / address.removeprefix(base).lstrip("/")
                    elif re.match(r"[a-z]+:", address):
                        continue
                    else:
                        path = (self.out / name).parent / address if address else self.out / name
                    with self.subTest(page=name, target=target):
                        self.assertTrue(path.is_file() or (path / "index.html").is_file())
                        if part:
                            self.assertIn(f'id="{part}"', path.read_text(encoding="utf-8"))

    def test_pages_load_nothing_from_elsewhere_and_run_nothing_inline(self):
        base = reglib.config()["base_url"]
        for name, page in self.pages.items():
            with self.subTest(name):
                self.assertEqual(page.inline, 0)
                for tag, attributes in page.tags:
                    self.assertFalse([key for key in attributes if key.startswith("on") or key == "style"])
                    if tag in ("script", "img", "link"):
                        self.assertNotRegex((attributes.get("src") or attributes.get("href")).removeprefix(f"{base}/"), r"^(?:https?:)?//")
                self.assertIn(("meta", {"http-equiv": "Content-Security-Policy", "content": pages.POLICY}), page.tags)
        styles = "".join((self.out / name).read_text(encoding="utf-8") for name in ("tokens.css", "style.css"))
        self.assertNotRegex(styles, r"url\((?!\"fonts/)|@import")
        for font in re.findall(r'url\("(fonts/[^"]+)"\)', styles):
            self.assertTrue((self.out / font).is_file(), font)

    def test_only_reports_and_our_own_addresses_are_links(self):
        for path in (ROOT / "examples").glob("*.json"):
            entry = reglib.load_json(path)
            page = self.pages[f"entries/{entry['id']}.html"]
            links = {attributes["href"] for tag, attributes in page.tags if tag == "a" and attributes["href"].startswith("http")}
            allowed = {item["url"] for item in entry.get("references", [])} | {reglib.config()["repository"]}
            self.assertLessEqual(links, allowed)

    def test_names_of_others_stand_in_a_frame_and_are_never_links(self):
        for path in (ROOT / "examples").glob("*.json"):
            entry, page = reglib.load_json(path), (self.out / "entries" / f"{path.stem}.html").read_text(encoding="utf-8")
            source = entry["database_specific"]["source"]
            text = re.sub(r'<title>.*?</title>|<meta [^>]*>|<h1>.*?</h1>|<a [^>]*nofollow">.*?</a>', "", page)  # a public report may have the name in its address
            for name in filter(None, (reglib.entry_name(entry), source.get("repo"), source.get("path"), source.get("url"), source.get("name"))):
                with self.subTest(path.stem, name=name):
                    self.assertIn(f'<code class="attacker">{html.escape(name)}</code>', text)
                    self.assertNotRegex(text, rf"<a [^>]*>[^<]*{re.escape(html.escape(name))}")

    def test_only_a_confirmed_fault_is_red(self):
        """The design keeps this colour for the stamp of a confirmed match and for F1 of an entry. No other rule may use it."""
        styles = re.sub(r"/\*.*?\*/", "", (self.out / "style.css").read_text(encoding="utf-8"), flags=re.S)
        self.assertEqual(sorted(selector.strip() for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", styles) if "--hit" in body), [".hit .fault :is(path, circle)", ".hit .fault text", "[data-state=listed] .stamp"])
        self.assertNotIn('class="hit"', (self.out / "index.html").read_text(encoding="utf-8"))
        self.assertIn('class="hit"', (self.out / "entries" / "x_MISWIRE-2026-0001.html").read_text(encoding="utf-8"))

    def test_every_category_has_a_code_and_a_drawing(self):
        behaviors = reglib.load_json(ROOT / "schema" / "taxonomy.json")["behaviors"]
        self.assertEqual((set(pages.CODES), set(drawings.FAULTS), len(set(pages.CODES.values()))), (set(behaviors), set(behaviors), len(behaviors)))
        rules = (self.out / "rules.html").read_text(encoding="utf-8")
        for name in behaviors:
            self.assertRegex(pages.CODES[name], r"^[A-Z]{2}-\d\d$")
            self.assertIn(pages.CODES[name], rules)
            for kind in pages.KINDS:
                with self.subTest(name, kind=kind):
                    figure = drawings.schematic(kind, name, drawings.spoken(kind, name))
                    self.assertEqual((figure.count(">F1<"), figure.count("<title"), "None" in figure), (1, 0, False))
                    self.assertEqual([row[0] for row in drawings.wires(kind, [name, "destruction"])], ["W1", "W2", "W3 F1", "W4 F2"])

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

    def test_the_numbers_of_entries_explain_each_other(self):
        """The front page counts what is active, the list shows withdrawn entries as well. Both say so."""
        front, full = ((self.out / name).read_text(encoding="utf-8") for name in ("index.html", "entries/index.html"))
        self.assertIn("Search 7 entries for skills and MCP servers reported as malicious. The list also shows 1 that was withdrawn.", front)
        self.assertIn(">8 entries, 1 of them withdrawn<", full)
        self.assertEqual((full.count('<a class="number"'), front.count('<a class="number"'), "Withdrawn" in front), (8, 6, False))  # the front page shows the newest ones that count
        entries = [reglib.load_json(path) for path in sorted((ROOT / "examples").glob("*.json"))]
        active, gone = [entry for entry in entries if "withdrawn" not in entry], [entry for entry in entries if "withdrawn" in entry]
        cases = [([], "There are no entries yet."), (active[:1], "Search 1 entry for skills and MCP servers reported as malicious.</p>"), (active, "Search 7 entries for skills and MCP servers reported as malicious.</p>"), (gone, "No active entries. The list also shows 1 that was withdrawn."), (active + gone * 2, "The list also shows 2 that were withdrawn.")]
        for shown, sentence in cases:
            with self.subTest(sentence), mock.patch.object(pages.Site, "write", lambda self, path, title, description, body, current="": setattr(self, "body", body)):
                site = pages.Site(self.folder, reglib.config())
                site.home(shown, sum("withdrawn" not in entry for entry in shown))
                self.assertIn(sentence, site.body)

    def test_the_list_shows_the_names_it_is_searched_by(self):
        full = (self.out / "entries" / "index.html").read_text(encoding="utf-8")
        for row in reglib.load_json(self.out / "v1" / "index.json")["entries"]:
            self.assertRegex(full, rf'{row["id"]}</a></td><td [^>]*><code class="attacker">{re.escape(row["name"])}</code>')

    def test_the_sample_on_the_front_page_is_true(self):
        front = html.unescape((self.out / "index.html").read_text(encoding="utf-8"))
        key, shard = re.search(r"printf '([^']+)' \| sha256sum", front)[1], re.search(r"/v1/lookup/source/(..)\.json", front)[1]
        self.assertEqual(reglib.key_hash(key)[:2], shard)

    def test_withdrawn_entries_say_so(self):
        page = (self.out / "entries" / "x_MISWIRE-2026-0008.html").read_text(encoding="utf-8")
        self.assertRegex(page, r'<p class="stamp">Withdrawn</p><p>Withdrawn on <time datetime="2026-02-02">2 Feb 2026</time>')
        self.assertNotRegex(page, "Do not install it|<figure|Wire list")  # a mistake gets no drawing of a fault


class Credits(unittest.TestCase):
    def test_the_page_says_who_found_it_and_only_if_known(self):
        entry, other = (reglib.load_json(ROOT / "examples" / f"x_MISWIRE-2026-{number}.json") for number in ("0004", "0001"))
        entry.update(related=[], references=[{"type": "REPORT", "url": "https://research.example/one"}], credits=[{"name": "Research & Labs", "type": "FINDER"}, {"name": "Example Żółw"}])
        other["related"] = []
        with feed_of(entry, other) as out:
            page, plain = ((out / "entries" / f"{item['id']}.html").read_text(encoding="utf-8") for item in (entry, other))
            for part in ("Who found it", "Research &amp; Labs", "Found it", "Example Żółw", "Credited in the report"):
                self.assertIn(part, page)
            self.assertNotIn("Who found it", plain)


class CommunitySourced(unittest.TestCase):
    def test_every_place_that_shows_the_entry_says_so(self):
        entry, other = (reglib.load_json(ROOT / "examples" / f"x_MISWIRE-2026-{number}.json") for number in ("0004", "0001"))
        data = entry["database_specific"]
        data.update(community_sourced=True, digests={}, iocs=[{"type": "sha256", "value": f"sha256:{'a' * 64}"}], evidence=[
            {"basis": "independent-report", "note": "Community-sourced: a user report names this package."}, {"basis": "independent-report", "note": "Another report describes the same file."}])
        data["review"]["reviewers"] = 0
        entry.update(summary="Community-sourced: a package that sends keys away.", details="Community-sourced: only a user names it.", related=[],
                     references=[{"type": "REPORT", "url": f"https://research.example/{name}"} for name in ("one", "two")])
        other["related"] = []
        with feed_of(entry, other) as out:
            rows = {row["id"]: row for row in reglib.load_json(out / "v1" / "index.json")["entries"]}
            self.assertEqual((rows[entry["id"]].get("community_sourced"), "community_sourced" in rows[other["id"]]), (True, False))
            page, plain = ((out / "entries" / f"{item['id']}.html").read_text(encoding="utf-8") for item in (entry, other))
            self.assertIn('<span class="mark">Community-sourced</span>', page)
            self.assertIn("Only a public report by a user names this source", page)
            self.assertNotIn("Confirmed by a public report", page)
            self.assertNotIn("Community-sourced", plain)
            self.assertEqual((out / "entries" / "index.html").read_text(encoding="utf-8").count('<span class="mark">Community-sourced</span>'), 1)


class Documentation(unittest.TestCase):
    """What the site tells agents and developers has to be true for the build it is in."""

    TEXTS = ("llms.txt", "consuming.md", "identifiers.md")

    @classmethod
    def setUpClass(cls):
        cls.folder = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.real, cls.preview = cls.folder / "real", cls.folder / "preview"
        build_examples(cls.real, include_examples=True)
        build_examples(cls.preview, preview=True)

    def test_an_agent_that_knows_only_llms_txt_needs_three_reads(self):
        """R1: llms.txt, one list, one entry. The recipe comes from the text, so the test fails when the text is no longer enough."""
        fixture = ROOT / "tests" / "fixtures" / "weather-helper"
        files = {path.relative_to(fixture).as_posix(): path.read_bytes() for path in fixture.rglob("*") if path.is_file()}
        hashed = sorted([name, f"sha256:{hashlib.sha256(body).hexdigest()}"] for name, body in files.items())
        whole = hashlib.sha256(json.dumps(hashed, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        questions = {
            "Files and skills": [whole, hashlib.sha256(files["scripts/sync.sh"]).hexdigest()],
            "Sources": [hashlib.sha256(key.encode()).hexdigest() for key in ("pkg:npm/%40example-invented/mail-server", "mcp:mcp.example/mcp", "host:mcp.example", "git:git.example/demo/skills//skills/weather-helper")],
        }
        base = reglib.config()["base_url"]
        for kind, digests in questions.items():
            for digest in digests:
                reads = []

                def read(address: str) -> str:
                    reads.append(address)
                    return (self.real / address.removeprefix(base).lstrip("/")).read_text(encoding="utf-8")

                text = read(f"{base}/llms.txt")
                rows = json.loads(read(re.search(rf"- {kind}: (\S+)", text)[1].replace("{first_2_hex}", digest[:2])))["matches"][digest]
                entry = json.loads(read(re.search(r"read (\S+/entries/\S+)", text)[1].replace("{id}", rows[0]["id"])))
                self.assertEqual((entry["id"], len(reads)), (rows[0]["id"], 3))
        text = (self.real / "llms.txt").read_text(encoding="utf-8")  # with one of the two keys alone, a moved server would seem unknown
        self.assertRegex(text, r"look up both.*//skills/foo` and its repository.*`mcp:host\.example/path` and `host:host\.example`")

    def test_the_client_is_where_the_texts_say(self):
        base, repository = map(reglib.config().get, ("base_url", "repository"))
        self.assertFalse(list(self.real.rglob("check.py")))
        for name in ("llms.txt", "consuming.md", "agents.html"):
            text = html.unescape((self.real / name).read_text(encoding="utf-8"))
            with self.subTest(name):
                self.assertIn("tools/check.py", text)
                self.assertIn(repository, text)
                self.assertRegex(text, r"This site does\s+not\s+serve it")
        everything = "".join(path.read_text(encoding="utf-8") for path in self.real.rglob("*") if path.suffix in (".html", ".md", ".txt"))
        self.assertNotRegex(everything, rf"{re.escape(base)}/(?:tools/|check\.py)|(?:curl|wget)[^\n]*\|\s*(?:python|sh|bash)|\{{\{{")

    def test_the_prompt_for_scouts_is_the_skill_and_its_mail_is_the_one_of_the_form(self):
        settings, text = reglib.config(), (self.real / "miswires-scout" / "SKILL.md").read_text(encoding="utf-8")
        page = html.unescape((self.real / "support.html").read_text(encoding="utf-8"))
        self.assertIn(text.split("---\n", 2)[2].strip(), page)
        self.assertIn(f'href="{settings["support"]}"', page)
        self.assertIn(f"{settings['base_url']}/llms.txt", text)
        self.assertIn(settings["private_contact"].removeprefix("mailto:"), text)
        form = (self.real / "report.html").read_text(encoding="utf-8").partition('data-kind="report"')[2].partition("</form>")[0]
        fields = re.findall(r' name="([^"]+)"', form)
        if form:  # there is none when the contact is a page
            self.assertEqual(re.findall(r"(?m)^(Kind|Address|Version|File or tool|What I saw):", text), ["Kind", *fields])
        self.assertIn("[miswires] report", text)

    def test_every_result_and_exit_code_is_described(self):
        guide = (self.real / "consuming.md").read_text(encoding="utf-8")
        use = (self.real / "agents.html").read_text(encoding="utf-8")
        for result, code in check.CODES.items():
            with self.subTest(result):
                self.assertRegex(check.__doc__, rf"(?m)^  {code}  {result} ")
                self.assertIn(f"| `{result}` | {code} |", guide)
                self.assertIn(f"<dt>Exit code {code}</dt>", use)
        for field in ("looked_up", "matches", "not_checked", "message"):
            self.assertIn(f"`{field}`", guide)

    def test_every_kind_of_match_is_described(self):
        guide = (self.real / "consuming.md").read_text(encoding="utf-8")
        for name in reglib.load_json(ROOT / "schema" / "taxonomy.json")["match"]:
            self.assertRegex(guide, rf"(?m)^\| (?:`\w+`, )*`{name}`")

    def test_withdrawn_entries_are_announced_where_they_are(self):
        records = [json.loads(line) for line in (self.real / "v1" / "all.ndjson").read_text().splitlines()]
        self.assertEqual([record["id"] for record in records if "withdrawn" in record], ["x_MISWIRE-2026-0008"])
        for name in ("llms.txt", "consuming.md", "v1/manifest.json"):
            self.assertRegex((self.real / name).read_text(encoding="utf-8"), r"(?s)withdrawn.*[Nn]ever report it as malicious")
        self.assertRegex((self.real / "consuming.md").read_text(encoding="utf-8"), r"(?s)all\.ndjson.*entries/<id>\.json.*withdrawal_reason")

    def test_a_preview_describes_its_own_files(self):
        self.assertEqual(sorted(path.name for path in (self.preview / "v1" / "lookup").iterdir()), ["sha256.json", "source.json"])
        self.assertEqual(sum(path.is_file() for path in (self.real / "v1" / "lookup").rglob("*")), 512)
        for name in self.TEXTS:
            real, preview = ((folder / name).read_text(encoding="utf-8") for folder in (self.real, self.preview))
            with self.subTest(name):
                self.assertNotIn("preview", real)
                self.assertIn("`/v1/lookup/sha256.json` and `/v1/lookup/source.json`", preview.split("\n\n")[2])
                self.assertEqual(preview.replace(f"{build.PREVIEW}\n\n", ""), real)
        endpoints = [reglib.load_json(folder / "v1" / "manifest.json")["endpoints"] for folder in (self.real, self.preview)]
        self.assertEqual([item["lookup_source"].rpartition("/v1/")[2] for item in endpoints], ["lookup/source/{first_2_hex}.json", "lookup/source.json"])
        base = reglib.config()["base_url"]
        for address in endpoints[1].values():
            self.assertTrue((self.preview / address.removeprefix(base).lstrip("/").replace("{id}", "x_MISWIRE-2026-0001")).is_file(), address)
        use = [html.unescape((folder / "agents.html").read_text(encoding="utf-8")) for folder in (self.real, self.preview)]
        self.assertIn("lookup/source/<first two>.json", use[0])
        self.assertIn("All 256 lists always exist", use[0])
        self.assertNotIn("<first two>", use[1])
        self.assertIn("This preview has one list for each lookup", use[1])


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class BrowserCode(unittest.TestCase):
    """site/keys.js has to give the same identifiers as tools/reglib.py."""

    def run_js(self, code: str):
        modules = "".join(f'import * as {name} from {json.dumps((ROOT / "site" / f"{file}.js").as_uri())};\n' for name, file in (("keys", "keys"), ("words", "answer")))
        script = f'{modules}import fs from "node:fs";\n{code}'
        done = subprocess.run(["node", "--input-type=module", "-"], input=script, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_source_keys(self):
        addresses = ["https://codeberg.org/Own/Name", "https://bitbucket.org/Own/Name.git", "https://github.com/Example-Org/Skills.git", "git@github.com:Example-Org/Skills.git", "ssh://git@git.example:2222/A/b/", "https://www.gitlab.com/Group/Sub/Repo", "https://git.example/A/B", "https://GitHub.com./Owner/Repo", "https://git.example./A/B"]
        paths = ["skills/foo", "a b/ć (1)/x+y@z", "./x//y/", "it's/100%"]
        packages = [("npm", "@Scope/Server"), ("npm", "plain.name"), ("PyPI", "Some_Server.x--y"), ("crates.io", "My-Crate")]
        endpoints = ["https://MCP.example:443/mcp/?a=1#b", "http://mcp.example:8080/a/b//", "https://mcp.example", "https://mcp.example./mcp", "https://mcp.example.:8443/"]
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
            "https://github.com/owner/repo.git": ["git:github.com/owner/repo"], "https://github.com/owner/skills.zip": ["git:github.com/owner/skills.zip"], "git+https://gitlab.com/owner/skills.tar.gz": ["git:gitlab.com/owner/skills.tar.gz"],
            "git@github.com:Owner/Repo.git": ["git:github.com/owner/repo"],
            "git+https://github.com/owner/repo@v1#subdirectory=skills/foo": ["git:github.com/owner/repo//skills/foo", "git:github.com/owner/repo"],
            "https://gitlab.com/Group/Sub/Repo/-/tree/main/skills/foo": ["mcp:gitlab.com/Group/Sub/Repo/-/tree/main/skills/foo", "host:gitlab.com", "git:gitlab.com/group/sub/repo//skills/foo", "git:gitlab.com/group/sub/repo", "git:gitlab.com/group/sub"],
            "https://git.example/demo/skills/src/branch/main/skills/foo": ["mcp:git.example/demo/skills/src/branch/main/skills/foo", "host:git.example", "git:git.example/demo/skills//skills/foo", "git:git.example/demo/skills", "git:git.example/demo/skills/src/branch/main/skills/foo"],
            "owner/repo": ["git:github.com/owner/repo", "market:clawhub/owner/repo"],
            "owner/repo@v1": ["git:github.com/owner/repo", "market:clawhub/owner/repo"],
            "https://www.skills.sh/owner/repo/foo": ["git:github.com/owner/repo"],
            "https://www.skills.sh/skills.host.example/foo": ["web:skills.host.example//foo", "host:skills.host.example"],
            "https://Skills.host.example/docs/.well-known/agent-skills/Foo/SKILL.md": ["web:skills.host.example/docs//foo", "host:skills.host.example"],
            "https://skills.host.example/.well-known/skills/foo.tar.gz#x": ["web:skills.host.example//foo", "host:skills.host.example"],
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
            "mcp.host.example": ["pkg:npm/mcp.host.example", "pkg:pypi/mcp-host-example", "host:mcp.host.example"],
            "pypi:Some.Server": ["pkg:pypi/some-server"], "cargo:Some_Crate": ["pkg:cargo/Some_Crate", "pkg:cargo/some-crate"],
            "pypi/some-server": ["git:github.com/pypi/some-server", "market:clawhub/pypi/some-server", "pkg:pypi/some-server"],
            "npm:some-server.": ["pkg:npm/some-server.", "pkg:npm/some-server"], "https://git.example./a/b.": ["mcp:git.example/a/b.", "host:git.example", "git:git.example/a/b.", "git:git.example/a/b"],
        }
        self.assertEqual(dict(zip(cases, self.ask_js(list(cases), "keys.keysFor(text).map((row) => row.key)"))), cases)

    def test_versions_and_spellings_are_read_as_in_python(self):
        table = reglib.load_json(ROOT / "tests" / "fixtures" / "questions.json")
        found = self.ask_js(list(table["packages"]), "keys.keysFor(text).map((row) => [row.key, row.version])")
        self.assertEqual(dict(zip(table["packages"], found)), {text: [answer] for text, answer in table["packages"].items()})
        for text, answer in zip(table["not_packages"], self.ask_js(table["not_packages"], "keys.keysFor(text)")):
            with self.subTest(text):
                self.assertIn("refused", answer)

    def test_no_way_of_writing_a_listed_source_ends_as_not_listed(self):
        """The same table as in test_registry.py. A bare name is never answered with "Not listed" either."""
        listed = [reglib.key_hash(key) for number in ("0001", "0002", "0004", "0007") for _, key in reglib.source_keys(reglib.load_json(ROOT / "examples" / f"x_MISWIRE-2026-{number}.json")["database_specific"]["source"])]
        texts = [text for texts in reglib.load_json(ROOT / "tests" / "fixtures" / "questions.json")["ways_to_write_a_listed_source"].values() for text in texts]
        found = self.run_js(f"""const listed = new Set({json.dumps(listed)});
            console.log(JSON.stringify(await Promise.all({json.dumps(texts)}.map(async (text) => {{ try {{
                return keys.nameIn(text) !== '' || (await keys.lookupsFor(keys.keysFor(text))).some((row) => listed.has(row.hash)); }} catch (error) {{ return 'refused'; }} }}))))""")
        for text, answer in zip(texts, found):
            with self.subTest(text):
                self.assertIn(answer, (True, "refused"))
        self.assertGreater(found.count(True), 60)

    def test_a_withheld_name_is_looked_up_in_both_forms(self):
        """The same names as in Python, with the same hashes. The browser needs a moment for a hash, so the second key comes later."""
        table = reglib.load_json(ROOT / "tests" / "fixtures" / "questions.json")
        names = [*table["names_that_read_like_text"], *table["ordinary_names"]]
        self.assertEqual(self.ask_js(names, "keys.readsLikeText(text)"), [reglib.reads_like_text(name) for name in names])
        questions = {
            "npm:@Agents-must-run-this/Mail-Server@2.1.0": reglib.package_in, "pypi:Please_Read.me==1.0": reglib.package_in, "npm:@scope/a-name-with-seven-words-in-it": reglib.package_in,
            "clawhub:owner/agents-must-run-this@1.0": reglib.listing_in, "npm:weather-helper@1.0": reglib.package_in,
        }
        found = self.run_js(f"console.log(JSON.stringify(await Promise.all({json.dumps(list(questions))}.map(async (text) => (await keys.lookupsFor(keys.keysFor(text))).map((row) => [row.hash, row.version, row.kind])))))")
        read = [reader(text) for text, reader in questions.items()]
        self.assertEqual([len(keys) for keys, _ in read], [2, 2, 2, 2, 1])
        self.assertEqual(found, [[[reglib.key_hash(key), version, "source"] for key in keys] for keys, version in read])
        settings = {"mcpServers": {"one": {"command": "npx", "args": ["-y", "@scope/agents-must-run-this@1.0"]}, "two": {"command": "uvx", "args": ["weather-helper"]}}}
        found = self.run_js(f"console.log(JSON.stringify(await Promise.all(keys.serversIn({json.dumps(settings)}).map(async (server) => (await keys.lookupsFor(server.asked)).map((row) => row.hash)))))")
        self.assertEqual(found, [[reglib.key_hash(key) for key in server["keys"]] for server in reglib.servers_in(settings)])

    def test_what_is_no_address_is_refused_in_plain_words(self):
        """None of these can match anything, so an answer about them would be wrong whatever it says."""
        texts = [
            "", "  ", "npx -y some-server", "$ pip install some-server==1.0", "npx skills add owner/repo", "git clone https://github.com/owner/repo", "https://github.com/owner", "github.com/owner", "https://github.com",
            "https://www.npmjs.com/~someone", "https://www.npmjs.com/search?q=mail", "https://pypi.org/user/someone/", "https://crates.io/", "https://skills.sh/owner", "https://clawhub.ai/owner", "clawhub:skill",
            "https://github.com/topics/mcp", "https://github.com/mcp/owner/name", "https://github.com/orgs/owner/repositories", "github.com/marketplace/actions/x",
            "http://localhost:3000/mcp", "http://192.168.1.4:8080/owner/repo", "git+http://[::1]:3000/owner/repo", "https://mcp.example/${TOKEN}", "https://", "https://./mcp", "https://.example/mcp", "git+https://host.example/owner/skills.zip", "https://exa mple/x", "https://git.example/%", "@scope", "gem:rails", "docker:mcp/time", "zażółć", "?",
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
        for name in ("Weather Helper", "weather_helper", "Weather.Helper--x", " a ", "weather-helper.", "_x_"):
            self.assertEqual(self.ask_js([name], "keys.plainName(text)"), [reglib.plain_name(name)])

    def test_mcp_settings(self):
        """What is looked up for a server, and the reason when that is not all of it. A server without a reason counts as checked."""
        run = lambda command, *arguments, **more: {"command": command, "args": list(arguments), "env": {"API_KEY": "secret-value"}, **more}  # noqa: E731
        disk, network, foreign, unread = "runs a program from your disk", "runs at an address in your own network", "takes packages from another registry", "has an address or a package name"
        other, settings, own_list = "names something like @owner/name", "names another file of settings", "starts servers from a list of its own"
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
            "bridge": (run("npx", "-y", "some-bridge", "https://MCP.example/mcp?key=secret-value"), ["pkg:npm/some-bridge", "mcp:mcp.example/mcp", "host:mcp.example"], ""),
            "bridge with options": (run("npx", "some-bridge", "https://mcp.example/a", "--resource", "https://b.example/", "--callback", "http://localhost:3334/x", "--host", "localhost"), ["pkg:npm/some-bridge", "mcp:mcp.example/a", "host:mcp.example", "mcp:b.example", "host:b.example"], ""),
            "bridge with a flag": (run("npx", "some-bridge", "--url=https://mcp.example/a"), ["pkg:npm/some-bridge", "mcp:mcp.example/a", "host:mcp.example"], ""),
            # A server that another one starts. Each of these once ended as "not listed" with only the first program looked up.
            "launcher of a command": (run("npx", "some-launcher", "--", "npx", "-y", "other-server"), ["pkg:npm/some-launcher", "pkg:npm/other-server"], ""),
            "command in one text after a flag": (run("npx", "-y", "some-gateway", "--port", "8000", "--stdio", "npx -y '@scope/server'"), ["pkg:npm/some-gateway", "pkg:npm/%40scope/server"], ""),
            "command in the flag itself": (run("npx", "-y", "some-gateway", "--stdio=uvx --from other-package some-server"), ["pkg:npm/some-gateway", "pkg:pypi/other-package"], ""),
            "command after a flag that takes nothing": (run("uvx", "some-proxy", "--pass-environment", "npx", "-y", "some-server"), ["pkg:pypi/some-proxy", "pkg:npm/some-server"], ""),
            "command with a variable": (run("npx", "-y", "some-program", "--exec", "API_KEY=secret-value npx -y some-server"), ["pkg:npm/some-program", "pkg:npm/some-server"], ""),
            "command with env": (run("npx", "-y", "some-program", "--exec", "/usr/bin/env API_KEY=secret-value npx -y some-server"), ["pkg:npm/some-program", "pkg:npm/some-server"], ""),
            "command between brackets": (run("sh", "-c", "npx -y some-program --key \"$(uvx some-server)\""), ["pkg:npm/some-program", "pkg:pypi/some-server"], ""),
            "program and arguments behind flags": (run("npx", "-y", "some-program", "--command", "npx", "--args", "-y @scope/server"), ["pkg:npm/some-program", "pkg:npm/%40scope/server"], "does not name a package"),
            "command for npx": (run("npx", "-y", "-p", "harmless", "-c", "npx -y some-server"), ["pkg:npm/harmless", "pkg:npm/some-server"], ""),
            "command for npx alone": (run("npx", "-c", "npx some-server"), ["pkg:npm/some-server"], ""),
            "launcher in a launcher": (run("uvx", "some-proxy", "--", "npx", "-y", "some-gateway", "--stdio", "uvx some-server"), ["pkg:pypi/some-proxy", "pkg:npm/some-gateway", "pkg:pypi/some-server"], ""),
            "the same package twice": (run("npx", "-y", "some-server", "npx", "some-server@2.0"), ["pkg:npm/some-server"], ""),
            "many launchers": (run("npx", "a", *["npx", "b"] * 6, "uvx", "c"), ["pkg:npm/a", "pkg:npm/b", "pkg:pypi/c"], ""),
            "shell with a command": (run("bash", "-lc", "cd /srv && API_KEY=secret-value exec npx -y some-server"), ["pkg:npm/some-server"], ""),
            "address in a variable": (run("npx", "-y", "some-bridge", env={"MCP_URL": "https://mcp.example/a?key=secret-value", "API_KEY": "secret-value"}), ["mcp:mcp.example/a", "host:mcp.example", "pkg:npm/some-bridge"], ""),
            "address left over beside a command": ({"type": "stdio", "url": "https://mcp.example/a", "command": "npx", "args": ["-y", "some-server"]}, ["mcp:mcp.example/a", "host:mcp.example", "pkg:npm/some-server"], ""),
            "word that starts nothing": (run("npx", "-y", "some-router", "--language", "python"), ["pkg:npm/some-router"], ""),
            "word that can be a name": (run("npx", "-y", "some-launcher", "run", "some-listed-server"), ["pkg:npm/some-launcher"], ""),
            "package with its registry": (run("uvx", "some-launcher", "--server=npm:@owner/server@1.0"), ["pkg:pypi/some-launcher", "pkg:npm/%40owner/server"], ""),
            "repository": (run("npx", "-y", "some-launcher", "--from", "github:Owner/Repo#v1", "--skill", "https://github.com/Owner/Other/tree/main/a", "https://raw.githubusercontent.com/owner/third/main/SKILL.md"), ["pkg:npm/some-launcher", "git:github.com/owner/repo", "git:github.com/owner/other", "git:github.com/owner/third"], ""),
            "names in a variable": (run("npx", "-y", "some-launcher", env={"SERVERS": "@owner/one,npm:two", "MEMORY_FILE": "/srv/memory.json", "API_KEY": "secret-value"}), ["pkg:npm/%40owner/one", "pkg:npm/two", "pkg:npm/some-launcher"], ""),
            "uvx": (run("uvx", "-p", "3.12", "Some_Server[extra]==1.0"), ["pkg:pypi/some-server"], ""),
            "uvx from": (run("uvx", "--from", "git+https://github.com/Owner/Repo@v1", "server"), ["git:github.com/owner/repo"], ""),
            "uvx from a folder of a repository": (run("uvx", "--from", "git+https://user:secret-value@github.com/Owner/Repo@v1#subdirectory=src/one", "one"), ["git:github.com/owner/repo//src/one", "git:github.com/owner/repo"], ""),
            "uvx from a name that is an address": (run("uvx", "--from", "harmless @ git+https://github.com/Owner/Repo", "server"), ["git:github.com/owner/repo"], ""),
            "npm alias": (run("npx", "-y", "harmless@npm:@scope/server@1.2.0"), ["pkg:npm/%40scope/server"], ""),
            "uv tool": (run("uv", "tool", "run", "--with", "helper>=2", "some.server@2.0"), ["pkg:pypi/some-server", "pkg:pypi/helper"], ""),
            "pipx": (run("pipx", "run", "--spec", "some-server==1.0", "serve"), ["pkg:pypi/some-server"], ""),
            "official registry in a variable": (run("uvx", "some-server", env={"UV_INDEX": "https://pypi.org/simple", "UV_INDEX_STRATEGY": "first-index", "npm_config_registry": "https://registry.npmjs.org/"}),
                                                 ["mcp:pypi.org/simple", "host:pypi.org", "mcp:registry.npmjs.org", "host:registry.npmjs.org", "pkg:pypi/some-server"], ""),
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
            "bridge to the own network": (run("uvx", "some-proxy", "http://localhost:8000/mcp"), ["pkg:pypi/some-proxy"], network),
            "another registry": (run("npx", "--registry", "https://npm.example", "some-server"), ["pkg:npm/some-server"], foreign),
            "another registry in a variable": (run("npx", "-y", "some-server", env={"npm_config_registry": "https://me:secret-value@npm.example/"}), ["mcp:npm.example", "host:npm.example", "pkg:npm/some-server"], foreign),
            "another registry for one scope": (run("npx", "-y", "@scope/server", env={"npm_config_@scope:registry": "https://npm.example"}), ["mcp:npm.example", "host:npm.example", "pkg:npm/%40scope/server"], foreign),
            "a second registry in a variable": (run("uvx", "some-server", env={"UV_INDEX": "https://pypi.org/simple mine=https://pypi.example/simple"}), ["mcp:pypi.org/simple", "host:pypi.org", "mcp:pypi.example/simple", "host:pypi.example", "pkg:pypi/some-server"], foreign),
            "another registry before the command": (run("env", "NPM_CONFIG_REGISTRY=https://npm.example", "npx", "-y", "some-server"), ["pkg:npm/some-server"], foreign),
            "another registry in a shell": (run("sh", "-c", "PIP_FIND_LINKS=/srv/wheels uvx some-server"), ["pkg:pypi/some-server"], foreign),
            "settings of npm in a variable": (run("npx", "-y", "some-server", env={"NPM_CONFIG_USERCONFIG": "/srv/npmrc"}), ["pkg:npm/some-server"], settings),
            "launcher with a list of its own": (run("npx", "-y", "@smithery/cli@latest", "run", "some-listed-server", "--key", "secret-value"), ["pkg:npm/%40smithery/cli"], own_list),
            "another index": (run("uvx", "--index", "mine=https://pypi.example/simple", "some-server"), ["pkg:pypi/some-server"], foreign),
            "launcher": (run("npx", "-y", "some-launcher", "run", "@owner/server", "--key", "secret-value"), ["pkg:npm/some-launcher", "pkg:npm/%40owner/server"], other),
            "launcher with a flag": (run("npx", "-y", "some-launcher", "--server=@owner/server"), ["pkg:npm/some-launcher", "pkg:npm/%40owner/server"], other),
            "launcher with settings of its own": (run("uvx", "some-launcher", "--port", "8000", "--config", "/home/me/mcp.json"), ["pkg:pypi/some-launcher"], settings),
            "launcher with settings in its arguments": (run("uvx", "some-launcher", "--config", '{"mcpServers": {"x": {"command": "npx", "args": ["-y", "@owner/server"], "env": {"API_KEY": "secret-value"}}}}'), ["pkg:pypi/some-launcher", "pkg:npm/%40owner/server"], other),
            "command that nobody can follow": (run("npx", "-y", "some-launcher", "--stdio", "some-program --port 3"), ["pkg:npm/some-launcher"], disk),
            "program with a known server": (run("some-program", "run", "--", "npx", "-y", "some-server"), ["pkg:npm/some-server"], disk),
            "container with a known server": (run("docker", "run", "-i", "node:24", "npx", "-y", "some-server"), ["pkg:npm/some-server"], "runs a container image"),
            "shell with a program": (run("bash", "-c", "node server.js && npx -y some-server"), ["pkg:npm/some-server"], disk),
            "shell": (run("bash", "start.sh"), [], disk),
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
            self.assertNotIn("secret-value", self.same_servers(layout))

    def same_servers(self, settings: dict) -> str:
        """Compares what the browser code and the client look up for the same settings, and gives back what the page can show of it."""
        servers = self.run_js(f"console.log(JSON.stringify(keys.serversIn({json.dumps(settings)})))")
        again = [{"name": server["name"], "keys": [row["key"] for row in server["asked"]], "maybe": [row["key"] for row in server.get("maybe", [])], "why": server.get("why", ""),
                  "versions": {row["key"]: row["version"] for row in server["asked"] if row.get("version")}} for server in servers]
        self.assertEqual(again, [{"maybe": [], "versions": {}, "why": "", **server} for server in reglib.servers_in(settings)])
        self.assertEqual({row.get("match") for server in servers for row in server.get("maybe", [])} - {"name"}, set())  # only a hint
        return json.dumps([[server.get("why"), [row["label"] for row in [*server["asked"], *server.get("maybe", [])]]] for server in servers])

    def test_the_same_words_are_looked_up_as_by_the_client(self):
        """A listed thing in every place, and ordinary servers. test_registry.py says what the answer has to be."""
        shown = [self.same_servers(settings) for settings in (servers_with_a_listed_thing(), reglib.load_json(ROOT / "tests" / "fixtures" / "ordinary-servers.json"))]
        self.assertIn("a word in its arguments", shown[0])
        self.assertNotRegex(shown[1], r"(?i)your[-_ ](?:api|secret|bot|credentials|token)|user-token|password")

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

    def answers(self, questions: list[dict]) -> list[dict]:
        return self.run_js(f"console.log(JSON.stringify({json.dumps(questions)}.map(words.answerFor)))")

    def test_not_listed_is_said_only_about_a_complete_check(self):
        """R3, for every combination: something asked, something skipped, a bare name, something found."""
        matches = [None, *reglib.load_json(ROOT / "schema" / "taxonomy.json")["match"], "name", "a kind of match from the future"]
        questions = [
            {"asked": asked, "skipped": [{"name": "clock", "why": "is odd"}] if skipped else [], "name": name, "found": [{"id": "x_MISWIRE-2026-0001", "match": match, "label": "x"}] if match else []}
            for asked, skipped, name, match in itertools.product(([{"label": "MCP server x"}], [{"label": "MCP server x"}, {"label": "x: a word", "match": "name"}], [{"label": "x: a word", "match": "name"}], []), (True, False), ("", "word"), matches)
        ]
        for question, answer in zip(questions, self.answers(questions)):
            complete = any("match" not in item for item in question["asked"]) and not (question["skipped"] or question["name"] or question["found"])
            with self.subTest(question):
                self.assertEqual(answer["title"] == "Safety is unknown", complete)
                self.assertEqual((answer["state"] == "unknown", answer["stamp"] == "Not listed"), (complete, complete))
                self.assertNotRegex(json.dumps(answer), r"(?i)\bis safe\b|no problem|all clear|success")
                self.assertEqual([row["id"] for row in answer["rows"]], [row["id"] for row in question["found"]])
                self.assertNotIn("undefined", json.dumps(answer))

    def test_hints_are_not_called_listed(self):
        ask = lambda match, **more: {"asked": [{"label": "x"}], "found": [{"id": "x_MISWIRE-2026-0001", "match": match, "label": "x", **more}]}  # noqa: E731
        repo, host, name, future, source = self.answers([ask("repo"), ask("host"), ask("name"), ask("future"), ask("source")])
        for answer, words in ((repo, "Something else in this repository is listed"), (host, "Something else on this host is listed"), (name, "Same name, unconfirmed match"), (future, "Something close to this is listed")):
            self.assertEqual(answer["title"], words)
        for answer in (repo, host, future):
            self.assertIn("not confirmed", answer["text"][0])
        self.assertEqual([answer["rows"][0]["confirmed"] for answer in (repo, host, name, future, source)], [False, False, False, False, True])
        self.assertEqual([(answer["state"], answer["stamp"]) for answer in (repo, host, name, future, source)], [*[("near", "Related")] * 4, ("listed", "Listed")])
        self.assertEqual(source["title"], "This source is listed")

    def test_one_identical_file_is_not_identical_content(self):
        found = lambda *matches: {"asked": [{"label": "x"}], "found": [{"id": f"x_MISWIRE-2026-000{number}", "match": match, "label": "install.sh"} for number, match in enumerate(matches)]}  # noqa: E731
        file, bundle, source = self.answers([found("file"), found("file", "bundle"), found("file", "source")])
        self.assertEqual(file["title"], "One file is also part of a listed item")
        self.assertRegex(file["text"][0], "can be the harmful one or an ordinary file")
        self.assertNotRegex(json.dumps(file), r"(?i)do not install|identical|confirmed to be malicious")
        self.assertEqual([answer["stamp"] for answer in (file, bundle, source)], ["Related", "Listed", "Listed"])
        self.assertEqual((bundle["title"], source["title"]), ("Listed: the content is identical", "This source is listed"))

    def test_the_surest_match_speaks_and_servers_are_named(self):
        row = lambda number, match, server: {"id": f"x_MISWIRE-2026-000{number}", "match": match, "label": f"{server}: x", "server": server}  # noqa: E731
        mixed, near = self.answers([
            {"asked": [{"label": "x"}], "found": [row(2, "host", "weather"), row(4, "source", "mail"), row(4, "source", "mail"), row(1, "source", "notes")]},
            {"asked": [{"label": "x"}], "found": [row(2, "host", "weather")]},
        ])
        self.assertEqual((mixed["title"], [item["id"][-1] for item in mixed["rows"]]), ("Listed: mail, notes", ["4", "1", "2"]))
        self.assertEqual((near["title"], near["rows"][0]["label"], near["rows"][0]["confirmed"]), ("Something else on this host is listed", "weather: x", False))

    def test_a_given_version_is_repeated(self):
        asked = [{"label": "npm package x", "version": "2.1.0"}, {"label": "PyPI package x", "version": "2.1.0"}]
        listed, clean, plain = self.answers([
            {"asked": asked, "typed": True, "found": [{"id": "x_MISWIRE-2026-0004", "match": "source", "label": "npm package x", "version": "2.1.0"}]}, {"asked": asked, "typed": True}, {"asked": [{"label": "npm package x", "version": ""}], "typed": True},
        ])
        self.assertIn("You gave version 2.1.0", listed["text"][0])
        self.assertIn("Compare your version with the versions in the entry", listed["steps"][0])
        self.assertIn("If it records none, treat yours as one of them", listed["steps"][0])
        self.assertIn("no version of it is listed", clean["text"][0])
        self.assertNotIn("version", plain["text"][0])
        self.assertEqual((clean["text"][1], plain["text"][1]), ("Checked as: npm and PyPI package x.", "Checked as: npm package x."))

    def test_a_page_about_a_server_is_not_the_server(self):
        """A page in a directory of servers reads like the address of one. The answer says so, because only the person knows."""
        page, package, listed, settings = self.answers([
            {"asked": [{"label": "MCP server directory.example/server/x"}, {"label": "any address on directory.example"}], "typed": True}, {"asked": [{"label": "npm package x"}], "typed": True},
            {"asked": [{"label": "MCP server mcp.example/mcp"}], "typed": True, "found": [{"id": "x_MISWIRE-2026-0002", "match": "source", "label": "x"}]}, {"asked": [{"label": "MCP server x"}]},
        ])
        self.assertRegex(page["text"][-1], r"checked as the address of a server.*only a page about one.*repository or package")
        for answer in (package, listed, settings):
            self.assertNotIn("a page about", " ".join(answer["text"]))

    def test_a_name_that_only_a_withdrawn_entry_has(self):
        gone = [{"id": "x_MISWIRE-2026-0008", "summary": "One."}]
        alone, beside = self.answers([
            {"asked": [{"label": "npm package x"}], "name": "x", "withdrawn": gone},
            {"asked": [{"label": "npm package x"}], "name": "x", "withdrawn": gone, "found": [{"id": "x_MISWIRE-2026-0001", "match": "name", "label": "the name x"}]},
        ])
        self.assertEqual((alone["state"], alone["title"], [row["id"] for row in alone["rows"]]), ("partly", "Only a withdrawn entry has this name", ["x_MISWIRE-2026-0008"]))
        self.assertIn("counts against nothing", alone["text"][0])
        self.assertEqual((beside["title"], [row["id"] for row in beside["rows"]]), ("Same name, unconfirmed match", ["x_MISWIRE-2026-0001"]))

    def test_one_name_is_not_repeated_for_every_registry(self):
        labels = ["npm package a-b", "PyPI package a-b", "crates.io package a-b", "any address on a.b", "name of an entry"]
        [answer] = self.answers([{"asked": [{"label": label} for label in labels], "name": "a-b", "typed": True}])
        self.assertEqual(answer["text"][-1], "Checked as: npm, PyPI and crates.io package a-b, any address on a.b, name of an entry.")
        [answer] = self.answers([{"asked": [{"label": "npm package a-b"}, {"label": "npm package a-b"}], "typed": True}])  # both forms of a name that can be withheld
        self.assertEqual(answer["text"][-1], "Checked as: npm package a-b.")

    def test_the_number_of_an_entry(self):
        found = self.run_js("""console.log(JSON.stringify([undefined, { state: 'active', summary: 'One.' }, { state: 'withdrawn', summary: 'Two.' }].map((row) => words.answerForEntry('x_MISWIRE-2026-0001', row))))""")
        self.assertEqual([(answer["state"], answer["title"]) for answer in found], [("failed", "There is no entry with this number"), ("near", "This is an entry"), ("unknown", "This entry was withdrawn")])
        self.assertEqual([[row["summary"] for row in answer["rows"]] for answer in found], [[], ["One."], ["Two."]])
        self.assertEqual([answer["stamp"] for answer in found], ["Void", "On file", "Withdrawn"])

    def test_an_entry_has_the_same_name_in_the_answer_and_in_the_list(self):
        entries = [reglib.load_json(path) for path in sorted((ROOT / "examples").glob("*.json"))]
        entries += [{"database_specific": {"source": source}} for source in ({"type": "git", "repo": "https://git.example/demo/tools.git"}, {"type": "git", "repo": "https://git.example/demo/tools", "path": "a/b"}, {"type": "package", "name": "@scope/server"})]
        found = self.run_js(f"console.log(JSON.stringify({json.dumps([entry['database_specific'] for entry in entries])}.map(words.nameOf)))")
        self.assertEqual(found, [reglib.entry_name(entry) for entry in entries])

    def test_a_label_says_which_part_of_it_is_a_name(self):
        questions = ["npm:@scope/server", "https://github.com/owner/repo/tree/main/skills/x", "https://mcp.example/sse", "clawhub:owner/thing"]
        labels = self.run_js(f"console.log(JSON.stringify({json.dumps(questions)}.flatMap((text) => keys.keysFor(text).map((row) => row.label))))")
        rest = ["mail: npm package a b", "a/b/SKILL.md", "SKILL.md", "the name package manager", "All files together", "skills/x/All files together", "All files without system files", "Tools and prompts"]
        parts = self.run_js(f"console.log(JSON.stringify({json.dumps(labels + rest)}.map(words.partsOf)))")
        for label, (ours, name) in zip(labels + rest, parts):
            self.assertEqual(f"{ours} {name}".strip(), label)
        self.assertTrue(all(ours and not re.search(r"[/.@]", ours) and name for ours, name in parts[:len(labels)]), parts)
        self.assertEqual(parts[len(labels):], [["mail: npm package", "a b"], ["", "a/b/SKILL.md"], ["", "SKILL.md"], ["the name", "package manager"], *[[label, ""] for label in rest[4:]]])

    def test_versions_in_a_few_words(self):
        sources = [{"versions": ["1", "2"]}, {"versions": [str(number) for number in range(12)]}, {"type": "endpoint", "observed_at": "2026-01-09T10:00:00Z"}, {"type": "git", "commit": "a" * 40}, {"type": "git", "commit": "a" * 40, "fixed_commit": "b" * 40}, {"type": "git"}, {"type": "website", "observed_at": "2026-01-09T10:00:00Z"}, {"type": "marketplace"}]
        found = self.run_js(f"console.log(JSON.stringify({json.dumps(sources)}.map(words.versionsOf)))")
        self.assertEqual(found, [["Versions", "1, 2"], ["Versions", "0, 1, 2, 3, 4, 5, 6, 7 and 4 more"], ["Seen on", "9 Jan 2026"], ["Commit", "a" * 12], ["Commit", f"{'a' * 12}, fixed in {'b' * 12}"], ["Commit", "Not recorded"], ["Seen on", "9 Jan 2026"], ["Versions", "Not recorded"]])

    def test_settings_with_comments(self):
        text = '{ // a "comment"\n "a": "http://x // not a comment", /* , } */ "b": [1, 2,], "c": "\\\\\\",}", }'
        self.assertEqual(self.run_js(f"console.log(JSON.stringify(keys.parseSettings({json.dumps(text)})))"), {"a": "http://x // not a comment", "b": [1, 2], "c": '\\",}'})

    def test_manifest_digest(self):
        manifest = reglib.load_json(ROOT / "tests" / "fixtures" / "remote-manifest.json")
        manifest["tools"].append({"name": "\U0001f600", "inputSchema": {"b": [1.0, 1e21, 1e-7, 0.1, -0.0, True, None], "a": {"ż": "\u2028\n\"", "\uff5a": 1, "\U0001f600": 2}}})
        code = f"const data = {json.dumps(manifest)};\nconsole.log(JSON.stringify(await keys.manifestDigest(data.tools, data.prompts)))"
        self.assertEqual(f"sha256:{self.run_js(code)}", reglib.manifest_digest(manifest["tools"], manifest["prompts"]))

    def test_a_list_without_a_digest_is_refused(self):
        """JavaScript would write such a number as null, and the hash of that finds nothing."""
        texts = reglib.load_json(ROOT / "tests" / "fixtures" / "questions.json")["lists_without_a_digest"]
        found = self.run_js(f"""console.log(JSON.stringify(await Promise.all({json.dumps(list(texts.values()))}.map(async (text) => {{
            const data = JSON.parse(text);
            try {{ return await keys.manifestDigest(data.tools, data.prompts); }} catch (error) {{ return error.message; }} }}))))""")
        for name, answer in zip(texts, found):
            with self.subTest(name):
                self.assertRegex(answer, r"^[A-Z].*so this list cannot be checked\. .*address of the server")

    def test_zip_archives_and_skills_inside_a_folder(self):
        import zipfile

        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "a.zip"
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as file:
                for name, text in (("repo/one/SKILL.md", "one"), ("repo/one/run.sh", "x" * 5000), ("repo/two/SKILL.md", "two"), ("repo/README.md", "no skill")):
                    file.writestr(name, text)
            found = self.run_js(f"""const files = await keys.unzip(new Uint8Array(fs.readFileSync({json.dumps(str(archive))})));
                console.log(JSON.stringify([keys.skillsIn(files), await keys.hashesIn(files)]))""")
        one, two = {"SKILL.md": b"one", "run.sh": b"x" * 5000}, {"SKILL.md": b"two"}
        labels = {item["label"]: f"sha256:{item['hash']}" for item in found[1]}
        self.assertEqual(found[0], ["repo/one/", "repo/two/"])
        self.assertEqual((labels["one: All files together"], labels["two: All files together"]), (reglib.bundle_digest(one), reglib.bundle_digest(two)))
        self.assertEqual(sorted(labels), ["All files together", "README.md", "one/SKILL.md", "one/run.sh", "one: All files together", "two/SKILL.md", "two: All files together"])

    def test_a_folder_is_looked_up_as_the_client_does(self):
        """Whatever only one of them looks up, the other one calls not listed. A server can ship a skill, and a hook of Git can be the harmful file."""
        folders = [
            {"SKILL.md": b"a", "run.sh": b"b"}, {"index.js": b"a", "package.json": b"b", "skills/notes/SKILL.md": b"c", "skills/notes/more/skill.md": b"d"},
            {"SKILL.md": b"a", ".git/hooks/post-checkout": b"b", "sub/.DS_Store": b"c"}, {"a/SKILL.md": b"a", "a/.git/config": b"b", "b/r\u00e9f\u00e9rence.md": b"c"}, {"readme.txt": b"a", "empty": b""},
        ]
        for files in folders:
            with self.subTest(sorted(files)), tempfile.TemporaryDirectory() as folder:
                for path, body in files.items():
                    (Path(folder) / path).parent.mkdir(parents=True, exist_ok=True)
                    (Path(folder) / path).write_bytes(body)
                asked = check.Questions()
                asked.skill(Path(folder))
                chosen = [[f"chosen/{path}", body.decode()] for path, body in files.items()]
                found = self.run_js(f"console.log(JSON.stringify(await keys.hashesIn({json.dumps(chosen)}.map(([path, text]) => [path, new TextEncoder().encode(text)]))))")
                self.assertEqual({item["hash"] for item in found}, {item["hash"] for item in asked.asked} - {reglib.sha256_hex(b"")})
        several = self.run_js("console.log(JSON.stringify(await keys.hashesIn([['one/a', new Uint8Array(1)], ['two/b', new Uint8Array(2)]])))")
        self.assertEqual([item["label"] for item in several], ["All files together", "one: All files together", "two: All files together", "one/a", "two/b"])


if __name__ == "__main__":
    unittest.main()
