"""The website in a real browser. Needs Playwright for Python and Chrome; without them these tests are skipped.

The build is shown under its real address. Every request is answered here or refused, so nothing leaves the machine,
and a request to anywhere else is a failure.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build  # noqa: E402
from test_registry import build_examples  # noqa: E402
import reglib  # noqa: E402

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

CHROME = shutil.which("google-chrome") or shutil.which("chromium")
QUIET = ["--disable-component-update", "--disable-background-networking", "--disable-sync", "--no-first-run", "--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND"]
MAIL = {"command": "npx", "args": ["-y", "@example-invented/mail-server@2.1.0"], "env": {"TOKEN": "secret-value"}}
CLOCK = {"command": "docker", "args": ["run", "mcp/time"]}


@unittest.skipUnless(sync_playwright and CHROME, "needs Playwright and Chrome")
class Website(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = Path(cls.enterClassContext(tempfile.TemporaryDirectory())) / "site"
        build_examples(cls.site, include_examples=True)
        play = cls.enterClassContext(sync_playwright())
        cls.browser = play.chromium.launch(executable_path=CHROME, args=[*QUIET, *(["--no-sandbox"] if os.geteuid() == 0 else [])])
        cls.addClassCleanup(cls.browser.close)
        cls.base = cls.browser.new_page().evaluate("(address) => new URL(address).href", reglib.config()["base_url"]).rstrip("/")  # as its requests have it, without capital letters in the host

    def open(self, path: str = "index.html", width: int = 390, theme: str = "light"):
        context = self.browser.new_context(viewport={"width": width, "height": 844}, color_scheme=theme)
        self.addCleanup(context.close)
        self.problems, self.requests, self.broken = [], [], ""
        page = context.new_page()
        page.on("console", lambda message: self.problems.append(message.text) if message.type in ("error", "warning") else None)
        page.on("pageerror", lambda error: self.problems.append(str(error)))
        page.route("**/*", self.serve)
        page.goto(f"{self.base}/{path}")
        return page

    def serve(self, route):
        request = route.request
        self.requests.append((request.method, request.url, request.post_data or ""))
        file = self.site / request.url.removeprefix(self.base).partition("#")[0].partition("?")[0].lstrip("/")
        if not request.url.startswith(f"{self.base}/") or (self.broken and self.broken in request.url):
            route.abort()
        elif file.is_file():
            route.fulfill(path=file)
        else:
            route.fulfill(status=404, path=self.site / "404.html")

    def answer(self, page) -> tuple[str, str, str]:
        page.wait_for_selector("#result:not([data-state=busy]) h2")
        return page.get_attribute("#result", "data-state"), page.inner_text("#result h2"), page.inner_text("#result")

    def ask(self, page, text: str) -> tuple[str, str, str]:
        page.wait_for_selector("#subject")
        page.evaluate("() => document.querySelector('#result').replaceChildren()")
        page.fill("#subject", text)
        page.press("#subject", "Enter")
        return self.answer(page)

    def assertNothingLeft(self, *words: str) -> None:
        """S1: only our own files are read, and no request says what was asked."""
        for method, address, body in self.requests:
            self.assertEqual((method, address.startswith(f"{self.base}/"), body), ("GET", True, ""), address)
            for word in words:
                self.assertNotIn(word, address)
        self.assertEqual(self.problems, [])

    def assertFits(self, page) -> None:
        """No sideways scrolling, and no text that runs out of its box."""
        self.assertEqual(page.evaluate("() => document.documentElement.scrollWidth - innerWidth"), 0)
        out = page.evaluate("""() => [...document.querySelectorAll('main p, main li, main small, main dd, main dt, main td, main h1, main h2, main label')]
            .filter((node) => !node.closest('pre') && (node.scrollWidth > node.clientWidth + 1 && getComputedStyle(node).display !== 'inline')).map((node) => node.textContent.slice(0, 60))""")
        self.assertEqual(out, [])

    def test_questions_on_a_phone(self):
        page = self.open()
        long = "https://mcp.example/a/path/that/keeps/going/and/going/until/it/no/longer/fits/on/a/phone/not-even-on-a-very-wide-one/mcp"
        cases = [
            ("npm:@example-invented/mail-server@2.1.0", "listed", "This source is listed"), ("pypi:Example_Invented.ledger==0.9.3", "listed", "This source is listed"),
            ("https://mcp.example/mcp", "listed", "This source is listed"), ("https://mcp.example/sse", "near", "Something else on this host is listed"), (long, "near", "Something else on this host is listed"),
            ("x_MISWIRE-2026-0004", "near", "This is an entry"), ("x_miswire-2026-0008", "unknown", "This entry was withdrawn"), ("x_MISWIRE-2026-9999", "failed", "There is no entry with this number"),
            ("mail-server", "near", "Same name, unconfirmed match"), ("Weather Helper", "near", "Same name, unconfirmed match"), ("backup-notes", "partly", "Only a withdrawn entry has this name"), ("some-unheard-name", "partly", "No entry has this name"),
            ("npm:some-unheard-name", "unknown", "Safety is unknown"), ("npx -y some-unheard-name", "failed", "Not checked"), ("https://github.com/some-unheard-name", "failed", "Not checked"), ("http://localhost:3000/mcp", "failed", "Not checked"),
            (json.dumps({"mcpServers": {"mail": MAIL, "clock": CLOCK}}), "listed", "Listed: mail"), (json.dumps({"mcpServers": {"clock": CLOCK}}), "failed", "Not checked"),
            (json.dumps({"mcpServers": {"some-unheard-name": {"command": "npx", "args": ["some-unheard-name"]}, "clock": CLOCK}}), "partly", "Only partly checked"), ('{"a": 1}', "failed", "Not checked"),
            (json.dumps({"mcpServers": {"x": {"command": "npx", "args": ["some-unheard-name", "--server", "@example-invented/mail-server"]}}}), "listed", "Listed: x"), (json.dumps({"mcpServers": {"x": {"command": "uvx", "args": ["some-unheard-name", "example-invented-ledger"]}}}), "near", "Same name, unconfirmed match"),
            (json.dumps({"mcpServers": {"x": {"command": "npx", "args": ["some-unheard-name", "--config", "mcp.json"]}}}), "partly", "Only partly checked"), (json.dumps({"mcpServers": {"x": {"command": "npx", "args": ["some-unheard-name", "secret-value", "--port", "3"]}}}), "unknown", "Safety is unknown"),
            (json.dumps({"tools": [{"name": "add"}]}), "partly", "Only partly checked"), (json.dumps({"tools": [{"name": "add"}], "prompts": []}), "unknown", "Safety is unknown"),
        ]
        for text, state, title in cases:
            with self.subTest(text[:60]):
                self.assertEqual(self.ask(page, text)[:2], (state, title))
                self.assertFits(page)
        self.assertNothingLeft("mail-server", "ledger", "weather", "unheard", "secret", "sse", "localhost", "clock")

    def test_files_and_folders(self):
        page = self.open(width=720)  # Chrome on a computer opens no file dialog in a window below 400 pixels
        settings = {"name": "mcp.json", "mimeType": "application/json", "buffer": json.dumps({"mcpServers": {"mail": MAIL, "clock": CLOCK}}).encode()}
        codex = {"name": "config.toml", "mimeType": "text/plain", "buffer": b'[mcp_servers.mail]\ncommand = "npx"\nargs = ["@example-invented/mail-server"]\n'}
        packed = {"name": "server-1.0.tgz", "mimeType": "application/gzip", "buffer": b"\x1f\x8bpacked"}
        harmless = {"name": "notes.md", "mimeType": "text/plain", "buffer": b"harmless"}
        cases = [
            ("#folder", str(ROOT / "tests" / "fixtures" / "weather-helper"), "listed", "Listed: the content is identical"), ("#file", settings, "listed", "Listed: mail"),
            ("#file", codex, "failed", "Not checked"), ("#file", packed, "partly", "Only partly checked"), ("#file", harmless, "unknown", "Safety is unknown"),
        ]
        for field, content, state, title in cases:
            with self.subTest(title, file=content if isinstance(content, str) else content["name"]):
                page.evaluate("() => document.querySelector('#result').replaceChildren()")
                page.set_input_files(field, content)
                self.assertEqual(self.answer(page)[:2], (state, title))
        page.set_input_files("#file", str(ROOT / "tests" / "fixtures" / "weather-helper" / "scripts" / "sync.sh"))
        page.wait_for_function("() => document.querySelector('#result h2')?.textContent.startsWith('One file is also part')")
        self.assertEqual((self.answer(page)[0], page.inner_text("#result .stamp").lower()), ("near", "related"))
        self.assertIn("read the evidence", self.answer(page)[2].lower())
        with tempfile.TemporaryDirectory() as folder:  # a listed skill beside one that nobody knows, and files that belong to neither
            whole = Path(folder) / "project"
            shutil.copytree(ROOT / "tests" / "fixtures" / "weather-helper", whole / "skills" / "weather-helper")
            for name in ("skills/own/SKILL.md", "README.md"):
                (whole / name).parent.mkdir(parents=True, exist_ok=True)
                (whole / name).write_text("harmless", encoding="utf-8")
            page.evaluate("() => document.querySelector('#result').replaceChildren()")
            page.set_input_files("#folder", str(whole))
            self.assertEqual(self.answer(page)[0], "listed")
            self.assertIn("weather-helper", self.answer(page)[2])
        self.assertNothingLeft("weather", "sync.sh", "mail-server", "secret", "notes", "server-1.0", "project")

    def test_a_list_that_does_not_load_is_no_answer(self):
        page = self.open()
        self.broken = "/lookup/"
        self.assertEqual(self.ask(page, "npm:some-server")[:2], ("failed", "Not checked"))
        self.broken = "/index.json"
        self.assertEqual(self.ask(page, "mail-server")[:2], ("failed", "Not checked"))
        self.broken = ""
        self.assertEqual(self.ask(page, "npm:some-server")[:2], ("unknown", "Safety is unknown"))
        # What was found stays found when a later list is missing.
        self.broken = f"/lookup/source/{reglib.key_hash('pkg:npm/some-other-server')[:2]}.json"
        state, title, text = self.ask(page, json.dumps({"mcpServers": {"mail": MAIL, "other": {"command": "npx", "args": ["some-other-server"]}}}))
        self.assertEqual((state, title, "did not load" in text), ("listed", "Listed: mail", True))

    def test_the_list_of_entries_finds_names(self):
        page = self.open("entries/index.html")
        page.wait_for_selector("#filter:not([hidden])")
        self.assertEqual(page.inner_text("#count"), "8 entries, 1 of them withdrawn")
        for word, count in (("mail-server", "1 entry"), ("ledger", "1 entry"), ("weather", "1 entry"), ("Invoice-Maker", "1 entry"), ("backup", "1 entry, 1 of them withdrawn"), ("mcp.example", "1 entry")):
            with self.subTest(word):
                page.fill("#q", word)
                self.assertEqual(page.inner_text("#count"), count)
        page.fill("#q", "some-unheard-name")
        self.assertIn("names and descriptions only", page.inner_text("#count"))
        page.click("#count a")
        self.ask(page, "invoice")
        page.click("#result a")  # look for it in the list
        page.wait_for_selector("#filter:not([hidden])")
        self.assertEqual((page.input_value("#q"), page.inner_text("#count")), ("invoice", "1 entry"))
        self.assertNothingLeft("mail-server", "ledger", "weather", "invoice", "unheard", "?")

    def many(self, page, count: int) -> None:
        """The same list with this many entries. Every fourth one is an MCP package, every tenth one is withdrawn."""
        kinds, faults = ("skill", "skill", "mcp-remote", "mcp-package"), ("credential-exfiltration", "tool-poisoning", "data-exfiltration")
        rows = [{
            "id": f"x_MISWIRE-2026-{number:04}", "name": f"tool-{number}", "published": f"2026-{number % 12 + 1:02}-{number % 28 + 1:02}T10:00:00Z", "modified": "2026-12-30T10:00:00Z", "kind": kinds[number % 4], "source_type": "git",
            "state": "withdrawn" if number % 10 == 0 else "active", "source_status": ("live", "removed")[number % 2], "behaviors": [faults[number % 3]], "summary": f"Sentence number {number}.",
        } for number in range(10, count + 10)]
        page.route("**/v1/index.json", lambda route: route.fulfill(json={"entries": rows}))

    def rows(self, page) -> list[str]:
        return page.evaluate("() => [...document.querySelectorAll('#rows tr td:first-child')].map((cell) => cell.textContent)")

    def test_five_hundred_entries_on_a_desk(self):
        page = self.open("entries/index.html", width=1280)
        self.many(page, 500)
        page.reload()
        page.wait_for_selector("#pager:not([hidden])")
        self.assertEqual((page.inner_text("#count"), len(self.rows(page)), page.inner_text("#pager").split()), ("500 entries, 50 of them withdrawn", 25, ["1", "2", "…", "20"]))
        page.click("#pager button:text-is('20')")
        self.assertEqual((len(self.rows(page)), page.inner_text("#pager [aria-current]"), page.evaluate("() => document.activeElement.textContent")), (25, "20", "20"))
        page.select_option("#kind", "mcp-package")
        page.select_option("#status", "withdrawn")
        self.assertRegex(page.inner_text("#count"), "^No entry matches")
        self.assertEqual((self.rows(page), page.is_visible("table"), page.is_visible("#pager")), ([], False, False))
        page.select_option("#kind", "")
        page.select_option("#sort", "id")
        page.click("#pager button:text-is('2')")
        self.assertEqual((page.inner_text("#count"), self.rows(page)[0], len(self.rows(page))), ("50 entries, 50 of them withdrawn", "x_MISWIRE-2026-0260", 25))
        kept = self.rows(page)
        page.goto(f"{self.base}/rules.html")
        page.go_back()  # the filters are in the address, after the #
        page.wait_for_selector("#pager:not([hidden])")
        self.assertEqual((self.rows(page), page.input_value("#status"), page.input_value("#sort")), (kept, "withdrawn", "id"))
        self.assertFits(page)
        self.assertNothingLeft("withdrawn", "sort", "?")

    def test_the_list_marks_and_filters_what_only_a_user_named(self):
        rows = [{
            "id": f"x_MISWIRE-2026-{number:04}", "name": f"tool-{number}", "published": "2026-02-02T10:00:00Z", "kind": "skill", "state": "active", "source_status": "unknown", "behaviors": ["tool-poisoning"],
            "summary": f"Sentence number {number}.", **({"community_sourced": True} if number < 13 else {}),
        } for number in range(10, 20)]
        for width in (390, 1280):
            with self.subTest(width=width):
                page = self.open("entries/index.html", width=width)
                page.route("**/v1/index.json", lambda route: route.fulfill(json={"entries": rows}))
                page.reload()
                page.wait_for_selector("#filter:not([hidden])")
                self.assertEqual(page.locator("#rows .mark").all_inner_texts(), ["COMMUNITY-SOURCED"] * 3)
                if page.is_visible("#open-filters"):
                    page.click("#open-filters")
                for choice, count, marks in (("community", "3 entries", 3), ("other", "7 entries", 0), ("", "10 entries", 3)):
                    page.select_option("#sourcing", choice)
                    self.assertEqual((page.inner_text("#count"), page.locator("#rows .mark").count()), (count, marks))
                self.assertFits(page)

    def test_five_hundred_entries_on_a_phone(self):
        page = self.open("entries/index.html")
        self.many(page, 500)
        page.reload()
        page.wait_for_selector("#more:not([hidden])")
        self.assertEqual((len(self.rows(page)), page.is_visible("#pager"), page.is_visible("#kind"), page.inner_text("#open-filters").lower()), (25, False, False, "filters (0)"))
        page.click("#more")
        self.assertEqual((len(self.rows(page)), page.evaluate("() => document.activeElement.textContent")), (50, self.rows(page)[25]))
        page.click("#open-filters")
        page.select_option("#behavior", "tool-poisoning")
        self.assertEqual((page.inner_text("#open-filters").lower(), len(self.rows(page))), ("filters (1)", 25))
        self.assertRegex(page.inner_text("#count"), r"^16\d entries")
        self.assertFits(page)
        page.fill("#q", "tool-499")
        self.assertEqual((page.inner_text("#count"), page.is_visible("#more")), ("1 entry", False))

    def test_the_pages_are_fields_of_the_form_on_a_phone(self):
        boxes = "all => all.map(item => { const box = item.getBoundingClientRect(); return [Math.round(box.left), Math.round(box.top), Math.round(box.height)]; })"
        for width in (320, 360, 390, 430, 559, 560):
            with self.subTest(width=width):
                page = self.open("support.html", width=width)
                above, pages = page.eval_on_selector_all(".title > span", boxes), page.eval_on_selector_all("header nav > *", boxes)
                self.assertTrue(all(height == 0 for *_, height in above))
                self.assertEqual(page.locator(".title a").bounding_box()["height"], 44)
                if width < 560:
                    self.assertEqual([left for left, *_ in pages], [left for left, *_ in pages[:3]] * 2)
                    self.assertEqual(len({top for _, top, _ in pages}), 2)
                    self.assertTrue(all(height >= 44 for *_, height in pages))
                else:
                    self.assertLess(max(top for _, top, _ in pages) - min(top for _, top, _ in pages), 10)  # one row

    def test_checker_on_narrow_screens(self):
        page = self.open()
        page.evaluate("() => document.fonts.ready")
        for width in (320, 360, 390, 680):
            with self.subTest(width=width):
                page.set_viewport_size({"width": width, "height": 844})
                self.assertFits(page)
                self.assertEqual(page.locator("#subject").bounding_box()["height"], 48)
                self.assertLess(page.locator("#subject").bounding_box()["y"], 440)
                self.assertTrue(page.is_visible("#privacy"))
                self.assertLess(page.locator(".title a > span").bounding_box()["height"], 30)
                self.assertEqual(page.is_visible(".title > span"), width >= 680)

    def test_the_theme_can_be_chosen(self):
        page = self.open(theme="light")
        ground = lambda: page.evaluate("() => getComputedStyle(document.body).backgroundColor")  # noqa: E731
        light = ground()
        page.click("#theme")
        dark = ground()
        self.assertNotEqual(light, dark)
        page.goto(f"{self.base}/rules.html")  # the choice holds on the next page
        self.assertEqual((ground(), page.inner_text("#theme").split()[0]), (dark, "Light"))
        page.click("#theme")
        self.assertEqual((ground(), page.evaluate("() => localStorage.length")), (light, 0))  # and the system decides again
        self.assertEqual(self.problems, [])

    def test_labels_of_the_drawings_are_large_enough_and_never_touch(self):
        page = self.open()
        for number in ("index", "entries/x_MISWIRE-2026-0001", "entries/x_MISWIRE-2026-0002", "entries/x_MISWIRE-2026-0003", "entries/x_MISWIRE-2026-0006"):
            page.goto(f"{self.base}/{number}.html")
            page.evaluate("() => document.fonts.ready")
            boxes = page.evaluate("""() => [...document.querySelectorAll('figure text')].map((node) => {
                const box = node.getBoundingClientRect(), scale = node.ownerSVGElement.getBoundingClientRect().width / node.ownerSVGElement.viewBox.baseVal.width;
                return { text: node.textContent, size: parseFloat(getComputedStyle(node).fontSize) * scale, left: box.left, right: box.right, top: box.top + box.height * .2, bottom: box.bottom - box.height * .2 }; })""")
            frame = page.evaluate("() => { const box = document.querySelector('figure svg').getBoundingClientRect(); return [box.left, box.right, box.top, box.bottom]; }")
            with self.subTest(number):
                self.assertGreater(len(boxes), 12)
                self.assertGreaterEqual(min(box["size"] for box in boxes), 11)
                for box in boxes:
                    self.assertTrue(frame[0] <= box["left"] and box["right"] <= frame[1] and frame[2] <= box["top"] and box["bottom"] <= frame[3], box)
                    for other in boxes:
                        self.assertTrue(other is box or box["right"] <= other["left"] or other["right"] <= box["left"] or box["bottom"] <= other["top"] or other["bottom"] <= box["top"], (box["text"], other["text"]))

    def test_a_long_address_for_reports_fits_a_phone(self):
        """registry.json can name a form instead of a mail address."""
        page = self.open("report.html")
        page.evaluate("() => { document.querySelector('.lead a').textContent = 'https://code.host.example/group/subgroup/registry/issues/new?confidential=true'; }")
        self.assertFits(page)

    def test_the_forms_write_a_mail_and_send_nothing_themselves(self):
        page = self.open("report.html")
        # Observe the outgoing link without opening a mail client or a browser policy error page.
        page.evaluate("""() => navigation.addEventListener('navigate', event => {
            if (event.destination.url.startsWith('mailto:')) {
                window.mailTarget = event.destination.url;
                event.preventDefault();
            }
        })""")
        page.fill("#report-0", "https://github.com/owner/name")
        page.fill("#report-3", "Line one\nAddress: https://elsewhere.example/x")
        page.click("form[data-kind=report] button")
        sent = page.locator("form[data-kind=report] + .sent")
        self.assertEqual(sent.locator("pre").text_content(), "Kind: report\nAddress: https://github.com/owner/name\nVersion: \nFile or tool: \n\nWhat I saw:\nLine one\nAddress: https://elsewhere.example/x")
        self.assertTrue(sent.locator("a").get_attribute("href").startswith("mailto:report@miswires.fyi?subject=%5Bmiswires%5D%20report&body=Kind%3A%20report%0D%0AAddress"))
        self.assertFalse([url for method, url, _ in self.requests if method != "GET"])
        self.assertFits(page)
        page.fill("#appeal-0", "wrong")
        page.fill("#appeal-2", "all")
        page.click("form[data-kind=appeal] button")
        self.assertTrue(page.locator("form[data-kind=appeal] + .sent").is_hidden())  # no such number

    def test_every_page_fits_every_screen(self):
        """S3: three widths, two themes, no sideways scrolling, nothing in the console, under the strict policy."""
        numbers = ("0001", "0002", "0004", "0008")  # a skill, a remote server, a package and a withdrawn entry
        pages = ["index.html", "entries/index.html", "rules.html", "agents.html", "report.html", "support.html", *(f"entries/x_MISWIRE-2026-{number}.html" for number in numbers)]
        for width in (390, 720, 1280):
            for theme in ("light", "dark"):
                page = self.open(width=width, theme=theme)
                for name in [*pages, "a/deep/address/that/is/missing"]:
                    with self.subTest(name, width=width, theme=theme):
                        page.goto(f"{self.base}/{name}")
                        self.assertFits(page)
                self.assertEqual([problem for problem in self.problems if "404" not in problem], [])


if __name__ == "__main__":
    unittest.main()
